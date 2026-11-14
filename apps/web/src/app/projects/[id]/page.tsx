"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { use, useMemo, useRef, useState } from "react";
import { ExtractBar, SheetItemsPanel } from "@/components/extraction";
import { DocumentBar } from "@/components/document";
import { GraphBar, NetworkPanel } from "@/components/graph";
import { Rulebook } from "@/components/rulebook";
import { GlyphsPanel, SheetTextPanel, TextLayerBar } from "@/components/text-layer";
import { api, type FileRole, type Sheet } from "@/lib/api";

type Tab = "sheets" | "coverage" | "glyphs" | "rulebook" | "network";
const TAB_LABEL: Record<Tab, string> = {
  sheets: "Sheets",
  coverage: "Register coverage",
  glyphs: "Glyphs",
  rulebook: "Rulebook",
  network: "Network",
};

export default function ProjectPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [tab, setTab] = useState<Tab>("sheets");
  const qc = useQueryClient();
  const project = useQuery({
    queryKey: ["project", id],
    queryFn: async () => {
      const p = await api.project(id);
      if (p.text_status === "done") qc.invalidateQueries({ queryKey: ["sheets", id] });
      if (p.legend_status !== "running") qc.invalidateQueries({ queryKey: ["rulebook", id] });
      if (p.extract_status === "done") qc.invalidateQueries({ queryKey: ["sheets", id] });
      if (p.graph_status === "done") qc.invalidateQueries({ queryKey: ["graph", id] });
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

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold">{project.data?.name ?? "…"}</h1>
          <p className="text-sm text-muted">
            {project.data?.client ?? ""} · {sheets.data?.length ?? 0} pages
            {busy > 0 && <span className="text-warn"> · processing {busy}</span>}
          </p>
        </div>
        <Upload projectId={id} />
      </section>

      {project.data && (sheets.data?.length ?? 0) > 0 && <TextLayerBar project={project.data} />}
      {project.data && (sheets.data?.length ?? 0) > 0 && <ExtractBar project={project.data} />}
      {project.data && (sheets.data?.length ?? 0) > 0 && <GraphBar project={project.data} />}
      {project.data && (sheets.data?.length ?? 0) > 0 && <DocumentBar project={project.data} />}

      <nav className="flex gap-1 overflow-x-auto border-b border-line text-sm">
        {(Object.keys(TAB_LABEL) as Tab[]).map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={`-mb-px shrink-0 whitespace-nowrap border-b-2 px-4 py-2 ${
              tab === t ? "border-accent font-medium text-ink" : "border-transparent text-muted hover:text-ink"
            }`}
          >
            {TAB_LABEL[t]}
          </button>
        ))}
      </nav>

      {tab === "sheets" && <SheetsTable sheets={sheets.data ?? []} loading={sheets.isLoading} />}
      {tab === "coverage" && <CoveragePanel projectId={id} refreshKey={sheets.dataUpdatedAt} />}
      {tab === "glyphs" && project.data && <GlyphsPanel project={project.data} />}
      {tab === "rulebook" && project.data && <Rulebook project={project.data} />}
      {tab === "network" && project.data && <NetworkPanel project={project.data} />}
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
          className="rounded border border-line bg-white px-2 py-2 text-sm"
          value={role}
          onChange={(e) => setRole(e.target.value as FileRole)}
        >
          <option value="legend">Legend / register PDF</option>
          <option value="drawings">Drawing set PDF</option>
        </select>
        <button
          className="rounded bg-accent px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
          onClick={() => input.current?.click()}
          disabled={upload.isPending}
        >
          Upload PDFs
        </button>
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
