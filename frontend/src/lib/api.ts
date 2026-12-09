// Fetch layer: one place that adds the View-as header (admins only, honoured server-side) and turns errors into
// typed ApiError. Reads come back as envelopes {source, as_of, degraded_reason, ...}.
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";

export type Source = "lakebase" | "warehouse" | "synthetic";
export interface Envelope {
  source?: Source;
  as_of?: string | null;
  degraded_reason?: string | null;
}

export class ApiError extends Error {
  status: number;
  code: string;
  body: Record<string, unknown>;
  constructor(status: number, body: Record<string, unknown>) {
    super(String(body.detail ?? `HTTP ${status}`));
    this.status = status;
    this.code = String(body.code ?? "error");
    this.body = body;
  }
}

// ---------------------------------------------------------------- tiny external stores
type Listener = () => void;
function store<T>(read: () => T) {
  const ls = new Set<Listener>();
  let snap = read();
  return {
    get: () => snap,
    refresh: () => { snap = read(); ls.forEach((l) => l()); },
    subscribe: (l: Listener) => { ls.add(l); return () => { ls.delete(l); }; },
  };
}

const VIEW_AS_KEY = "uc10.viewAs";
const viewAsStore = store<string | null>(() => {
  try { return localStorage.getItem(VIEW_AS_KEY); } catch { return null; }
});
export const viewAs = {
  get: viewAsStore.get,
  set(v: string | null) {
    try { if (v) localStorage.setItem(VIEW_AS_KEY, v); else localStorage.removeItem(VIEW_AS_KEY); } catch { /* ignore */ }
    viewAsStore.refresh();
    bumpData();
  },
  reload: viewAsStore.refresh,
  subscribe: viewAsStore.subscribe,
};
export function useViewAs(): string | null {
  return useSyncExternalStore(viewAs.subscribe, viewAs.get, viewAs.get);
}

let version = 0;
const dataStore = store<number>(() => version);
export function bumpData() { version += 1; dataStore.refresh(); }
export function useDataVersion(): number {
  return useSyncExternalStore(dataStore.subscribe, dataStore.get, dataStore.get);
}

// ---------------------------------------------------------------- fetch
export async function api<T = unknown>(path: string, opts: { method?: string; body?: unknown; signal?: AbortSignal } = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  const va = viewAs.get();
  if (va) headers["X-View-As"] = va;
  const res = await fetch(path, { method: opts.method ?? "GET", headers, signal: opts.signal,
    body: opts.body === undefined ? undefined : JSON.stringify(opts.body) });
  let body: unknown = null;
  const text = await res.text();
  try { body = text ? JSON.parse(text) : null; } catch { body = { detail: text.slice(0, 300) }; }
  if (!res.ok) throw new ApiError(res.status, (body as Record<string, unknown>) ?? {});
  return body as T;
}

export const post = <T = unknown>(path: string, body: unknown = {}) => api<T>(path, { method: "POST", body });

export function useApi<T>(path: string | null): { data: T | null; error: ApiError | Error | null; loading: boolean; reload: () => void } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | Error | null>(null);
  const [loading, setLoading] = useState<boolean>(!!path);
  const [tick, setTick] = useState(0);
  const dv = useDataVersion();
  const va = useViewAs();
  const seq = useRef(0);
  useEffect(() => {
    if (!path) { setLoading(false); return; }
    const my = ++seq.current;
    const ctrl = new AbortController();
    setLoading(true);
    api<T>(path, { signal: ctrl.signal })
      .then((d) => { if (my === seq.current) { setData(d); setError(null); } })
      .catch((e: unknown) => {
        if (my !== seq.current || (e instanceof DOMException && e.name === "AbortError")) return;
        setError(e instanceof Error ? e : new Error(String(e)));
      })
      .finally(() => { if (my === seq.current) setLoading(false); });
    return () => { ctrl.abort(); };
  }, [path, tick, dv, va]);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { data, error, loading, reload };
}
