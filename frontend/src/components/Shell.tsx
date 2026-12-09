import { AnimatePresence, motion } from "framer-motion";
import {
  Bell, BookOpen, CheckSquare, ChevronsLeft, ChevronsRight, Flag, Globe2, LayoutDashboard, ListChecks, Menu, Moon,
  Network, Shield, Sparkles, Sun, UserCog,
} from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { viewAs, useViewAs } from "@/lib/api";
import { cx } from "@/lib/format";
import { useMe } from "@/lib/me";

export const NAV = [
  { to: "/", label: "How It Works", icon: BookOpen, end: true },
  { to: "/dashboard", label: "Management dashboard", icon: LayoutDashboard },
  { to: "/lines", label: "Unused billing lines", icon: ListChecks },
  { to: "/priority", label: "Priority review", icon: Flag },
  { to: "/approvals", label: "Approvals", icon: CheckSquare },
  { to: "/countries", label: "Country view", icon: Globe2 },
  { to: "/genie", label: "Ask Genie", icon: Sparkles },
  { to: "/notifications", label: "Notifications", icon: Bell },
  { to: "/data-model", label: "Data model", icon: Network },
  { to: "/admin", label: "Admin & roles", icon: Shield },
];

function useTheme(): [string, () => void] {
  const [t, setT] = useState(() => (document.documentElement.classList.contains("light") ? "light" : "dark"));
  const toggle = () => {
    const n = t === "dark" ? "light" : "dark";
    const el = document.documentElement;
    el.classList.remove("light", "dark");
    el.classList.add(n);
    el.style.colorScheme = n;
    try { localStorage.setItem("uc10.theme", n); } catch { /* ignore */ }
    setT(n);
  };
  return [t, toggle];
}

function ViewAs() {
  const { me } = useMe();
  const va = useViewAs();
  if (!me?.is_admin) return null;
  return (
    <label className="flex items-center gap-1.5 text-ui-sm">
      <UserCog size={15} className="text-primary" />
      <span className="sr-only">View as role</span>
      <select aria-label="View as role" name="view-as" value={va ?? ""} onChange={(e) => viewAs.set(e.target.value || null)}
        className="rounded-lg border border-border bg-background px-2 py-1 text-ui-sm">
        <option value="">View as: myself (Admin)</option>
        {me.personas.map((p) => <option key={p.key} value={p.key}>View as: {p.label}</option>)}
      </select>
    </label>
  );
}

export function Shell({ children }: { children: ReactNode }) {
  const [collapsed, setCollapsed] = useState(() => { try { return localStorage.getItem("uc10.sidebar") === "1"; } catch { return false; } });
  const [mobile, setMobile] = useState(false);
  const [theme, toggleTheme] = useTheme();
  const { me } = useMe();
  const loc = useLocation();
  useEffect(() => { setMobile(false); }, [loc.pathname]);
  useEffect(() => { try { localStorage.setItem("uc10.sidebar", collapsed ? "1" : "0"); } catch { /* ignore */ } }, [collapsed]);

  const nav = (
    <nav className="flex flex-col gap-0.5 p-2" aria-label="Main">
      {NAV.map((n) => (
        <NavLink key={n.to} to={n.to} end={n.end} title={n.label}
          className={({ isActive }) => cx("flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-ui-base transition",
            isActive ? "bg-primary/15 font-semibold text-primary" : "text-muted-foreground hover:bg-muted hover:text-foreground")}>
          <n.icon size={17} className="shrink-0" />
          {!collapsed && <span className="truncate">{n.label}</span>}
        </NavLink>
      ))}
    </nav>
  );
  return (
    <div className="flex h-screen flex-col">
      <header className="flex h-14 shrink-0 items-center gap-3 border-b border-border bg-sidebar px-3">
        <button className="rounded p-1.5 hover:bg-muted md:hidden" aria-label="Open menu" onClick={() => setMobile(true)}><Menu size={18} /></button>
        <div className="flex items-center gap-2">
          <div className="grid h-8 w-8 place-items-center rounded-lg bg-primary font-black text-primary-foreground">UB</div>
          <div className="leading-tight">
            <div className="text-ui-md font-bold">Unused Billing &amp; LTC Flip Tracking</div>
            <div className="text-ui-xs text-muted-foreground">Stryker Use-Case-10 · synthetic data</div>
          </div>
        </div>
        <div className="ml-auto flex items-center gap-3">
          <ViewAs />
          {me && (
            <div className="hidden text-right leading-tight sm:block" data-testid="identity">
              <div className="text-ui-sm font-semibold">{me.view_as ? `Acting as ${me.role_label}` : me.role_label}{me.countries.length ? ` · ${me.countries.join(", ")}` : ""}</div>
              <div className="text-ui-xs text-muted-foreground">{me.email}</div>
            </div>
          )}
          <button onClick={toggleTheme} aria-label="Toggle theme" className="rounded-lg border border-border p-1.5 hover:bg-muted">
            {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
          </button>
        </div>
      </header>
      <div className="flex min-h-0 flex-1">
        <aside className={cx("hidden shrink-0 flex-col border-r border-border bg-sidebar transition-all md:flex", collapsed ? "w-14" : "w-60")}>
          <div className="flex-1 overflow-y-auto">{nav}</div>
          <button onClick={() => setCollapsed((c) => !c)} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            className="m-2 flex items-center justify-center rounded-lg p-2 text-muted-foreground hover:bg-muted">
            {collapsed ? <ChevronsRight size={16} /> : <ChevronsLeft size={16} />}
          </button>
        </aside>
        <AnimatePresence>
          {mobile && (
            <motion.div className="fixed inset-0 z-40 bg-black/50 md:hidden" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={() => setMobile(false)}>
              <motion.aside initial={{ x: -260 }} animate={{ x: 0 }} exit={{ x: -260 }} transition={{ type: "spring", stiffness: 260, damping: 30 }}
                className="h-full w-64 bg-sidebar" onClick={(e) => e.stopPropagation()}>{nav}</motion.aside>
            </motion.div>
          )}
        </AnimatePresence>
        <main className="min-w-0 flex-1 overflow-y-auto p-4 md:p-6" id="main">{children}</main>
      </div>
    </div>
  );
}
