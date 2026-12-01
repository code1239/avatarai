/** Remembers the last dropped VRM file and UI prefs in this browser (IndexedDB/localStorage). */
const DB = "avatarai", STORE = "files";

function db(): Promise<IDBDatabase> {
  return new Promise((res, rej) => {
    const r = indexedDB.open(DB, 1);
    r.onupgradeneeded = () => r.result.createObjectStore(STORE);
    r.onsuccess = () => res(r.result);
    r.onerror = () => rej(r.error);
  });
}

export async function saveVrm(buf: ArrayBuffer) {
  try {
    const d = await db();
    d.transaction(STORE, "readwrite").objectStore(STORE).put(buf, "vrm");
  } catch {
    /* storage unavailable: fine */
  }
}

export async function loadVrm(): Promise<ArrayBuffer | null> {
  try {
    const d = await db();
    return await new Promise((res) => {
      const r = d.transaction(STORE).objectStore(STORE).get("vrm");
      r.onsuccess = () => res((r.result as ArrayBuffer) ?? null);
      r.onerror = () => res(null);
    });
  } catch {
    return null;
  }
}

export function pref<T>(key: string, fallback: T): T {
  try {
    const v = localStorage.getItem("avatarai." + key);
    return v === null ? fallback : (JSON.parse(v) as T);
  } catch {
    return fallback;
  }
}

export function setPref(key: string, value: unknown) {
  try {
    localStorage.setItem("avatarai." + key, JSON.stringify(value));
  } catch {
    /* ignore */
  }
}
