"use client";

// Step 3 UI: run the text layer, name unlabelled glyph shapes, see a sheet's line numbers.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, type Glyph, type ProjectSummary, type Sheet } from "@/lib/api";

const pct = (v?: number) => (v === undefined ? "—" : `${(v * 100).toFixed(1)}%`);

export function TextLayerBar({ project }: { project: ProjectSummary }) {
  const qc = useQueryClient();
  const run = useMutation({
    mutationFn: (rebuild: boolean) => api.runTextLayer(project.id, rebuild),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["project", project.id] }),
  });
  const busy = project.text_status === "building" || project.text_status === "decoding";
  const r = project.text_report;

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line bg-white px-4 py-3 text-sm">
      <div>
        <p className="font-medium">Drawing text</p>
        <p className="text-muted">
          {project.text_status === "idle" && "Not read yet. Reads every sheet's stroke text and geometry."}
          {project.text_status === "building" && "Building the glyph dictionary and reading every sheet… (a few minutes)"}
          {project.text_status === "decoding" && "Re-reading every sheet with the current glyph labels…"}
          {project.text_status === "failed" && <span className="text-bad">Failed: {r?.error}</span>}
          {project.text_status === "done" && r?.dictionary && (
            <>
              {r.sheets} sheets · {r.totals?.line_numbers ?? 0} line-number labels ·{" "}
              {pct(r.dictionary.text_glyph_coverage)} of text glyphs named · {r.dictionary.human_labels} by engineer
            </>
          )}
        </p>
      </div>
      <div className="flex gap-2">
        {project.text_status === "done" && (
          <button
            className="rounded-full border border-line bg-white px-4 py-2 disabled:opacity-50"
            disabled={busy || run.isPending}
            onClick={() => run.mutate(false)}
            title="Apply glyph labels: re-read all sheets without re-running OCR"
          >
            Re-read sheets
          </button>
        )}
        <button
          className="rounded-full bg-ink px-4 py-2 font-medium text-white disabled:opacity-50"
          disabled={busy || run.isPending}
          onClick={() => run.mutate(true)}
        >
          {busy ? "Working…" : project.text_status === "idle" ? "Read drawing text" : "Rebuild dictionary"}
        </button>
      </div>
      {run.error && <p className="w-full text-bad">{run.error.message}</p>}
    </div>
  );
}

