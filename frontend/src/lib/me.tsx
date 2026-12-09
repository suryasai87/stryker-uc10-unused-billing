import { createContext, useContext, type ReactNode } from "react";
import { useApi } from "./api";
import type { Me } from "./types";

const Ctx = createContext<{ me: Me | null; loading: boolean; reload: () => void }>({ me: null, loading: true, reload: () => {} });
export function MeProvider({ children }: { children: ReactNode }) {
  const { data, loading, reload } = useApi<Me>("/api/me");
  return <Ctx.Provider value={{ me: data, loading, reload }}>{children}</Ctx.Provider>;
}
export const useMe = () => useContext(Ctx);
export const can = (me: Me | null, perm: string) => !!me && me.permissions.includes(perm);
