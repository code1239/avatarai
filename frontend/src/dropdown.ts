/**
 * Styled dropdown that wraps a hidden native <select>.
 * The <select> stays the source of truth (value, options, "change" events), so the rest of the
 * app keeps using it unchanged; option lists rebuilt later are picked up automatically.
 */
export function enhanceSelect(select: HTMLSelectElement, icon = ""): void {
  const wrap = document.createElement("div");
  wrap.className = "dd";
  const button = document.createElement("button");
  button.type = "button";
  button.className = "dd-btn";
  button.setAttribute("aria-haspopup", "listbox");
  button.setAttribute("aria-expanded", "false");
  button.title = select.title;
  const menu = document.createElement("div");
  menu.className = "dd-menu panel";
  menu.setAttribute("role", "listbox");
  menu.hidden = true;

  select.hidden = true;
  select.parentElement!.insertBefore(wrap, select);
  wrap.append(select, button, menu);

  const render = () => {
    const current = select.selectedOptions[0];
    button.innerHTML = `${icon}<span class="dd-label"></span><svg class="dd-caret" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="m6 9 6 6 6-6"/></svg>`;
    button.querySelector(".dd-label")!.textContent = current?.text ?? "";
    menu.replaceChildren(
      ...[...select.options].map((o) => {
        const item = document.createElement("button");
        item.type = "button";
        item.className = "dd-item";
        item.setAttribute("role", "option");
        item.setAttribute("aria-selected", String(o.selected));
        item.textContent = o.text;
        item.title = o.text;
        item.onclick = () => {
          close();
          if (select.value !== o.value) {
            select.value = o.value;
            select.dispatchEvent(new Event("change"));
            render();
          }
        };
        return item;
      }),
    );
  };

  const open = () => {
    render();
    menu.hidden = false;
    // keep the menu on screen: it is right-aligned to the button, shift it if it spills left
    menu.style.right = "0px";
    const left = menu.getBoundingClientRect().left;
    if (left < 16) menu.style.right = `${left - 16}px`;
    button.setAttribute("aria-expanded", "true");
    (menu.querySelector('[aria-selected="true"]') as HTMLElement | null)?.focus();
  };
  const close = () => {
    menu.hidden = true;
    button.setAttribute("aria-expanded", "false");
  };

  // let existing listeners on the <select> (e.g. "ask for mic permission") run first
  button.addEventListener("pointerdown", () => select.dispatchEvent(new Event("pointerdown")));
  button.onclick = () => (menu.hidden ? open() : close());
  document.addEventListener("pointerdown", (e) => {
    if (!wrap.contains(e.target as Node)) close();
  });
  wrap.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      close();
      button.focus();
    } else if ((e.key === "ArrowDown" || e.key === "ArrowUp") && !menu.hidden) {
      e.preventDefault();
      const items = [...menu.querySelectorAll<HTMLElement>(".dd-item")];
      const i = items.indexOf(document.activeElement as HTMLElement);
      items[(i + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length]?.focus();
    }
  });

  // re-render when the app rebuilds the options or sets .value programmatically
  new MutationObserver(render).observe(select, { childList: true, subtree: true, characterData: true });
  const desc = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value")!;
  Object.defineProperty(select, "value", {
    get: () => desc.get!.call(select),
    set: (v) => {
      desc.set!.call(select, v);
      render();
    },
  });
  render();
}
