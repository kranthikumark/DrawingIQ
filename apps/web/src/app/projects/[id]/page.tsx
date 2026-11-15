"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, use, useMemo, useRef, useState } from "react";
import { DocumentBar } from "@/components/document";
import { SheetItemsPanel } from "@/components/extraction";
import { NetworkPanel } from "@/components/graph";
import { Icon } from "@/components/icons";
import { PipelineCard, ProjectResults, projectStage, WorkspaceCards } from "@/components/project-overview";
import { Rulebook } from "@/components/rulebook";
import { SECTIONS, type Section } from "@/components/shell";
import { GlyphsPanel, SheetTextPanel } from "@/components/text-layer";
import { Badge, Hero, Initials, Pill, PillLink, SectionTitle } from "@/components/ui";
import { api, type FileRole, type ProjectSummary, type Sheet } from "@/lib/api";

const BLURB: Record<Section, string> = {
  overview: "",
  sheets: "Every page of the drawing sets, with what was read from it. Open a sheet to see its text and items.",
  review: "Items the app was unsure of, by sheet, most first. Accept, correct or reject each in the viewer.",
  network: "Off-sheet connectors paired across drawings, lines traced through sheets, control loops and QA findings.",
  documents: "The project document, drawing by drawing, and the Excel registers, written from accepted items.",
  rulebook: "The legend as data: code tables, symbols and the questions it leaves open.",
  glyphs: "The stroke font as a dictionary of glyph shapes. Name a shape once and every sheet re-reads it.",
  coverage: "The drawing register against the uploaded sheets: what is present, missing or unregistered.",
};

export default function ProjectPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return (
    <Suspense fallback={<p className="text-sm text-muted">Loading…</p>}>
      <Workspace id={id} />
    </Suspense>
  );
}

