"use client";

// Step 7 UI: build the cross-sheet graph; QA findings, a line traced across sheets, control loops.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useMemo, useState } from "react";
import { api, type Finding, type Graph, type ProjectSummary } from "@/lib/api";

const PLANT: Record<string, string> = { primary: "KMS", alternate: "MSM2" };

const RULES: Record<string, string> = {
  connector_label_mismatch: "Connector names the wrong drawing",
  line_fluid_conflict: "Fluid differs on one line",
  loop_incomplete: "Incomplete control loop",
  unmatched_connector: "Connector without a partner",
  unknown_code: "Code not in the legend",
  line_varies: "Size or material changes along a line",
  broken_link: "Continues on a drawing not uploaded",
};

export function GraphBar({ project }: { project: ProjectSummary }) {
  const qc = useQueryClient();
  const run = useMutation({
    mutationFn: () => api.runGraph(project.id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["project", project.id] }),
  });
  const running = project.graph_status === "running";
  const r = project.graph_report;
  const ready = project.extract_status === "done";

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line bg-white px-4 py-3 text-sm">
      <div>
        <p className="font-medium">Cross-sheet graph</p>
        <p className="text-muted">
          {!ready && project.graph_status === "idle" && "Needs symbols and tags to be found first."}
          {ready && project.graph_status === "idle" &&
            "Not run yet. Pairs off-sheet connectors, follows lines across sheets and checks control loops."}
          {running && "Pairing connectors across every sheet… (about 15 s)"}
          {project.graph_status === "failed" && <span className="text-bad">Failed: {r?.error}</span>}
          {project.graph_status === "done" && r && (
            <>
              {r.connectors} connectors ·{" "}
              {r.matching?.rate != null
                ? `${Math.round(r.matching.rate * 1000) / 10}% matched`
                : `${r.pairs} paired`}{" "}
              · {r.unmatched} without a partner · {r.broken} to drawings not uploaded ·{" "}
              {r.lines_on_several_sheets} lines on several sheets
            </>
          )}
        </p>
      </div>
      <button
        className="rounded-full bg-ink px-4 py-2 font-medium text-white disabled:opacity-50"
        disabled={!ready || running || run.isPending}
        onClick={() => run.mutate()}
      >
        {running ? "Working…" : project.graph_status === "idle" ? "Build the graph" : "Run again"}
      </button>
      {run.error && <p className="w-full text-bad">{run.error.message}</p>}
    </div>
  );
}

type Section = "findings" | "trace" | "loops";

export function NetworkPanel({ project }: { project: ProjectSummary }) {
  const graph = useQuery({
    queryKey: ["graph", project.id, project.graph_report?.pairs],
    queryFn: () => api.graph(project.id),
    enabled: project.graph_status === "done",
  });
  const [section, setSection] = useState<Section>("findings");

  if (project.graph_status !== "done")
    return <p className="text-sm text-muted">Build the graph above to see connections between sheets.</p>;
  if (graph.isLoading) return <p className="text-sm text-muted">Loading…</p>;
  if (graph.error) return <p className="text-sm text-bad">{graph.error.message}</p>;
  const g = graph.data!;
  const r = g.report ?? {};

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <Tile label="Connectors" value={r.connectors ?? 0} note={`${r.directions?.unknown ?? 0} direction unread`} />
        <Tile
          label="Connectors matched"
          value={r.matching?.matched ?? r.pairs ?? 0}
          tone={(r.matching?.rate ?? 0) >= 0.95 ? "ok" : "warn"}
          note={
            r.matching?.rate != null
              ? `${Math.round(r.matching.rate * 1000) / 10}% of ${r.matching.pairable} · target 95%`
              : undefined
          }
        />
        <Tile label="No partner" value={r.unmatched ?? 0} tone={r.unmatched ? "warn" : "ok"} />
        <Tile
          label="To missing drawings"
          value={r.broken ?? 0}
          note={`${r.broken_with_counterpart ?? 0} MSM2 sheets with a KMS twin`}
        />
        <Tile label="Lines on several sheets" value={r.lines_on_several_sheets ?? 0} note={`of ${r.lines ?? 0}`} />
        <Tile
          label="Loops to check"
          value={(r.loop_status?.["final element without controller"] ?? 0) + (r.loop_status?.["controller without final element"] ?? 0)}
          tone="warn"
          note={`${r.loop_status?.complete ?? 0} complete`}
        />
      </div>

      <nav className="flex gap-1 text-sm">
        {(
          [
            ["findings", `Findings (${g.findings.length})`],
            ["trace", "Trace a line"],
            ["loops", `Control loops (${g.loops.length})`],
          ] as [Section, string][]
        ).map(([k, label]) => (
          <button
            key={k}
            onClick={() => setSection(k)}
            className={`rounded px-3 py-1.5 ${section === k ? "bg-ink text-white" : "text-muted hover:bg-paper hover:text-ink"}`}
          >
            {label}
          </button>
        ))}
      </nav>

      {section === "findings" && <Findings projectId={project.id} findings={g.findings} />}
      {section === "trace" && <Trace projectId={project.id} graph={g} />}
      {section === "loops" && <Loops graph={g} />}
    </div>
  );
}

