"use client";

// A project's overview pieces, shared by the dashboard and the project workspace.

import { useQuery } from "@tanstack/react-query";
import { DocumentBar } from "@/components/document";
import { ExtractBar } from "@/components/extraction";
import { GraphBar } from "@/components/graph";
import { TextLayerBar } from "@/components/text-layer";
import { FeatureCard, pct, ResultsStrip } from "@/components/ui";
import { api, type ProjectSummary } from "@/lib/api";

export function projectStage(p: ProjectSummary): { label: string; tone: "brand" | "warn" | "muted" | "bad" } {
  const statuses = [p.text_status, p.legend_status, p.extract_status, p.graph_status, p.document_status];
  if (statuses.includes("failed")) return { label: "Needs attention", tone: "bad" };
  const busy = (p.sheets_by_status.queued ?? 0) + (p.sheets_by_status.processing ?? 0);
  if (busy || statuses.some((s) => s === "running" || s === "building" || s === "decoding"))
    return { label: "Working", tone: "warn" };
  if (p.document_status === "done") return { label: "Ready", tone: "brand" };
  if (p.graph_status === "done") return { label: "Graph built", tone: "brand" };
  if (p.extract_status === "done") return { label: "Extracted", tone: "brand" };
  if (p.text_status === "done") return { label: "Text read", tone: "muted" };
  return { label: p.sheet_count ? "Uploaded" : "New", tone: "muted" };
}

function n(v: number | undefined | null): string {
  return v == null ? "—" : v.toLocaleString();
}

export function WorkspaceCards({ p }: { p: ProjectSummary }) {
  const base = `/projects/${p.id}`;
  const t = p.text_report?.totals ?? {};
  const x = p.extract_report?.totals ?? {};
  // the same count as the Review page and the sidebar badge
  const queue = useQuery({
    queryKey: ["pending", p.id],
    queryFn: () => api.nodes(p.id, undefined, "needs_review"),
    staleTime: 60_000,
  });
  const pending = queue.data?.filter((x) => x.type !== "Connector").length;
  const extracted = ["instruments", "valves", "fittings", "equipment", "line_numbers"].reduce((a, k) => a + (x[k] ?? 0), 0);
  const m = p.graph_report?.matching;
  const lr = p.legend_report;
  const dict = p.text_report?.dictionary;
  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
      <FeatureCard href={`${base}?tab=sheets`} title="drawing sheets" value={n(p.sheet_count)}>
        {n(x.instruments)} instruments, {n(x.valves)} valves and {n(t.line_numbers)} line-number labels read across the set.
      </FeatureCard>
      <FeatureCard
        href={`${base}?tab=review`}
        title="items to review"
        before={pending != null && extracted ? n(extracted) : undefined}
        value={n(pending)}
      >
        Of everything extracted, confident items were accepted automatically; the rest wait for an engineer, worst
        sheets first.
      </FeatureCard>
      <FeatureCard href={`${base}?tab=network`} title="connectors matched" value={m?.rate != null ? pct(m.rate, 1) : "—"}>
        Off-sheet connectors paired across drawings, lines traced through the network, loops and QA findings.
      </FeatureCard>
      <FeatureCard href={`${base}?tab=documents`} title="Project document and registers">
        A Word document drawing by drawing, and Excel lists of lines, equipment, instruments, valves and take-off.
      </FeatureCard>
      <FeatureCard href={`${base}?tab=rulebook`} title="Rulebook" value={lr?.symbols != null ? `${lr.symbols} symbols ·` : undefined}>
        The legend as data: symbols with their names, {n(lr?.codes)} codes in {n(lr?.tables)} tables, and the gaps it leaves open.
      </FeatureCard>
      <FeatureCard href={`${base}?tab=glyphs`} title="of text glyphs named" value={dict ? pct(dict.text_glyph_coverage, 1) : "—"}>
        The stroke font read as a glyph dictionary; name the rarer shapes once and every sheet re-reads.
      </FeatureCard>
    </div>
  );
}

export function ProjectResults({ p }: { p: ProjectSummary }) {
  const t = p.text_report?.totals ?? {};
  const x = p.extract_report?.totals ?? {};
  const valvesOnLine = p.graph_report?.valves_on_line_number ?? x.valves_on_line_number;
  return (
    <ResultsStrip
      title="Pipeline results"
      subtitle={`What DrawingIQ read from ${p.name}`}
      tiles={[
        { value: t.line_numbers ? pct((t.line_numbers_valid ?? 0) / t.line_numbers, 1) : "—", label: "Line numbers valid" },
        { value: pct(p.text_report?.dictionary?.text_glyph_coverage, 1), label: "Glyphs named" },
        { value: pct(p.graph_report?.matching?.rate, 1), label: "Connectors matched" },
        { value: x.valves ? pct((valvesOnLine ?? 0) / x.valves) : "—", label: "Valves on a line" },
      ]}
    />
  );
}

export function PipelineCard({ p }: { p: ProjectSummary }) {
  return (
    <div className="grid gap-3 lg:grid-cols-2 [&>div]:flex-col [&>div]:items-start [&>div]:justify-between [&>div]:rounded-2xl [&>div]:border-0 [&>div]:bg-paper [&>div]:px-5 [&>div]:py-5">
      <TextLayerBar project={p} />
      <ExtractBar project={p} />
      <GraphBar project={p} />
      <DocumentBar project={p} />
    </div>
  );
}