function Workspace({ id }: { id: string }) {
  const params = useSearchParams();
  const section = (SECTIONS.some((s) => s.key === params.get("tab")) ? params.get("tab") : "overview") as Section;
  const qc = useQueryClient();
  const project = useQuery({
    queryKey: ["project", id],
    queryFn: async () => {
      const p = await api.project(id);
      if (p.text_status === "done") qc.invalidateQueries({ queryKey: ["sheets", id] });
      if (p.legend_status !== "running") qc.invalidateQueries({ queryKey: ["rulebook", id] });
      if (p.extract_status === "done") qc.invalidateQueries({ queryKey: ["sheets", id] });
      if (p.graph_status === "done") qc.invalidateQueries({ queryKey: ["graph", id] });
      qc.invalidateQueries({ queryKey: ["projects"] });
      return p;
    },
    refetchInterval: (q) =>
      q.state.data?.text_status === "building" ||
      q.state.data?.text_status === "decoding" ||
      q.state.data?.legend_status === "running" ||
      q.state.data?.extract_status === "running" ||
      q.state.data?.graph_status === "running" ||
      q.state.data?.document_status === "running"
        ? 3000
        : false,
  });

  const sheets = useQuery({
    queryKey: ["sheets", id],
    queryFn: () => api.sheets(id),
    refetchInterval: (q) =>
      q.state.data?.some((s) => s.status === "queued" || s.status === "processing") ? 1500 : false,
  });

  const busy = sheets.data?.filter((s) => s.status === "queued" || s.status === "processing").length ?? 0;
  const p = project.data;
  if (project.error) return <p className="text-sm text-bad">{project.error.message}</p>;
  if (!p) return <p className="text-sm text-muted">Loading…</p>;
  const stage = projectStage(p);
  const hasSheets = (sheets.data?.length ?? 0) > 0;

  if (section === "overview")
    return (
      <div className="space-y-12">
        <Hero
          title={p.name}
          eyebrow={
            <Link href="/" className="hover:text-ink">
              Projects
            </Link>
          }
          right={
            <div className="flex items-center gap-5">
              <div className="text-right">
                <p className="text-2xl font-semibold tracking-tight sm:text-3xl">{p.client ?? "No client"}</p>
                <p className="mt-1 text-muted">
                  {sheets.data?.length ?? 0} pages
                  {busy > 0 && <span className="text-warn"> · processing {busy}</span>}
                </p>
              </div>
              <Initials text={p.name} badge={stage.label} />
            </div>
          }
        />
        <section>
          <SectionTitle aside={<Upload projectId={id} />}>Run the pipeline</SectionTitle>
          {hasSheets ? (
            <PipelineCard p={p} />
          ) : (
            <p className="rounded-2xl border border-dashed border-line p-8 text-center text-muted">
              Upload the legend PDF first, then the drawing sets.
            </p>
          )}
        </section>
        {hasSheets && (
          <section>
            <SectionTitle>Explore your workspace</SectionTitle>
            <WorkspaceCards p={p} />
          </section>
        )}
        {p.text_status === "done" && <ProjectResults p={p} />}
      </div>
    );

  const meta = SECTIONS.find((s) => s.key === section)!;
  const I = Icon[meta.icon];
  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4 border-b border-line pb-5">
        <div className="min-w-0">
          <p className="text-sm text-muted">
            <Link href={`/projects/${id}`} className="hover:text-ink">
              {p.name}
            </Link>
          </p>
          <h1 className="mt-1 flex items-center gap-3 text-3xl font-semibold tracking-tight">
            <span className="grid h-10 w-10 place-items-center rounded-xl bg-brand-soft text-ok">
              <I className="h-5 w-5" />
            </span>
            {meta.label === "Outputs" ? "Document and registers" : meta.label}
          </h1>
          <p className="mt-2 max-w-2xl text-muted">{BLURB[section]}</p>
        </div>
        <div className="flex items-center gap-3">
          <Badge tone={stage.tone}>{stage.label}</Badge>
          {section === "sheets" && <Upload projectId={id} />}
        </div>
      </header>

      {section === "sheets" && <SheetsTable sheets={sheets.data ?? []} loading={sheets.isLoading} />}
      {section === "review" && <ReviewQueue projectId={id} sheets={sheets.data ?? []} />}
      {section === "coverage" && <CoveragePanel projectId={id} refreshKey={sheets.dataUpdatedAt} />}
      {section === "glyphs" && <GlyphsPanel project={p} />}
      {section === "rulebook" && <Rulebook project={p} />}
      {section === "network" && <NetworkPanel project={p} />}
      {section === "documents" && <Outputs p={p} />}
    </div>
  );
}

