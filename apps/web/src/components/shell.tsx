"use client";

// The app shell: a smart sidebar (context-aware, badges, activity, project switcher, search),
// a bottom bar on phones, and the white workspace panel the pages render into.

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { createContext, Suspense, useContext, useEffect, useMemo, useRef, useState } from "react";
import { Icon, type IconName } from "@/components/icons";
import { api, type ProjectSummary } from "@/lib/api";

export type Section = "overview" | "sheets" | "review" | "network" | "documents" | "rulebook" | "glyphs" | "coverage";

export const SECTIONS: { key: Section; label: string; icon: IconName }[] = [
  { key: "overview", label: "Overview", icon: "spark" },
  { key: "sheets", label: "Sheets", icon: "sheets" },
  { key: "review", label: "Review", icon: "review" },
  { key: "network", label: "Network", icon: "network" },
  { key: "documents", label: "Outputs", icon: "document" },
  { key: "rulebook", label: "Rulebook", icon: "rulebook" },
  { key: "glyphs", label: "Glyphs", icon: "glyphs" },
  { key: "coverage", label: "Coverage", icon: "coverage" },
];

const LAST_PROJECT = "diq:last-project";
const COLLAPSED = "diq:sidebar-collapsed";

function store(key: string, value?: string): string | null {
  try {
    if (value === undefined) return window.localStorage.getItem(key);
    window.localStorage.setItem(key, value);
  } catch {
    /* private window or blocked storage: the default is fine */
  }
  return null;
}

const SearchCtx = createContext<{ open: () => void }>({ open: () => {} });
export const useSearch = () => useContext(SearchCtx);

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  if (pathname.startsWith("/login")) return <>{children}</>;      // the sign-in page stands alone
  return <Workspace>{children}</Workspace>;
}

function Workspace({ children }: { children: React.ReactNode }) {
  const [searching, setSearching] = useState(false);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearching(true);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <SearchCtx.Provider value={{ open: () => setSearching(true) }}>
      <div className="flex min-h-screen">
        <Suspense fallback={<div className="hidden w-[88px] shrink-0 sm:block" />}>
          <Sidebar />
        </Suspense>
        <main className="min-w-0 flex-1 pb-20 sm:p-3 sm:pb-3 sm:pl-0">
          <div className="min-h-screen bg-white px-5 py-5 sm:min-h-[calc(100vh-24px)] sm:rounded-[28px] sm:px-10 sm:py-8 sm:shadow-[0_1px_2px_rgba(0,0,0,0.04)]">
            {children}
          </div>
        </main>
      </div>
      {searching && (
        <Suspense>
          <SearchPalette onClose={() => setSearching(false)} />
        </Suspense>
      )}
    </SearchCtx.Provider>
  );
}

/** The project in view: the one in the URL, else the last one opened, else the first. */
function useActiveProject(): { id: string | null; projects: ProjectSummary[] } {
  const pathname = usePathname();
  const fromUrl = pathname.match(/^\/projects\/([^/]+)/)?.[1] ?? null;
  const projects = useQuery({ queryKey: ["projects"], queryFn: api.projects, refetchInterval: 5000 });
  const [last, setLast] = useState<string | null>(null);
  const [mounted, setMounted] = useState(false);
  useEffect(() => {
    if (fromUrl) store(LAST_PROJECT, fromUrl);
    setLast(fromUrl ?? store(LAST_PROJECT));
    setMounted(true);
  }, [fromUrl]);
  // the server knows no projects yet: render them only once mounted, so hydration matches
  const list = mounted ? (projects.data ?? []) : [];
  const id = fromUrl ?? (list.some((p) => p.id === last) ? last : list[0]?.id ?? null);
  return { id, projects: list };
}

function running(p: ProjectSummary): string[] {
  const out: string[] = [];
  if (p.text_status === "building" || p.text_status === "decoding") out.push("Reading drawing text");
  if (p.legend_status === "running") out.push("Reading the legend");
  if (p.extract_status === "running") out.push("Finding symbols and tags");
  if (p.graph_status === "running") out.push("Building the cross-sheet graph");
  if (p.document_status === "running") out.push("Writing the document");
  const busy = (p.sheets_by_status.queued ?? 0) + (p.sheets_by_status.processing ?? 0);
  if (busy) out.push(`Processing ${busy} pages`);
  return out;
}

