"use client";

// Step 5 UI: run sheet extraction; per sheet, the overlay and the instruments, valves and equipment found.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { api, type ProjectSummary, type Sheet } from "@/lib/api";

export function ExtractBar({ project }: { project: ProjectSummary }) {
  const qc = useQueryClient();
  const run = useMutation({
    mutationFn: () => api.runExtract(project.id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["project", project.id] }),
  });
  const running = project.extract_status === "running";
  const r = project.extract_report;
  const t = r?.totals ?? {};
  const ready = project.text_status === "done" && project.legend_status === "done";

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line bg-white px-4 py-3 text-sm">
      <div>
        <p className="font-medium">Symbols and tags</p>
        <p className="text-muted">
          {!ready && project.extract_status === "idle" && "Needs the drawing text and the legend to be read first."}
          {ready && project.extract_status === "idle" && "Not run yet. Finds instruments, valves and fittings, and links their tags."}
          {running && "Reading every sheet for symbols and tags… (about 10 s per sheet)"}
          {project.extract_status === "failed" && <span className="text-bad">Failed: {r?.error}</span>}
          {project.extract_status === "done" && (
            <>
              {r?.sheets} sheets · {t.instruments ?? 0} instruments · {t.valves ?? 0} valves ({t.valves_tagged ?? 0}{" "}
              with their tag) · {t.fittings ?? 0} fittings · {t.equipment ?? 0} equipment tags
            </>
          )}
        </p>
      </div>
      <button
        className="rounded-full bg-ink px-4 py-2 font-medium text-white disabled:opacity-50"
        disabled={!ready || running || run.isPending}
        onClick={() => run.mutate()}
      >
        {running ? "Working…" : project.extract_status === "idle" ? "Find symbols and tags" : "Run again"}
      </button>
      {run.error && <p className="w-full text-bad">{run.error.message}</p>}
    </div>
  );
}

type ItemTab = "instruments" | "valves" | "equipment";

export function SheetItemsPanel({ sheet }: { sheet: Sheet }) {
  const items = useQuery({ queryKey: ["sheet-items", sheet.id], queryFn: () => api.sheetItems(sheet.id) });
  const [tab, setTab] = useState<ItemTab>("instruments");
  const { id: projectId } = useParams<{ id: string }>();
  if (!sheet.extract_stats) return null;
  if (items.isLoading) return <p className="p-4 text-sm text-muted">Loading symbols…</p>;
  if (items.error) return <p className="p-4 text-sm text-bad">{items.error.message}</p>;
  const d = items.data!;
  const s = d.stats;

  return (
    <div className="space-y-3 border-t border-line p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm">
          <span className="font-medium">{s.instruments}</span> instruments ·{" "}
          <span className="font-medium">{s.valves}</span> valves ({s.valves_tagged} with tag
          {s.valves_on_line_number ? `, ${s.valves_on_line_number} on a known line number` : ""}) ·{" "}
          <span className="font-medium">{s.fittings}</span> fittings · <span className="font-medium">{s.equipment}</span>{" "}
          equipment tags · {s.references} off-sheet references
        </p>
        <div className="flex items-center gap-3 text-sm">
          <a className="text-accent hover:underline" href={api.sheetOverlay(sheet.id, 160)} target="_blank" rel="noreferrer">
            Overlay image
          </a>
          <Link
            href={`/projects/${projectId}/sheets/${sheet.id}`}
            className="rounded-full bg-ink px-4 py-1.5 font-medium text-white"
          >
            Open viewer and review
          </Link>
        </div>
      </div>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <div className="space-y-1">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={api.sheetOverlay(sheet.id)} alt="Extracted items" className="w-full rounded border border-line" />
          <p className="flex flex-wrap gap-3 text-xs text-muted">
            <Key colour="#1f5fbf" label="instrument" />
            <Key colour="#be1e1e" label="valve with tag" />
            <Key colour="#e67800" label="valve, no tag" />
            <Key colour="#1d7a46" label="fitting" />
            <Key colour="#783caa" label="equipment tag" />
          </p>
        </div>
        <div className="min-w-0">
          <div className="mb-2 flex gap-1 text-sm">
            {(["instruments", "valves", "equipment"] as ItemTab[]).map((t) => (
              <button
                key={t}
                onClick={() => setTab(t)}
                className={`rounded-full px-3 py-1 capitalize ${tab === t ? "bg-ink text-white" : "bg-paper text-muted"}`}
              >
                {t}
              </button>
            ))}
          </div>
          <div className="max-h-[28rem] overflow-auto rounded border border-line">
            {tab === "instruments" && (
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-paper text-left text-xs text-muted">
                  <tr>
                    <th className="p-2">Tag</th>
                    <th className="p-2">Location</th>
                    <th className="p-2">Read by</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {[...d.instruments].sort((a, b) => a.tag.localeCompare(b.tag)).map((i, k) => (
                    <tr key={k}>
                      <td className="p-2 font-mono text-xs">{i.tag}</td>
                      <td className="p-2">{i.location}</td>
                      <td className="p-2 text-xs text-muted">
                        {i.source === "ocr" ? <span className="text-warn">OCR (check)</span> : "strokes"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {tab === "valves" && (
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-paper text-left text-xs text-muted">
                  <tr>
                    <th className="p-2">Tag</th>
                    <th className="p-2">Symbol</th>
                    <th className="p-2">Line</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {d.valves.map((v, k) => (
                    <tr key={k}>
                      <td className="p-2 font-mono text-xs">
                        {v.tag?.text ?? <span className="text-muted">no tag</span>}
                      </td>
                      <td className="p-2 text-xs">
                        {v.name.split(" / ")[0]}
                        {v.review && <span className="ml-1 text-warn">({v.review})</span>}
                      </td>
                      <td className="p-2 font-mono text-xs text-muted">{v.line_number?.slice(-6) ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {tab === "equipment" && (
              <table className="w-full text-sm">
                <tbody className="divide-y divide-line">
                  {d.equipment.map((e, k) => (
                    <tr key={k}>
                      <td className="p-2 font-mono text-xs">{e.tag}</td>
                      <td className="p-2 text-muted">{e.prefix}</td>
                    </tr>
                  ))}
                  {d.references.map((r, k) => (
                    <tr key={`r${k}`}>
                      <td className="p-2 font-mono text-xs">{r.drawing_no}</td>
                      <td className="p-2 text-muted">off-sheet reference</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
          {d.valve_tags_unlinked.length > 0 && (
            <p className="mt-2 text-xs text-warn">
              Valve tags with no valve found beside them: {d.valve_tags_unlinked.map((t) => t.text).join(", ")}
            </p>
          )}
        </div>
      </div>
    </div>
  );
}

function Key({ colour, label }: { colour: string; label: string }) {
  return (
    <span className="flex items-center gap-1">
      <span className="inline-block h-3 w-3 rounded-sm border-2" style={{ borderColor: colour }} />
      {label}
    </span>
  );
}