function Tile({ label, value, tone, note }: { label: string; value: number; tone?: "ok" | "warn"; note?: string }) {
  const color = tone === "ok" ? "text-ok" : tone === "warn" ? "text-warn" : "text-ink";
  return (
    <div className="rounded-lg border border-line bg-white p-4">
      <p className="text-xs uppercase tracking-wide text-muted">{label}</p>
      <p className={`mt-1 text-2xl font-semibold tabular-nums ${color}`}>{value}</p>
      {note && <p className="mt-0.5 text-xs text-muted">{note}</p>}
    </div>
  );
}

function SheetLink({ projectId, dno, sheetId }: { projectId: string; dno: string; sheetId?: string | null }) {
  const short = dno.replace("KMS-PR-PID-", "");
  if (!sheetId) return <span className="font-mono text-xs">{short}</span>;
  return (
    <Link href={`/projects/${projectId}/sheets/${sheetId}`} className="font-mono text-xs text-accent hover:underline">
      {short}
    </Link>
  );
}

function Findings({ projectId, findings }: { projectId: string; findings: Finding[] }) {
  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const f of findings) c[f.rule] = (c[f.rule] ?? 0) + 1;
    return c;
  }, [findings]);
  const rules = Object.keys(RULES).filter((k) => counts[k]);
  const [rule, setRule] = useState<string>(rules[0] ?? "");
  const [q, setQ] = useState("");
  const shown = findings.filter((f) => f.rule === rule && (!q || f.text.toLowerCase().includes(q.toLowerCase())));

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        {rules.map((k) => (
          <button
            key={k}
            onClick={() => setRule(k)}
            className={`rounded-full border px-3 py-1 text-xs ${
              rule === k ? "border-ink bg-ink text-white" : "border-line bg-white text-ink hover:border-ink"
            }`}
          >
            {RULES[k]} <span className="tabular-nums opacity-70">{counts[k]}</span>
          </button>
        ))}
      </div>
      <input
        value={q}
        onChange={(e) => setQ(e.target.value)}
        placeholder="Filter by drawing, line or tag"
        className="w-full max-w-sm rounded border border-line px-3 py-1.5 text-sm"
      />
      <div className="overflow-x-auto rounded-lg border border-line bg-white">
        <table className="w-full text-sm">
          <tbody className="divide-y divide-line">
            {shown.slice(0, 300).map((f, i) => (
              <tr key={i}>
                <td className="w-20 p-3 align-top">
                  <span className={f.severity === "warning" ? "text-warn" : "text-muted"}>{f.severity}</span>
                </td>
                <td className="p-3">{f.text.replaceAll("KMS-PR-PID-", "")}</td>
                <td className="p-3 align-top">
                  <div className="flex flex-wrap gap-2">
                    {f.where.slice(0, 6).map((w, j) => (
                      <SheetLink key={j} projectId={projectId} dno={w.drawing_no} sheetId={w.sheet_id} />
                    ))}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {shown.length > 300 && <p className="p-3 text-xs text-muted">Showing 300 of {shown.length}; filter to narrow.</p>}
        {shown.length === 0 && <p className="p-3 text-sm text-muted">Nothing here.</p>}
      </div>
    </div>
  );
}

function Trace({ projectId, graph }: { projectId: string; graph: Graph }) {
  const [input, setInput] = useState("");
  const [lineNo, setLineNo] = useState<string | null>(null);
  const [plant, setPlant] = useState<string | undefined>(undefined);
  const sheetIds = useMemo(() => {
    const m: Record<string, string> = {};
    for (const ln of graph.lines) ln.sheets.forEach((d, i) => (m[d] = ln.sheet_ids[i]));
    return m;
  }, [graph.lines]);
  const plants = graph.lines.filter((l) => l.line_no === lineNo).map((l) => l.plant);
  const trace = useQuery({
    queryKey: ["trace", projectId, lineNo, plant],
    queryFn: () => api.traceLine(projectId, lineNo!, plant),
    enabled: !!lineNo,
  });
  const examples = [...new Set(graph.lines.filter((l) => l.sheets.length >= 3).map((l) => l.line_no))].slice(0, 5);

  return (
    <div className="space-y-4">
      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          const m = input.match(/(\d{6})\s*$/);
          setPlant(undefined);
          setLineNo(m ? m[1] : input.trim());
        }}
      >
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder='Line number, e.g. 702032 or RW-2"-A1-IV-C30-702032'
          className="w-96 max-w-full rounded border border-line px-3 py-1.5 text-sm"
        />
        <button className="rounded-full bg-ink px-4 py-1.5 text-sm font-medium text-white">Trace</button>
        {examples.length > 0 && (
          <span className="text-xs text-muted">
            Try{" "}
            {examples.map((no) => (
              <button
                key={no}
                type="button"
                className="mr-2 font-mono text-accent hover:underline"
                onClick={() => {
                  setInput(no);
                  setLineNo(no);
                  setPlant(undefined);
                }}
              >
                {no}
              </button>
            ))}
          </span>
        )}
      </form>

      {plants.length > 1 && (
        <div className="flex items-center gap-2 text-sm">
          <span className="text-muted">This number is used in both plants:</span>
          {plants.map((p) => (
            <button
              key={p}
              onClick={() => setPlant(p ?? undefined)}
              className={`rounded border px-2 py-0.5 text-xs ${
                (plant ?? trace.data?.plant) === p ? "border-ink bg-ink text-white" : "border-line"
              }`}
            >
              {PLANT[p ?? "primary"]}
            </button>
          ))}
        </div>
      )}

      {trace.isLoading && <p className="text-sm text-muted">Tracing…</p>}
      {trace.data && !trace.data.found && <p className="text-sm text-muted">Line {lineNo} is not on any sheet.</p>}
      {trace.data?.found && trace.data.record && (
        <div className="space-y-4 rounded-lg border border-line bg-white p-4 text-sm">
          <p>
            <span className="font-mono">{trace.data.record.line_no}</span> ·{" "}
            {[trace.data.record.fluid, trace.data.record.size, trace.data.record.material, trace.data.record.temp_class]
              .filter(Boolean)
              .join(" · ")}{" "}
            · {PLANT[trace.data.record.plant ?? "primary"] ?? trace.data.record.plant} · {trace.data.record.labels} labels
            {trace.data.record.origin && (
              <span className="text-muted">
                {" "}
                · numbered on {trace.data.record.origin}
                {trace.data.record.origin_present === false && " (that sheet does not show it)"}
              </span>
            )}
          </p>
          {trace.data.record.conflicts.length > 0 && (
            <p className="text-warn">Labels differ in: {trace.data.record.conflicts.join(", ")}</p>
          )}
          <div>
            <p className="mb-2 text-xs uppercase tracking-wide text-muted">Sheets, in flow order where known</p>
            <ol className="flex flex-wrap items-center gap-2">
              {(trace.data.sheets_in_flow_order ?? []).map((d, i) => (
                <li key={d} className="flex items-center gap-2">
                  {i > 0 && <span className="text-muted">→</span>}
                  <span className="rounded border border-line px-2 py-1">
                    <SheetLink projectId={projectId} dno={d} sheetId={sheetIds[d]} />
                  </span>
                </li>
              ))}
            </ol>
          </div>
          {(trace.data.hops ?? []).length > 0 ? (
            <ul className="space-y-1 text-xs text-muted">
              {trace.data.hops!.map((h, i) => (
                <li key={i}>
                  {h.from.replace("KMS-PR-PID-", "")} → {h.to.replace("KMS-PR-PID-", "")} through{" "}
                  {h.connectors} connector pair{h.connectors > 1 ? "s" : ""}
                  {!h.known_direction && " (direction not read)"}
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-xs text-muted">No connector pair carries this line number; sheets are listed by name.</p>
          )}
        </div>
      )}
    </div>
  );
}

const LOOP_FILTERS: [string, string][] = [
  ["check", "To check"],
  ["complete", "Complete"],
  ["all", "All"],
];

function Loops({ graph }: { graph: Graph }) {
  const [f, setF] = useState("check");
  const shown = graph.loops.filter((l) =>
    f === "all"
      ? true
      : f === "complete"
        ? l.status === "complete"
        : l.status === "final element without controller" ||
          l.status === "controller without final element" ||
          l.status === "no measuring element",
  );
  return (
    <div className="space-y-3">
      <div className="flex gap-2">
        {LOOP_FILTERS.map(([k, label]) => (
          <button
            key={k}
            onClick={() => setF(k)}
            className={`rounded-full border px-3 py-1 text-xs ${f === k ? "border-ink bg-ink text-white" : "border-line bg-white"}`}
          >
            {label}
          </button>
        ))}
        <span className="self-center text-xs text-muted">
          Only flow, temperature, pressure and level loops are checked; on/off valves and DCS blocks are not.
        </span>
      </div>
      <div className="overflow-x-auto rounded-lg border border-line bg-white">
        <table className="w-full text-sm">
          <thead className="bg-paper text-left text-muted">
            <tr>
              <th className="p-3">Loop</th>
              <th className="p-3">Members</th>
              <th className="p-3">Sheets</th>
              <th className="p-3">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {shown.slice(0, 400).map((l) => (
              <tr key={l.loop}>
                <td className="p-3 font-mono text-xs">{l.loop}</td>
                <td className="p-3 font-mono text-xs">{l.members.map((m) => m.tag).join(", ")}</td>
                <td className="p-3 font-mono text-xs text-muted">
                  {l.sheets.map((s) => s.replace("KMS-PR-PID-", "")).join(", ")}
                </td>
                <td className={`p-3 ${l.status === "complete" ? "text-ok" : l.status === "not checked" ? "text-muted" : "text-warn"}`}>
                  {l.status}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