export function SheetTextPanel({ sheet, onClose }: { sheet: Sheet; onClose: () => void }) {
  const text = useQuery({ queryKey: ["sheet-text", sheet.id], queryFn: () => api.sheetText(sheet.id) });
  const lines = text.data?.line_numbers ?? [];
  const unique = Array.from(new Map(lines.map((l) => [l.canonical, l])).values()).sort((a, b) =>
    a.line_no.localeCompare(b.line_no),
  );
  const geo = sheet.text_stats?.geometry;

  return (
    <div className="rounded-lg border border-line bg-white">
      <div className="flex items-center justify-between border-b border-line px-4 py-3">
        <div>
          <p className="font-mono text-sm">{sheet.drawing_no}</p>
          <p className="text-sm text-muted">{sheet.title}</p>
        </div>
        <button className="text-sm text-muted hover:text-ink" onClick={onClose}>
          Close
        </button>
      </div>
      {text.isLoading && <p className="p-4 text-sm text-muted">Loading…</p>}
      {text.error && <p className="p-4 text-sm text-muted">{text.error.message}</p>}
      {text.data && (
        <div className="grid gap-4 p-4 md:grid-cols-[2fr_1fr]">
          <div>
            <p className="mb-2 text-xs uppercase tracking-wide text-muted">
              Line numbers ({unique.length} distinct, {lines.length} labels)
            </p>
            <div className="max-h-96 overflow-auto rounded border border-line">
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-paper text-left text-muted">
                  <tr>
                    <th className="p-2">Line no.</th>
                    <th className="p-2">Fluid</th>
                    <th className="p-2">Size</th>
                    <th className="p-2">Material</th>
                    <th className="p-2">Temp</th>
                    <th className="p-2">Insulation</th>
                    <th className="p-2">Check</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {unique.map((l) => (
                    <tr key={l.canonical} title={l.canonical}>
                      <td className="p-2 font-mono text-xs">{l.line_no}</td>
                      <td className="p-2">{l.fluid}</td>
                      <td className="p-2">{l.size}</td>
                      <td className="p-2">{l.material}</td>
                      <td className="p-2">{l.temp_class}</td>
                      <td className="p-2">{l.insulation ? `${l.insulation}${l.insulation_mm ?? ""}` : "—"}</td>
                      <td className="p-2">
                        {l.issues.length ? (
                          <span className="text-warn">{l.issues.join("; ")}</span>
                        ) : l.corrections.length ? (
                          <span className="text-warn" title={l.corrections.join("; ")}>
                            repaired: {l.corrections.map((c) => c.split(" (")[0]).join("; ")}
                          </span>
                        ) : l.confidence < 0.5 ? (
                          <span className="text-warn">low confidence</span>
                        ) : (
                          <span className="text-ok">ok</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
          <div className="space-y-3 text-sm">
            <p className="text-xs uppercase tracking-wide text-muted">Read from vectors</p>
            <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1">
              <dt className="text-muted">Text labels</dt>
              <dd className="tabular-nums">{text.data.stats.text_runs}</dd>
              <dt className="text-muted">…fully read</dt>
              <dd className="tabular-nums">{text.data.stats.text_runs_fully_read}</dd>
              {geo &&
                Object.entries(geo).map(([k, v]) => (
                  <FragmentRow key={k} label={k.replace("_", " ")} value={v} />
                ))}
            </dl>
          </div>
        </div>
      )}
    </div>
  );
}

function FragmentRow({ label, value }: { label: string; value: number }) {
  return (
    <>
      <dt className="text-muted">{label}</dt>
      <dd className="tabular-nums">{value.toLocaleString()}</dd>
    </>
  );
}

export function GlyphsPanel({ project }: { project: ProjectSummary }) {
  const [status, setStatus] = useState("unlabelled");
  const glyphs = useQuery({
    queryKey: ["glyphs", project.id, status, project.text_status],
    queryFn: () => api.glyphs(project.id, status),
    enabled: project.text_status === "done",
  });

  if (project.text_status !== "done")
    return <p className="text-sm text-muted">Read the drawing text first (button above).</p>;
  if (glyphs.isLoading) return <p className="text-sm text-muted">Loading…</p>;
  if (glyphs.error) return <p className="text-sm text-bad">{glyphs.error.message}</p>;
  const g = glyphs.data!;

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted">
        Every distinct character shape found on the drawings. Most were named automatically; the ones below
        appear in text but could not be named with confidence. Type the character (or mark it as not text),
        then <b>Re-read sheets</b>. Each name applies to every sheet in the project.
      </p>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        {[
          ["unlabelled", "To name"],
          ["human", "Named by engineer"],
          ["labelled", "All named"],
          ["ignored", "Not text"],
        ].map(([k, label]) => (
          <button
            key={k}
            onClick={() => setStatus(k)}
            className={`rounded-full px-3 py-1 ${status === k ? "bg-ink text-white" : "bg-white text-muted"}`}
          >
            {label}
          </button>
        ))}
        <span className="ml-auto text-muted">
          {g.total} shapes · {g.stats.labelled_clusters} named · text coverage {pct(g.stats.text_glyph_coverage)}
        </span>
      </div>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {g.items.map((item) => (
          <GlyphCard key={item.id} projectId={project.id} glyph={item} />
        ))}
      </div>
      {g.items.length === 0 && <p className="text-sm text-muted">Nothing here.</p>}
    </div>
  );
}

function GlyphCard({ projectId, glyph }: { projectId: string; glyph: Glyph }) {
  const qc = useQueryClient();
  // Sort explicitly: JS lists number-like keys ("0") before others, whatever the counts.
  const votes = Object.entries(glyph.votes).sort((a, b) => b[1] - a[1]);
  const [value, setValue] = useState(glyph.label ?? votes[0]?.[0] ?? "");
  const save = useMutation({
    mutationFn: (body: { label?: string | null; ignore?: boolean }) => api.labelGlyph(projectId, glyph.id, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["glyphs", projectId] }),
  });

  return (
    <div className="rounded-lg border border-line bg-white p-3">
      <div className="flex h-20 items-center justify-center overflow-hidden rounded bg-paper">
        {glyph.has_image ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={api.glyphImage(projectId, glyph.id)} alt={`glyph ${glyph.id}`} className="max-h-20 max-w-full" />
        ) : (
          <span className="text-xs text-muted">no example</span>
        )}
      </div>
      <p className="mt-2 text-xs text-muted">
        #{glyph.id} · seen {glyph.in_text}× in text
        {votes.length > 0 && ` · OCR said ${votes.map(([k, v]) => `“${k}”×${v}`).join(", ")}`}
        {glyph.label_source && ` · ${glyph.label_source}`}
      </p>
      <form
        className="mt-2 flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate({ label: value });
        }}
      >
        <input
          className="w-16 rounded border border-line px-2 py-1 text-center font-mono"
          value={value}
          maxLength={2}
          onChange={(e) => setValue(e.target.value)}
          aria-label="Character"
        />
        <button className="rounded-full bg-accent px-4 py-1 text-sm text-white disabled:opacity-50" disabled={save.isPending}>
          Save
        </button>
        <button
          type="button"
          className="rounded border border-line px-3 py-1 text-sm text-muted disabled:opacity-50"
          disabled={save.isPending}
          onClick={() => save.mutate({ ignore: true })}
        >
          Not text
        </button>
      </form>
      {save.error && <p className="mt-1 text-xs text-bad">{save.error.message}</p>}
    </div>
  );
}