function Sidebar() {
  const pathname = usePathname();
  const params = useSearchParams();
  const { open: openSearch } = useSearch();
  const { id, projects } = useActiveProject();
  const project = projects.find((p) => p.id === id) ?? null;
  const inProject = pathname.startsWith("/projects/");
  const section: Section | null = inProject
    ? pathname.includes("/sheets/")
      ? "review"
      : ((params.get("tab") as Section) ?? "overview")
    : null;
  const [collapsed, setCollapsed] = useState(true);
  useEffect(() => setCollapsed(store(COLLAPSED) !== "0"), []);
  const toggle = () => {
    setCollapsed((c) => {
      store(COLLAPSED, c ? "0" : "1");
      return !c;
    });
  };

  // the same count the Review page shows: items waiting, connectors aside (they are under Network)
  const pending = useQuery({
    queryKey: ["pending", project?.id],
    queryFn: () => api.nodes(project!.id, undefined, "needs_review"),
    enabled: !!project,
    staleTime: 60_000,
  });
  const badges: Partial<Record<Section, number>> = {};
  const waiting = pending.data?.filter((n) => n.type !== "Connector").length;
  if (waiting) badges.review = waiting;
  const warn = project?.graph_report?.findings
    ? Object.entries(project.graph_report.findings).reduce(
        (n, [k, v]) => n + (["connector_label_mismatch", "line_fluid_conflict", "loop_incomplete"].includes(k) ? v : 0),
        0,
      )
    : 0;
  if (warn) badges.network = warn;
  const jobs = projects.flatMap((p) => running(p).map((j) => ({ project: p.name, job: j })));

  const width = collapsed ? "w-[88px]" : "w-[232px]";
  return (
    <>
      <aside className={`sticky top-0 hidden h-screen shrink-0 flex-col py-4 transition-[width] sm:flex ${width}`}>
        <div className={`flex items-center ${collapsed ? "flex-col gap-4" : "gap-3 px-5"}`}>
          <Link href="/" aria-label="DrawingIQ home" className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-ink text-[15px] font-bold tracking-tight text-white">
            <span className="whitespace-nowrap">
              d<span className="text-brand">iq</span>
            </span>
          </Link>
          {!collapsed && <span className="text-lg font-semibold tracking-tight">DrawingIQ</span>}
        </div>

        <ProjectSwitcher collapsed={collapsed} projects={projects} current={project} />

        <nav className={`mt-4 flex flex-1 flex-col gap-1 overflow-y-auto no-scrollbar ${collapsed ? "items-center px-2" : "px-3"}`}>
          <NavItem collapsed={collapsed} icon="search" label="Search" onClick={openSearch} hint="⌘K" />
          <NavItem collapsed={collapsed} icon="home" label="Home" href="/" active={pathname === "/"} />
          {project && (
            <>
              {!collapsed && (
                <p className="mt-4 mb-1 truncate px-3 text-xs font-semibold uppercase tracking-wide text-muted">{project.name}</p>
              )}
              {collapsed && <div className="my-2 h-px w-10 bg-line" />}
              {SECTIONS.map((s) => (
                <NavItem
                  key={s.key}
                  collapsed={collapsed}
                  icon={s.icon}
                  label={s.label}
                  href={s.key === "overview" ? `/projects/${project.id}` : `/projects/${project.id}?tab=${s.key}`}
                  active={section === s.key && pathname.startsWith(`/projects/${project.id}`)}
                  badge={badges[s.key]}
                />
              ))}
            </>
          )}
        </nav>

        <div className={`mt-2 flex gap-1 ${collapsed ? "flex-col items-center" : "flex-col px-3"}`}>
          <Activity collapsed={collapsed} jobs={jobs} projects={projects} />
          <NavItem collapsed={collapsed} icon="settings" label="Settings" href="/settings" active={pathname === "/settings"} />
          <Help collapsed={collapsed} />
          <SignOut collapsed={collapsed} />
          <NavItem collapsed={collapsed} icon={collapsed ? "expand" : "collapse"} label={collapsed ? "Expand" : "Collapse"} onClick={toggle} />
        </div>
      </aside>
      <MobileNav project={project} section={section} pathname={pathname} badges={badges} openSearch={openSearch} />
    </>
  );
}

