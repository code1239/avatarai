"""Notion via its official remote MCP server (https://mcp.notion.com/mcp).

Login is OAuth with dynamic client registration + PKCE: the user clicks "Connect", approves
access in the browser once, and the client registration and refresh token are saved to
data/notion.json (git-ignored). After that the app reconnects on every start without asking.
"""

import asyncio
import contextlib
import json
import logging
import re
from collections.abc import Awaitable, Callable
from typing import Any

import mcp_types as types
from mcp.client.auth import OAuthClientProvider
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client
from mcp.shared.auth import AuthorizationCodeResult, OAuthClientInformationFull, OAuthClientMetadata, OAuthToken

from .config import settings

log = logging.getLogger("notion")


class FileTokenStorage:
    """MCP TokenStorage backed by a small JSON file."""

    def __init__(self, path) -> None:
        self.path = path

    def _read(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _write(self, key: str, value: dict) -> None:
        data = self._read()
        data[key] = value
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def has_login(self) -> bool:
        return bool(self._read().get("tokens"))

    def clear(self) -> None:
        with contextlib.suppress(FileNotFoundError):
            self.path.unlink()

    async def get_tokens(self) -> OAuthToken | None:
        t = self._read().get("tokens")
        return OAuthToken.model_validate(t) if t else None

    async def set_tokens(self, tokens: OAuthToken) -> None:
        self._write("tokens", tokens.model_dump(mode="json", exclude_none=True))

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        c = self._read().get("client_info")
        return OAuthClientInformationFull.model_validate(c) if c else None

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        self._write("client_info", client_info.model_dump(mode="json", exclude_none=True))


class LoginRequired(Exception):
    """Saved login is missing or expired and nobody is waiting to log in interactively."""


class Notion:
    def __init__(self, redirect_uri: str) -> None:
        self.redirect_uri = redirect_uri
        self.storage = FileTokenStorage(settings.data_dir / "notion.json")
        self.connected = False
        self.error: str | None = None
        self.tools: list[str] = []  # simple tool names offered to the LLM
        self._server_tools: set[str] = set()
        self._session: ClientSession | None = None
        self._task: asyncio.Task | None = None
        self._auth_url: asyncio.Future[str] | None = None  # set while a "Connect" click waits for the login URL
        self._code: asyncio.Future[AuthorizationCodeResult] | None = None
        self._listeners: set[Callable[[dict], Awaitable[None]]] = set()

    # ---------- status ----------
    def status(self) -> dict:
        return {"type": "notion", "connected": self.connected, "error": self.error, "tools": list(self.tools)}

    def subscribe(self, fn: Callable[[dict], Awaitable[None]]) -> Callable[[], None]:
        self._listeners.add(fn)
        return lambda: self._listeners.discard(fn)

    async def _notify(self) -> None:
        msg = self.status()
        for fn in list(self._listeners):
            with contextlib.suppress(Exception):
                await fn(msg)

    # ---------- lifecycle ----------
    async def start(self) -> None:
        """Reconnect automatically when a login was saved earlier."""
        if self.storage.has_login():
            self._spawn()

    def _spawn(self) -> None:
        if not self._task or self._task.done():
            self._task = asyncio.create_task(self._run(), name="notion-mcp")

    async def connect(self) -> str | None:
        """Start a connection. Returns the Notion login URL to open, or None if the saved login worked."""
        if self.connected:
            return None
        loop = asyncio.get_running_loop()
        self._auth_url = loop.create_future()
        self.error = None
        if self._task and not self._task.done():  # e.g. a background retry with an expired login
            self._task.cancel()
            with contextlib.suppress(BaseException):
                await self._task
        self._spawn()
        waiter = asyncio.ensure_future(self._wait_connected())
        try:
            done, _ = await asyncio.wait({self._auth_url, waiter}, timeout=30, return_when=asyncio.FIRST_COMPLETED)
        finally:
            waiter.cancel()
        if self._auth_url in done:
            return self._auth_url.result()
        if self.connected:
            return None
        raise RuntimeError(self.error or "Notion did not respond")

    async def _wait_connected(self) -> None:
        while not self.connected:
            if self._task and self._task.done():
                return
            await asyncio.sleep(0.2)

    def deliver_code(self, code: str, state: str | None, iss: str | None) -> bool:
        if self._code and not self._code.done():
            self._code.set_result(AuthorizationCodeResult(code=code, state=state, iss=iss))
            return True
        return False

    async def disconnect(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(BaseException):
                await self._task
        self.storage.clear()
        self._set_disconnected(None)
        await self._notify()

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(BaseException):
                await self._task

    # ---------- OAuth hooks ----------
    async def _on_redirect(self, url: str) -> None:
        if self._auth_url and not self._auth_url.done():
            self._auth_url.set_result(url)
            return
        raise LoginRequired("Notion login expired, click Connect again")

    async def _on_callback(self) -> AuthorizationCodeResult:
        self._code = asyncio.get_running_loop().create_future()
        try:
            return await asyncio.wait_for(self._code, timeout=600)
        finally:
            self._code = None

    # ---------- connection ----------
    def _set_disconnected(self, error: str | None) -> None:
        self.connected = False
        self._session = None
        self.tools = []
        self.error = error

    async def _run(self) -> None:
        delay = 2.0
        while True:
            try:
                await self._connect_once()
                delay = 2.0  # connection was up and dropped: retry soon
            except asyncio.CancelledError:
                self._set_disconnected(None)
                raise
            except BaseException as e:  # anyio wraps errors in ExceptionGroups
                err = _root_error(e)
                log.warning("Notion connection failed: %s", err)
                self._set_disconnected(str(err))
                await self._notify()
                if isinstance(err, LoginRequired) or not self.storage.has_login():
                    return  # needs a new interactive login
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)

    async def _connect_once(self) -> None:
        provider = OAuthClientProvider(
            server_url=settings.notion_mcp_url,
            client_metadata=OAuthClientMetadata(
                client_name="AvatarAI",
                redirect_uris=[self.redirect_uri],
                grant_types=["authorization_code", "refresh_token"],
                response_types=["code"],
                token_endpoint_auth_method="none",
            ),
            storage=self.storage,
            redirect_handler=self._on_redirect,
            callback_handler=self._on_callback,
        )
        async with (
            create_mcp_http_client(auth=provider) as http,
            streamable_http_client(settings.notion_mcp_url, http_client=http) as (read, write),
            ClientSession(read, write, client_info=types.Implementation(name="AvatarAI", version="0.2.0")) as session,
        ):
            await session.initialize()
            listed = await session.list_tools()
            self._server_tools = {t.name for t in listed.tools}
            self.tools = [n for n, spec in SIMPLE_TOOLS.items() if spec["needs"] in self._server_tools]
            missing = {spec["needs"] for spec in SIMPLE_TOOLS.values()} - self._server_tools
            if missing:
                log.warning("Notion server does not offer: %s", sorted(missing))
            with contextlib.suppress(Exception):  # handy when tuning prompts; data/ is git-ignored
                dump = [{"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in listed.tools]
                (settings.data_dir / "notion_tools.json").write_text(json.dumps(dump, indent=1, ensure_ascii=False), encoding="utf-8")
            self._session = session
            self.connected, self.error = True, None
            log.info("Notion connected, tools: %s", self.tools)
            await self._notify()
            await asyncio.Event().wait()  # hold the session open until cancelled

    # ---------- tools ----------
    def openai_tools(self) -> list[dict]:
        """Four small voice-friendly tools instead of Notion's ~40 large ones (about 400 tokens
        instead of 6000). Each maps onto one official Notion MCP tool."""
        return [
            {"type": "function", "function": {"name": n, "description": SIMPLE_TOOLS[n]["description"], "parameters": SIMPLE_TOOLS[n]["parameters"]}}
            for n in self.tools
        ]

    async def call(self, name: str, arguments: str | dict[str, Any]) -> str:
        if not self._session:
            return "Error: Notion is not connected."
        if name not in self.tools:
            return f"Error: unknown tool {name}. Available: {', '.join(self.tools)}."
        try:
            args = json.loads(arguments) if isinstance(arguments, str) else dict(arguments)
        except ValueError:
            return "Error: tool arguments were not valid JSON."
        spec = SIMPLE_TOOLS[name]
        try:
            if "run" in spec:  # multi-step tool implemented here
                out = await spec["run"](self, args)
                return _limit(out)
            server_tool, server_args = spec["map"](args)
        except KeyError as e:
            return f"Error: missing required argument {e}."
        out = await self._server_call(server_tool, server_args)
        if name == "notion_read_page" and not out.startswith("Error"):
            out = _clean_page(out)
        return _limit(out)

    async def _server_call(self, server_tool: str, server_args: dict) -> str:
        """Call one official Notion MCP tool and return its text (prefixed with "Error:" on failure)."""
        if not self._session:
            return "Error: Notion is not connected."
        try:
            result = await self._session.call_tool(server_tool, server_args, read_timeout_seconds=60)
        except Exception as e:
            log.warning("Notion tool %s failed: %s", server_tool, e)
            return f"Error: {e}"
        parts = []
        for block in result.content:
            text = getattr(block, "text", None)
            parts.append(text if text is not None else f"[{block.type}]")
        out = "\n".join(parts).strip() or json.dumps(result.structured_content or {}, ensure_ascii=False)
        if result.is_error:
            out = "Error: " + out
        return out


def _limit(out: str) -> str:
    limit = settings.notion_result_chars
    return out if len(out) <= limit else out[:limit] + "\n…(kısaltıldı)"


def _clean_page(raw: str) -> str:
    """notion-fetch returns JSON with lots of metadata; keep the title, url and page content."""
    try:
        d = json.loads(raw)
        text = d["text"]
    except (ValueError, KeyError, TypeError):
        return raw
    m = re.search(r"<content>\n?(.*?)</content>", text, re.S)
    return f"Page: {d.get('title', '')}\nurl: {d.get('url', '')}\n\n{(m.group(1) if m else text).strip()}"


_TODO = re.compile(r"^(\s*[-*]\s*\[)([ xX])(\]\s*)(.*)$")


async def _set_checkbox(n: "Notion", a: dict) -> str:
    """Check or uncheck every to-do item whose text contains `text`, in one page update."""
    page_id, needle = _str(a, "page_id"), _str(a, "text").casefold()
    checked = a.get("checked", True)
    if isinstance(checked, str):
        checked = checked.strip().lower() in ("true", "1", "yes", "evet")
    raw = await n._server_call("notion-fetch", {"id": page_id})
    if raw.startswith("Error"):
        return raw
    updates: list[dict] = []
    names: list[str] = []
    already = 0
    for line in _clean_page(raw).splitlines():
        m = _TODO.match(line)
        if not m or needle not in m.group(4).casefold():
            continue
        if (m.group(2).lower() == "x") == bool(checked):
            already += 1
            continue
        new = f"{m.group(1)}{'x' if checked else ' '}{m.group(3)}{m.group(4)}"
        if not any(u["old_str"] == line for u in updates):
            updates.append({"old_str": line, "new_str": new, "replace_all_matches": True})
        names.append(m.group(4).strip())
    if not updates:
        note = "nothing to change" if already else "no matching to-do items on that page"
        return json.dumps({"changed": 0, "already_in_that_state": already, "note": note}, ensure_ascii=False)
    out = await n._server_call("notion-update-page", {"page_id": page_id, "command": "update_content", "content_updates": updates})
    if out.startswith("Error"):
        return out
    return json.dumps({"changed": len(names), "items": names[:20], "already_in_that_state": already}, ensure_ascii=False)


def _str(args: dict, key: str, required: bool = True) -> str:
    v = args.get(key)
    if v is None or (isinstance(v, str) and not v.strip()):
        if required:
            raise KeyError(key)
        return ""
    return str(v)


SIMPLE_TOOLS: dict[str, dict[str, Any]] = {
    "notion_search": {
        "needs": "notion-search",
        "description": "Search the user's Notion workspace for pages by keywords. Returns page titles, ids and short excerpts.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "Search keywords, e.g. a page title"}},
            "required": ["query"],
        },
        "map": lambda a: ("notion-search", {"query": _str(a, "query"), "query_type": "internal", "page_size": 6, "max_highlight_length": 160}),
    },
    "notion_read_page": {
        "needs": "notion-fetch",
        "description": "Read the content of a Notion page. Use the page id from notion_search.",
        "parameters": {
            "type": "object",
            "properties": {"page_id": {"type": "string", "description": "Page id or URL from notion_search"}},
            "required": ["page_id"],
        },
        "map": lambda a: ("notion-fetch", {"id": _str(a, "page_id")}),
    },
    "notion_create_page": {
        "needs": "notion-create-pages",
        "description": "Create a new private Notion page with a title and optional text content (plain text or simple Markdown).",
        "parameters": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Page title"},
                "content": {"type": "string", "description": "Page body text; one item per line for lists"},
            },
            "required": ["title"],
        },
        "map": lambda a: (
            "notion-create-pages",
            {"pages": [{"properties": {"title": _str(a, "title")}, "content": _str(a, "content", False)}], "creation_mode": "draft"},
        ),
    },
    "notion_set_checkbox": {
        "needs": "notion-update-page",
        "run": _set_checkbox,
        "description": "Check or uncheck to-do (checkbox) items on a page whose text contains the given words. Changes ALL matching items in one call, so do not read the page first. Use for 'mark X done' and 'uncheck X'.",
        "parameters": {
            "type": "object",
            "properties": {
                "page_id": {"type": "string", "description": "Page id or URL from notion_search"},
                "text": {"type": "string", "description": "Word(s) the to-do item contains, e.g. 'kahve'"},
                "checked": {"type": "boolean", "description": "true = check (done), false = uncheck"},
            },
            "required": ["page_id", "text", "checked"],
        },
    },
    "notion_edit_text": {
        "needs": "notion-update-page",
        "description": "Replace exact existing text on a Notion page with new text (fix a typo, rename an item, change a line). old_text must match the page text exactly and be unique.",
        "parameters": {
            "type": "object",
            "properties": {
                "page_id": {"type": "string", "description": "Page id or URL"},
                "old_text": {"type": "string", "description": "Exact text currently on the page"},
                "new_text": {"type": "string", "description": "Replacement text"},
            },
            "required": ["page_id", "old_text", "new_text"],
        },
        "map": lambda a: (
            "notion-update-page",
            {"page_id": _str(a, "page_id"), "command": "update_content", "content_updates": [{"old_str": _str(a, "old_text"), "new_str": str(a.get("new_text", ""))}]},
        ),
    },
    "notion_append_to_page": {
        "needs": "notion-update-page",
        "description": "Add text to the end of an existing Notion page. Use the page id from notion_search or notion_create_page.",
        "parameters": {
            "type": "object",
            "properties": {
                "page_id": {"type": "string", "description": "Page id or URL"},
                "content": {"type": "string", "description": "Text to add at the end of the page"},
            },
            "required": ["page_id", "content"],
        },
        "map": lambda a: (
            "notion-update-page",
            {"page_id": _str(a, "page_id"), "command": "insert_content", "content": _str(a, "content"), "position": {"type": "end"}},
        ),
    },
}


def _root_error(e: BaseException) -> BaseException:
    while isinstance(e, BaseExceptionGroup) and e.exceptions:
        e = e.exceptions[0]
    return e