function ReviewQueue({ projectId, sheets }: { projectId: string; sheets: Sheet[] }) {
  const pending = useQuery({
    queryKey: ["pending", projectId],
    queryFn: () => api.nodes(projectId, undefined, "needs_review"),
  });
  const rows = useMemo(() => {
    const by = new Map<string, Record<string, number>>();
    for (const n of pending.data ?? []) {
      if (!n.sheet_id || n.type === "Connector") continue;   // connectors are checked under Network
      const r = by.get(n.sheet_id) ?? {};
      r[n.type] = (r[n.type] ?? 0) + 1;
      by.set(n.sheet_id, r);
    }
    return sheets
      .filter((s) => by.has(s.id))
      .map((s) => ({ s, kinds: by.get(s.id)!, total: Object.values(by.get(s.id)!).reduce((a, b) => a + b, 0) }))
      .sort((a, b) => b.total - a.total);
  }, [pending.data, sheets]);
  const total = rows.reduce((n, r) => n + r.total, 0);
  const max = rows[0]?.total ?? 1;

  if (pending.isLoading) return <p className="text-sm text-muted">Loading the queue…</p>;
  if (pending.error) return <p className="text-sm text-bad">{pending.error.message}</p>;
  if (!rows.length) return <p className="rounded-2xl bg-paper p-8 text-center text-muted">Nothing waits for review.</p>;
  return (
    <div className="space-y-3">
      <p className="text-muted">
        <span className="font-semibold text-ink">{total.toLocaleString()}</span> items on {rows.length} sheets. Off-sheet
        connectors are checked under Network.
      </p>
      <ul className="divide-y divide-line rounded-2xl border border-line">
        {rows.map(({ s, kinds, total: n }) => (
          <li key={s.id} className="flex flex-wrap items-center gap-x-5 gap-y-2 px-4 py-3 sm:px-5">
            <div className="min-w-[180px] flex-1">
              <p className="font-medium">{(s.drawing_no ?? `page ${s.page_index + 1}`).replace("KMS-PR-PID-", "")}</p>
              <p className="truncate text-sm text-muted">{s.title ?? ""}</p>
            </div>
            <div className="hidden w-48 md:block">
              <div className="h-2 overflow-hidden rounded-full bg-paper">
                <div className="h-full rounded-full bg-gradient-to-r from-brand to-lime" style={{ width: `${(100 * n) / max}%` }} />
              </div>
            </div>
            <p className="w-full text-sm text-muted sm:w-72">
              {Object.entries(kinds)
                .sort((a, b) => b[1] - a[1])
                .map(([k, v]) => `${v} ${k === "LineNumber" ? "line nos." : k === "Equipment" ? "equipment" : k.toLowerCase() + (v > 1 ? "s" : "")}`)
                .join(" · ")}
            </p>
            <span className="w-14 text-right text-lg font-semibold tabular-nums">{n}</span>
            <PillLink href={`/projects/${projectId}/sheets/${s.id}`} kind="solid">
              Review
            </PillLink>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Outputs({ p }: { p: ProjectSummary }) {
  const r = p.document_report;
  const rows = r?.registers?.rows ?? {};
  return (
    <div className="space-y-8">
      <div className="rounded-2xl bg-paper px-5 py-4 [&>div]:border-0 [&>div]:bg-transparent [&>div]:p-0">
        <DocumentBar project={p} />
      </div>
      {p.document_status === "done" && (
        <div className="grid gap-4 md:grid-cols-2">
          <div className="rounded-2xl border border-line p-6">
            <h3 className="text-lg font-semibold">Project document (.docx)</h3>
            <p className="mt-1 text-muted">
              {r?.sheets} drawings in {r?.chapters} chapters: overview and register coverage, legend conventions, one
              section per drawing, cross-sheet views and appendices.
            </p>
            <div className="mt-4">
              <PillLink href={api.projectDocument(p.id)} kind="solid" external>
                Download Word
              </PillLink>
            </div>
          </div>
          <div className="rounded-2xl border border-line p-6">
            <h3 className="text-lg font-semibold">Registers (.xlsx)</h3>
            <ul className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 text-sm text-muted">
              {Object.entries(rows).map(([k, v]) => (
                <li key={k} className="flex justify-between gap-2">
                  <span>{k}</span>
                  <span className="tabular-nums text-ink">{v.toLocaleString()}</span>
                </li>
              ))}
            </ul>
            <div className="mt-4">
              <PillLink href={api.projectRegisters(p.id)} kind="solid" external>
                Download Excel
              </PillLink>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function Upload({ projectId }: { projectId: string }) {
  const qc = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [role, setRole] = useState<FileRole>("drawings");
  const [progress, setProgress] = useState<string | null>(null);

  const upload = useMutation({
    mutationFn: async (files: File[]) => {
      for (const [i, f] of files.entries()) {
        setProgress(`Uploading ${i + 1}/${files.length}: ${f.name}`);
        await api.upload(projectId, f, role);
      }
    },
    onSettled: () => {
      setProgress(null);
      qc.invalidateQueries({ queryKey: ["sheets", projectId] });
      qc.invalidateQueries({ queryKey: ["project", projectId] });
    },
  });

  return (
    <div className="flex flex-col items-end gap-1">
      <div className="flex items-center gap-2">
        <select
          className="rounded-full border border-line bg-white px-3 py-2 text-sm"
          value={role}
          onChange={(e) => setRole(e.target.value as FileRole)}
        >
          <option value="legend">Legend / register PDF</option>
          <option value="drawings">Drawing set PDF</option>
        </select>
        <Pill kind="solid" onClick={() => input.current?.click()} disabled={upload.isPending}>
          <Icon.upload className="h-4 w-4" />
          Upload PDFs
        </Pill>
        <input
          ref={input}
          type="file"
          accept="application/pdf"
          multiple
          hidden
          onChange={(e) => {
            const files = Array.from(e.target.files ?? []);
            if (files.length) upload.mutate(files);
            e.target.value = "";
          }}
        />
      </div>
      {progress && <p className="text-xs text-muted">{progress}</p>}
      {upload.error && <p className="text-xs text-bad">{upload.error.message}</p>}
    </div>
  );
}

const STATUS_STYLE: Record<Sheet["status"], string> = {
  queued: "bg-line text-muted",
  processing: "bg-amber-100 text-warn",
  done: "bg-green-100 text-ok",
  failed: "bg-red-100 text-bad",
};

function SheetsTable({ sheets, loading }: { sheets: Sheet[]; loading: boolean }) {
  const [unit, setUnit] = useState("all");
  const [selected, setSelected] = useState<string | null>(null);
  const current = sheets.find((s) => s.id === selected);
  const units = useMemo(
    () => Array.from(new Set(sheets.map((s) => s.unit_series).filter(Boolean))).sort() as string[],
    [sheets],
  );
  const shown = unit === "all" ? sheets : sheets.filter((s) => s.unit_series === unit);

  if (loading) return <p className="text-sm text-muted">Loading…</p>;
  if (!sheets.length)
    return (
      <p className="rounded-lg border border-dashed border-line bg-white p-8 text-center text-sm text-muted">
        Upload the legend PDF first, then the drawing sets.
      </p>
    );

  return (
    <div className="space-y-3">
      {current && (
        <div className="overflow-hidden rounded-lg border border-line bg-white">
          <SheetTextPanel sheet={current} onClose={() => setSelected(null)} />
          <SheetItemsPanel sheet={current} />
        </div>
      )}
      <div className="flex items-center gap-2 text-sm">
        <span className="text-muted">Unit</span>
        {["all", ...units].map((u) => (
          <button
            key={u}
            onClick={() => setUnit(u)}
            className={`rounded-full px-3 py-1 ${unit === u ? "bg-ink text-white" : "bg-white text-muted"}`}
          >
            {u}
          </button>
        ))}
      </div>
      <div className="overflow-x-auto rounded-lg border border-line bg-white">
        <table className="w-full text-sm">
          <thead className="bg-paper text-left text-muted">
            <tr>
              <th className="p-3">Preview</th>
              <th className="p-3">Drawing no.</th>
              <th className="p-3">Title</th>
              <th className="p-3">Kind</th>
              <th className="p-3 text-right">Paths</th>
              <th className="p-3 text-right">Line nos.</th>
              <th className="p-3 text-right">Instr.</th>
              <th className="p-3 text-right">Valves</th>
              <th className="p-3">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {shown.map((s) => (
              <tr
                key={s.id}
                onClick={() => s.text_stats && setSelected(s.id === selected ? null : s.id)}
                className={`${s.text_stats ? "cursor-pointer hover:bg-paper" : ""} ${s.id === selected ? "bg-paper" : ""}`}
              >
                <td className="p-2">
                  {s.status === "done" ? (
                    <a href={api.sheetImage(s.id, 150)} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={api.sheetImage(s.id)}
                        alt={s.drawing_no ?? `page ${s.page_index + 1}`}
                        className="h-14 w-20 rounded border border-line bg-white object-contain"
                        loading="lazy"
                      />
                    </a>
                  ) : (
                    <div className="h-14 w-20 rounded bg-paper" />
                  )}
                </td>
                <td className="p-3 font-mono text-xs">{s.drawing_no ?? `page ${s.page_index + 1}`}</td>
                <td className="p-3">{s.title ?? <span className="text-muted">—</span>}</td>
                <td className="p-3 text-muted">{s.kind?.replace("_", " ") ?? "—"}</td>
                <td className="p-3 text-right tabular-nums text-muted">
                  {s.probe?.path_count?.toLocaleString() ?? "—"}
                </td>
                <td className="p-3 text-right tabular-nums">
                  {s.text_stats?.line_numbers ?? <span className="text-muted">—</span>}
                </td>
                <td className="p-3 text-right tabular-nums">
                  {s.extract_stats?.instruments ?? <span className="text-muted">—</span>}
                </td>
                <td className="p-3 text-right tabular-nums">
                  {s.extract_stats?.valves ?? <span className="text-muted">—</span>}
                </td>
                <td className="p-3">
                  <span className={`rounded px-2 py-0.5 text-xs ${STATUS_STYLE[s.status]}`}>{s.status}</span>
                  {s.error && <p className="mt-1 text-xs text-bad">{s.error}</p>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function CoveragePanel({ projectId, refreshKey }: { projectId: string; refreshKey: number }) {
  const cov = useQuery({
    queryKey: ["coverage", projectId, refreshKey],
    queryFn: () => api.coverage(projectId),
  });
  if (cov.isLoading) return <p className="text-sm text-muted">Loading…</p>;
  if (cov.error) return <p className="text-sm text-bad">{cov.error.message}</p>;
  const c = cov.data!;
  if (!c.register_count)
    return <p className="text-sm text-muted">No register found yet. Upload the legend / register PDF.</p>;

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Stat label="In register" value={c.register_count} />
        <Stat label="Uploaded" value={c.present} tone="ok" />
        <Stat label="Missing" value={c.missing.length} tone={c.missing.length ? "warn" : "ok"} />
        <Stat label="Not in register" value={c.unregistered.length} tone={c.unregistered.length ? "warn" : "ok"} />
      </div>

      {c.unregistered.length > 0 && (
        <p className="rounded border border-amber-200 bg-amber-50 p-3 text-sm">
          Uploaded but not in the register:{" "}
          <span className="font-mono text-xs">{c.unregistered.map((s) => s.drawing_no).join(", ")}</span>
        </p>
      )}

      <div className="overflow-x-auto rounded-lg border border-line bg-white">
        <table className="w-full text-sm">
          <thead className="bg-paper text-left text-muted">
            <tr>
              <th className="p-3">Drawing no.</th>
              <th className="p-3">Description</th>
              <th className="p-3">Variant</th>
              <th className="p-3">Remarks</th>
              <th className="p-3">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {c.rows.map((r) => (
              <tr key={r.drawing_no} className={r.present ? "" : "bg-amber-50/50"}>
                <td className="p-3 font-mono text-xs">{r.drawing_no}</td>
                <td className="p-3">{r.description ?? "—"}</td>
                <td className="p-3 text-muted">{r.variant === "alternate" ? "MSM2" : "KMS"}</td>
                <td className="p-3 text-muted">{r.remarks ?? ""}</td>
                <td className="p-3">
                  {r.present ? <span className="text-ok">uploaded</span> : <span className="text-warn">missing</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function Stat({ label, value, tone }: { label: string; value: number; tone?: "ok" | "warn" }) {
  const color = tone === "ok" ? "text-ok" : tone === "warn" ? "text-warn" : "text-ink";
  return (
    <div className="rounded-lg border border-line bg-white p-4">
      <p className="text-xs uppercase tracking-wide text-muted">{label}</p>
      <p className={`mt-1 text-2xl font-semibold tabular-nums ${color}`}>{value}</p>
    </div>
  );
}