function NavItem({
  collapsed,
  icon,
  label,
  href,
  onClick,
  active,
  badge,
  hint,
  dot,
}: {
  collapsed: boolean;
  icon: IconName;
  label: string;
  href?: string;
  onClick?: () => void;
  active?: boolean;
  badge?: number;
  hint?: string;
  dot?: boolean;
}) {
  const I = Icon[icon];
  const cls = collapsed
    ? `relative flex w-[72px] flex-col items-center gap-1 rounded-2xl px-1 py-2 text-[11.5px] ${active ? "bg-white text-ink shadow-sm" : "text-ink/80 hover:bg-white/70"}`
    : `relative flex w-full items-center gap-3 rounded-xl px-3 py-2 text-sm ${active ? "bg-white font-medium text-ink shadow-sm" : "text-ink/80 hover:bg-white/70"}`;
  const inner = (
    <>
      <span className="relative">
        <I className={`h-[22px] w-[22px] ${active ? "text-ok" : ""}`} />
        {dot && <span className="absolute -right-0.5 -top-0.5 h-2.5 w-2.5 animate-pulse rounded-full bg-brand ring-2 ring-canvas" />}
        {collapsed && !!badge && (
          <span className="absolute -right-3 -top-2 min-w-[18px] rounded-full bg-ink px-1 text-center text-[10px] font-semibold leading-[18px] text-white">
            {badge > 999 ? `${(badge / 1000).toFixed(badge >= 9950 ? 0 : 1)}k` : badge}
          </span>
        )}
      </span>
      <span className={collapsed ? "leading-tight" : "flex-1 text-left"}>{label}</span>
      {!collapsed && !!badge && (
        <span className="rounded-full bg-ink px-2 text-[11px] font-semibold leading-5 text-white">{badge.toLocaleString()}</span>
      )}
      {!collapsed && hint && <kbd className="rounded border border-line px-1.5 text-[11px] text-muted">{hint}</kbd>}
    </>
  );
  const title = collapsed && badge ? `${label} (${badge.toLocaleString()})` : label;
  return href ? (
    <Link href={href} className={cls} title={title} aria-current={active ? "page" : undefined}>
      {inner}
    </Link>
  ) : (
    <button type="button" onClick={onClick} className={cls} title={title}>
      {inner}
    </button>
  );
}

function usePopover() {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);
  return { open, setOpen, ref };
}

function ProjectSwitcher({
  collapsed,
  projects,
  current,
}: {
  collapsed: boolean;
  projects: ProjectSummary[];
  current: ProjectSummary | null;
}) {
  const { open, setOpen, ref } = usePopover();
  const initials = (current?.name ?? "+")
    .split(/\s+/)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase())
    .join("");
  return (
    <div ref={ref} className={`relative mt-5 ${collapsed ? "flex justify-center" : "px-3"}`}>
      <button
        type="button"
        onClick={() => setOpen(!open)}
        className={`flex items-center gap-3 rounded-2xl ${collapsed ? "p-1" : "w-full p-2 hover:bg-white/70"}`}
        title={current ? `Project: ${current.name}` : "Choose a project"}
      >
        <span className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-gradient-to-br from-brand to-lime text-sm font-semibold text-white ring-2 ring-white">
          {initials}
        </span>
        {!collapsed && (
          <span className="min-w-0 text-left">
            <span className="block truncate text-sm font-medium">{current?.name ?? "No project"}</span>
            <span className="block truncate text-xs text-muted">{current?.client ?? "Switch project"}</span>
          </span>
        )}
      </button>
      {open && (
        <div className={`absolute z-40 w-64 rounded-2xl border border-line bg-white p-2 shadow-xl ${collapsed ? "left-[76px] top-0" : "left-3 top-14"}`}>
          <p className="px-2 pb-1 pt-1 text-xs font-semibold uppercase tracking-wide text-muted">Projects</p>
          {projects.map((p) => (
            <Link
              key={p.id}
              href={`/projects/${p.id}`}
              onClick={() => setOpen(false)}
              className={`flex items-center justify-between rounded-xl px-2 py-2 text-sm hover:bg-paper ${p.id === current?.id ? "font-medium" : ""}`}
            >
              <span className="truncate">{p.name}</span>
              <span className="text-xs text-muted">{p.sheet_count} sheets</span>
            </Link>
          ))}
          <Link href="/#new-project" onClick={() => setOpen(false)} className="mt-1 flex items-center gap-2 rounded-xl px-2 py-2 text-sm text-accent hover:bg-paper">
            <Icon.plus className="h-4 w-4" /> New project
          </Link>
        </div>
      )}
    </div>
  );
}

function Activity({
  collapsed,
  jobs,
  projects,
}: {
  collapsed: boolean;
  jobs: { project: string; job: string }[];
  projects: ProjectSummary[];
}) {
  const { open, setOpen, ref } = usePopover();
  const recent = projects
    .flatMap((p) => [
      p.document_report?.generated ? { project: p.name, text: `Document and registers written ${p.document_report.generated}` } : null,
      p.graph_report?.matching?.rate != null
        ? { project: p.name, text: `Graph built: ${Math.round(p.graph_report.matching.rate * 1000) / 10}% of connectors matched` }
        : null,
    ])
    .filter(Boolean) as { project: string; text: string }[];
  return (
    <div ref={ref} className="relative">
      <NavItem collapsed={collapsed} icon="bell" label="Activity" onClick={() => setOpen(!open)} dot={jobs.length > 0} />
      {open && (
        <div className={`absolute bottom-0 z-40 w-72 rounded-2xl border border-line bg-white p-3 shadow-xl ${collapsed ? "left-[76px]" : "left-[218px]"}`}>
          <p className="text-xs font-semibold uppercase tracking-wide text-muted">Running</p>
          {jobs.length ? (
            <ul className="mt-1 space-y-1 text-sm">
              {jobs.map((j, i) => (
                <li key={i} className="flex items-center gap-2">
                  <span className="h-2 w-2 animate-pulse rounded-full bg-brand" />
                  {j.job} <span className="text-muted">· {j.project}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-1 text-sm text-muted">Nothing running.</p>
          )}
          {recent.length > 0 && (
            <>
              <p className="mt-3 text-xs font-semibold uppercase tracking-wide text-muted">Latest</p>
              <ul className="mt-1 space-y-1 text-sm">
                {recent.map((r, i) => (
                  <li key={i}>{r.text}</li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}
    </div>
  );
}

function Help({ collapsed }: { collapsed: boolean }) {
  const { open, setOpen, ref } = usePopover();
  return (
    <div ref={ref} className="relative">
      <NavItem collapsed={collapsed} icon="help" label="Help" onClick={() => setOpen(!open)} />
      {open && (
        <div className={`absolute bottom-0 z-40 w-80 rounded-2xl border border-line bg-white p-4 text-sm shadow-xl ${collapsed ? "left-[76px]" : "left-[218px]"}`}>
          <p className="font-semibold">How a project runs</p>
          <ol className="mt-2 list-decimal space-y-1 pl-5 text-muted">
            <li>Upload the legend PDF, then the drawing sets.</li>
            <li>Read the drawing text, then the legend (Rulebook).</li>
            <li>Find symbols and tags; review what is unsure.</li>
            <li>Build the cross-sheet graph (Network).</li>
            <li>Write the document and registers (Outputs).</li>
          </ol>
          <p className="mt-3 text-muted">
            <kbd className="rounded border border-line px-1.5 text-xs">⌘K</kbd> searches drawings, tags and line numbers.
          </p>
        </div>
      )}
    </div>
  );
}

function SignOut({ collapsed }: { collapsed: boolean }) {
  const me = useQuery({ queryKey: ["me"], queryFn: api.me, staleTime: 300_000 });
  return (
    <NavItem
      collapsed={collapsed}
      icon="signout"
      label="Sign out"
      hint={!collapsed && me.data?.email ? me.data.email.split("@")[0] : undefined}
      onClick={async () => {
        try {
          await api.logout();
        } finally {
          window.location.href = "/login";
        }
      }}
    />
  );
}

function MobileNav({
  project,
  section,
  pathname,
  badges,
  openSearch,
}: {
  project: ProjectSummary | null;
  section: Section | null;
  pathname: string;
  badges: Partial<Record<Section, number>>;
  openSearch: () => void;
}) {
  const items = [
    { key: "home", label: "Home", icon: "home" as IconName, href: "/", active: pathname === "/" },
    { key: "settings", label: "Settings", icon: "settings" as IconName, href: "/settings", active: pathname === "/settings" },
    ...(project
      ? SECTIONS.slice(0, 5).map((s) => ({
          key: s.key,
          label: s.label,
          icon: s.icon,
          href: s.key === "overview" ? `/projects/${project.id}` : `/projects/${project.id}?tab=${s.key}`,
          active: section === s.key,
          badge: badges[s.key],
        }))
      : []),
  ];
  return (
    <nav className="no-scrollbar fixed inset-x-0 bottom-0 z-30 flex gap-1 overflow-x-auto border-t border-line bg-white/95 px-2 py-1.5 backdrop-blur sm:hidden">
      <button type="button" onClick={openSearch} className="flex min-w-[64px] flex-col items-center gap-0.5 rounded-xl px-2 py-1 text-[11px] text-ink/80">
        <Icon.search className="h-5 w-5" />
        Search
      </button>
      {items.map((it) => {
        const I = Icon[it.icon];
        return (
          <Link
            key={it.key}
            href={it.href}
            className={`relative flex min-w-[64px] flex-col items-center gap-0.5 rounded-xl px-2 py-1 text-[11px] ${it.active ? "bg-brand-soft text-ok" : "text-ink/80"}`}
          >
            <I className="h-5 w-5" />
            {it.label}
            {"badge" in it && !!it.badge && <span className="absolute right-2 top-0.5 h-2 w-2 rounded-full bg-ink" />}
          </Link>
        );
      })}
    </nav>
  );
}

// ---------------------------------------------------------------- search

type Hit = { kind: string; title: string; detail: string; href: string };

function SearchPalette({ onClose }: { onClose: () => void }) {
  const router = useRouter();
  const { id, projects } = useActiveProject();
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const sheets = useQuery({ queryKey: ["sheets", id], queryFn: () => api.sheets(id!), enabled: !!id });
  const tags = useQuery({
    queryKey: ["search-index", id],
    enabled: !!id,
    staleTime: 60_000,
    queryFn: async () => {
      const kinds = ["Instrument", "Equipment", "LineNumber"];
      const lists = await Promise.all(kinds.map((t) => api.nodes(id!, t)));
      return lists.flat();
    },
  });

  const hits: Hit[] = useMemo(() => {
    const s = q.trim().toLowerCase();
    const out: Hit[] = [];
    for (const p of projects) {
      if (!s || p.name.toLowerCase().includes(s))
        out.push({ kind: "Project", title: p.name, detail: `${p.client ?? ""} · ${p.sheet_count} sheets`, href: `/projects/${p.id}` });
    }
    if (!s) return out.slice(0, 8);
    for (const sh of sheets.data ?? []) {
      const hay = `${sh.drawing_no ?? ""} ${sh.title ?? ""}`.toLowerCase();
      if (hay.includes(s))
        out.push({ kind: "Drawing", title: (sh.drawing_no ?? `page ${sh.page_index + 1}`).replace("KMS-PR-PID-", ""), detail: sh.title ?? "", href: `/projects/${id}/sheets/${sh.id}` });
    }
    const sheetNo = new Map((sheets.data ?? []).map((sh) => [sh.id, (sh.drawing_no ?? "").replace("KMS-PR-PID-", "")]));
    for (const n of tags.data ?? []) {
      if (n.key && n.key.toLowerCase().includes(s) && n.sheet_id)
        out.push({ kind: n.type === "LineNumber" ? "Line" : n.type, title: n.key, detail: `on ${sheetNo.get(n.sheet_id) ?? "sheet"}`, href: `/projects/${id}/sheets/${n.sheet_id}` });
      if (out.length > 60) break;
    }
    return out.slice(0, 40);
  }, [q, projects, sheets.data, tags.data, id]);

  useEffect(() => setSel(0), [q]);
  const go = (h: Hit) => {
    router.push(h.href);
    onClose();
  };

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-ink/30 p-4 pt-[12vh] backdrop-blur-sm" onMouseDown={onClose}>
      <div className="w-full max-w-xl overflow-hidden rounded-3xl bg-white shadow-2xl" onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-3 border-b border-line px-5 py-4">
          <Icon.search className="h-5 w-5 text-muted" />
          <input
            autoFocus
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") onClose();
              if (e.key === "ArrowDown") setSel((i) => Math.min(i + 1, hits.length - 1));
              if (e.key === "ArrowUp") setSel((i) => Math.max(i - 1, 0));
              if (e.key === "Enter" && hits[sel]) go(hits[sel]);
            }}
            placeholder="Search drawings, tags, line numbers…"
            className="flex-1 bg-transparent text-base outline-none"
          />
          <button type="button" onClick={onClose} aria-label="Close search" className="text-muted hover:text-ink">
            <Icon.close className="h-5 w-5" />
          </button>
        </div>
        <ul className="max-h-[50vh] overflow-y-auto p-2">
          {hits.map((h, i) => (
            <li key={`${h.kind}-${h.title}-${h.href}-${i}`}>
              <button
                type="button"
                onMouseEnter={() => setSel(i)}
                onClick={() => go(h)}
                className={`flex w-full items-center gap-3 rounded-xl px-3 py-2 text-left text-sm ${i === sel ? "bg-paper" : ""}`}
              >
                <span className="w-20 shrink-0 text-xs font-semibold uppercase tracking-wide text-muted">{h.kind}</span>
                <span className="min-w-0 flex-1 truncate font-medium">{h.title}</span>
                <span className="max-w-[45%] truncate text-xs text-muted">{h.detail}</span>
              </button>
            </li>
          ))}
          {q && !hits.length && (
            <li className="px-3 py-6 text-center text-sm text-muted">
              {tags.isLoading ? "Loading tags…" : "Nothing matches."}
            </li>
          )}
        </ul>
      </div>
    </div>
  );
}
