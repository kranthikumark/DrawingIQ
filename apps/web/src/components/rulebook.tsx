"use client";

// Step 4 UI: the rulebook. The project pack checked against the legend sheets:
// code tables with the legend crop beside each value, the symbol gallery, and
// the open questions (gaps) with evidence from the drawings.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import {
  api,
  type EntryEdit,
  type Gap,
  type LegendSymbol,
  type ProjectSummary,
  type RowStatus,
  type Rulebook as RulebookData,
  type RulebookRow,
  type RulebookTable,
  type SymbolState,
} from "@/lib/api";

type View = "tables" | "symbols" | "gaps";

const STATUS: Record<RowStatus, { label: string; cls: string; hint: string }> = {
  match: { label: "Matches", cls: "bg-green-50 text-ok", hint: "Pack and legend say the same" },
  differs: { label: "Differs", cls: "bg-amber-50 text-warn", hint: "Pack and legend disagree; the pack value is used" },
  legend_only: { label: "Legend only", cls: "bg-blue-50 text-accent", hint: "On the legend sheet but not in the pack" },
  pack_only: { label: "Not on legend", cls: "bg-paper text-muted", hint: "In the pack but not found on the legend sheet" },
  no_meaning: { label: "No meaning", cls: "bg-amber-50 text-warn", hint: "Listed, but nobody says what it means" },
};

function useRulebook(projectId: string) {
  return useQuery({ queryKey: ["rulebook", projectId], queryFn: () => api.rulebook(projectId) });
}

function useInvalidate(projectId: string) {
  const qc = useQueryClient();
  return () => {
    qc.invalidateQueries({ queryKey: ["rulebook", projectId] });
    qc.invalidateQueries({ queryKey: ["project", projectId] });
  };
}

export function Rulebook({ project }: { project: ProjectSummary }) {
  const rb = useRulebook(project.id);
  const [view, setView] = useState<View>("tables");
  if (rb.isLoading) return <p className="text-sm text-muted">Loading…</p>;
  if (rb.error) return <p className="text-sm text-bad">{rb.error.message}</p>;
  const data = rb.data!;
  const s = data.summary;
  const attention = (s.by_status?.differs ?? 0) + (s.by_status?.legend_only ?? 0) + (s.by_status?.no_meaning ?? 0);

  return (
    <div className="space-y-4">
      <LegendBar project={project} data={data} />
      {data.has_pack && (
        <>
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <ViewButton active={view === "tables"} onClick={() => setView("tables")}>
              Code tables <Count n={s.rows} extra={attention ? `${attention} to check` : undefined} />
            </ViewButton>
            <ViewButton active={view === "symbols"} onClick={() => setView("symbols")}>
              Symbols <Count n={s.symbols} extra={s.symbols ? `${s.symbols_confirmed ?? 0} confirmed` : undefined} />
            </ViewButton>
            <ViewButton active={view === "gaps"} onClick={() => setView("gaps")}>
              Open questions <Count n={s.gaps_open} extra={`of ${s.gaps ?? 0}`} />
            </ViewButton>
          </div>
          {view === "tables" && <TablesView projectId={project.id} data={data} />}
          {view === "symbols" && <SymbolsView projectId={project.id} data={data} />}
          {view === "gaps" && <GapsView projectId={project.id} data={data} />}
        </>
      )}
    </div>
  );
}

function ViewButton({ active, onClick, children }: { active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      onClick={onClick}
      className={`rounded-full border px-3 py-1.5 ${active ? "border-ink bg-ink text-white" : "border-line bg-white hover:border-ink"}`}
    >
      {children}
    </button>
  );
}

function Count({ n, extra }: { n?: number; extra?: string }) {
  return (
    <span className="ml-1 tabular-nums opacity-75">
      {n ?? 0}
      {extra ? ` · ${extra}` : ""}
    </span>
  );
}

// ---------------------------------------------------------------- header

function LegendBar({ project, data }: { project: ProjectSummary; data: RulebookData }) {
  const invalidate = useInvalidate(project.id);
  const run = useMutation({ mutationFn: () => api.runLegend(project.id), onSuccess: invalidate });
  const confirm = useMutation({
    mutationFn: (v: boolean) => api.confirmPack(project.id, v),
    onSuccess: invalidate,
  });
  const running = project.legend_status === "running";
  const r = project.legend_report;
  const s = data.summary;
  const open = (s.gaps_open ?? 0) + (s.by_status?.differs ?? 0);

  return (
    <div className="space-y-3 rounded-lg border border-line bg-white px-4 py-3 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="font-medium">Legend sheets</p>
          <p className="text-muted">
            {project.legend_status === "idle" && "Not read yet. Finds each symbol with its name, and the code tables."}
            {running && "Reading the legend sheets… (about a minute per sheet)"}
            {project.legend_status === "failed" && <span className="text-bad">Failed: {r?.error}</span>}
            {project.legend_status === "done" && r && (
              <>
                {r.sheets} legend sheet{r.sheets === 1 ? "" : "s"} · {r.symbols} symbols · {r.tables} code tables ·{" "}
                {r.codes} codes read
              </>
            )}
          </p>
        </div>
        <button
          className="rounded-full bg-ink px-4 py-2 font-medium text-white disabled:opacity-50"
          disabled={running || run.isPending}
          onClick={() => run.mutate()}
        >
          {running ? "Reading…" : project.legend_status === "idle" ? "Read legend" : "Read legend again"}
        </button>
      </div>
      {run.error && <p className="text-bad">{run.error.message}</p>}

      {data.has_pack ? (
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-3">
          <div>
            <p className="font-medium">
              Project pack <span className="font-mono text-xs text-muted">{data.pack_name}</span>
            </p>
            <p className="text-muted">
              {data.confirmed ? (
                <span className="text-ok">Confirmed {data.confirmed_at?.replace("T", " ").slice(0, 16)}</span>
              ) : (
                <>
                  {s.by_status?.match ?? 0} of {s.rows ?? 0} codes match the legend · {s.confirmed ?? 0} checked ·{" "}
                  {s.gaps_open ?? 0} open questions
                </>
              )}
            </p>
          </div>
          {data.confirmed ? (
            <button className="rounded-full border border-line px-4 py-2" onClick={() => confirm.mutate(false)}>
              Reopen for edits
            </button>
          ) : (
            <button
              className="rounded-full border border-ok px-4 py-2 font-medium text-ok hover:bg-green-50 disabled:opacity-50"
              disabled={confirm.isPending}
              onClick={() => {
                if (open === 0 || window.confirm(`${open} questions or differences are still open. Confirm the pack anyway?`))
                  confirm.mutate(true);
              }}
            >
              Confirm pack
            </button>
          )}
        </div>
      ) : (
        project.legend_status === "done" && <p className="text-warn">No pack yet: read the legend to build one.</p>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- code tables

function TablesView({ projectId, data }: { projectId: string; data: RulebookData }) {
  const [only, setOnly] = useState(false);
  const [newTable, setNewTable] = useState("");
  const invalidate = useInvalidate(projectId);
  const add = useMutation({
    mutationFn: () => api.addTable(projectId, newTable),
    onSuccess: () => {
      setNewTable("");
      invalidate();
    },
  });
  return (
    <div className="space-y-4">
      <label className="flex items-center gap-2 text-sm text-muted">
        <input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} />
        Only rows that need a decision (differs, legend only, no meaning)
      </label>
      {data.tables.map((t) => (
        <TableCard key={t.key} projectId={projectId} table={t} onlyAttention={only} groups={data.groups} />
      ))}
      <form
        className="flex items-center gap-2 text-sm"
        onSubmit={(e) => {
          e.preventDefault();
          if (newTable.trim()) add.mutate();
        }}
      >
        <input
          className="w-64 rounded border border-line px-2 py-1.5"
          placeholder="New table, e.g. valve_spec"
          value={newTable}
          onChange={(e) => setNewTable(e.target.value)}
        />
        <button className="rounded-full border border-line px-4 py-1.5 disabled:opacity-50" disabled={!newTable.trim()}>
          Add table
        </button>
        {add.error && <span className="text-bad">{add.error.message}</span>}
      </form>
    </div>
  );
}

function TableCard({
  projectId,
  table,
  onlyAttention,
  groups,
}: {
  projectId: string;
  table: RulebookTable;
  onlyAttention: boolean;
  groups: RulebookData["groups"];
}) {
  const rows = onlyAttention
    ? table.rows.filter((r) => r.status === "differs" || r.status === "legend_only" || r.status === "no_meaning")
    : table.rows;
  const invalidate = useInvalidate(projectId);
  const confirmAll = useMutation({
    mutationFn: async () => {
      for (const r of table.rows.filter((r) => r.status === "match" && !r.confirmed))
        await api.putEntry(projectId, { table: table.key, code: r.code, confirmed: true });
    },
    onSuccess: invalidate,
  });
  const unconfirmedMatches = table.rows.filter((r) => r.status === "match" && !r.confirmed).length;
  if (onlyAttention && rows.length === 0) return null;
  const myGroups = groups.filter((g) => g.table === table.key);

  return (
    <section className="overflow-hidden rounded-lg border border-line bg-white">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-paper px-3 py-2 text-sm">
        <div>
          <span className="font-medium">{table.title}</span>
          <span className="ml-2 font-mono text-xs text-muted">{table.key}</span>
          {table.legend_header && table.legend_header !== table.title && (
            <span className="ml-2 text-xs text-muted">legend: “{table.legend_header}”</span>
          )}
          {!table.in_pack && <span className="ml-2 text-xs text-accent">new from legend</span>}
        </div>
        <div className="flex items-center gap-3 text-xs text-muted">
          {(Object.keys(STATUS) as RowStatus[])
            .filter((k) => table.counts[k])
            .map((k) => (
              <span key={k}>
                {table.counts[k]} {STATUS[k].label.toLowerCase()}
              </span>
            ))}
          <span>
            {table.confirmed}/{table.rows.length} checked
          </span>
          {unconfirmedMatches > 0 && (
            <button
              className="rounded border border-line bg-white px-2 py-1 text-ink hover:border-ok disabled:opacity-50"
              disabled={confirmAll.isPending}
              onClick={() => confirmAll.mutate()}
              title="Mark every row where pack and legend agree as checked"
            >
              {confirmAll.isPending ? "Checking…" : `Check ${unconfirmedMatches} matches`}
            </button>
          )}
        </div>
      </header>
      {myGroups.map((g) => (
        <div key={g.name} className="flex flex-wrap items-center gap-3 border-b border-line px-3 py-2 text-sm">
          {g.rect && (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={api.sheetCrop(g.sheet_id, g.rect, 2, 500)} alt={g.name} className="h-24 rounded border border-line" />
          )}
          <div>
            <p>
              Group <span className="font-medium">“{g.name}”</span>: {g.legend_codes.length} codes on the legend
            </p>
            <p className="text-xs text-muted">
              {g.missing_in_pack.length === 0 && g.missing_on_legend.length === 0
                ? "Same codes as the pack."
                : `Not in pack: ${g.missing_in_pack.join(", ") || "—"} · not on legend: ${g.missing_on_legend.join(", ") || "—"}`}
            </p>
          </div>
        </div>
      ))}
      <table className="w-full text-sm">
        <thead className="text-left text-xs text-muted">
          <tr className="border-b border-line">
            <th className="w-32 px-3 py-1.5 font-normal">Code</th>
            <th className="px-3 py-1.5 font-normal">On the legend sheet</th>
            <th className="px-3 py-1.5 font-normal">Pack meaning (used for checks)</th>
            <th className="w-28 px-3 py-1.5 font-normal">Status</th>
            <th className="w-20 px-3 py-1.5 font-normal">Checked</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {rows.map((r) => (
            <EntryRow key={r.code} projectId={projectId} table={table.key} row={r} />
          ))}
          <NewEntryRow projectId={projectId} table={table.key} />
        </tbody>
      </table>
    </section>
  );
}

function EntryRow({ projectId, table, row }: { projectId: string; table: string; row: RulebookRow }) {
  const invalidate = useInvalidate(projectId);
  const [draft, setDraft] = useState<string | null>(null);
  const edit = useMutation({
    mutationFn: (body: Omit<EntryEdit, "table" | "code">) => api.putEntry(projectId, { table, code: row.code, ...body }),
    onSuccess: () => {
      setDraft(null);
      invalidate();
    },
  });
  const st = STATUS[row.status];
  const value = draft ?? row.pack ?? "";
  const dirty = draft !== null && draft !== (row.pack ?? "");

  return (
    <tr className="align-top">
      <td className="px-3 py-2">
        <span className="font-mono text-xs">{row.code}</span>
        {row.legend_code && row.legend_code !== row.code && !row.as_symbol && (
          <p className="text-xs text-muted">read as {row.legend_code}</p>
        )}
      </td>
      <td className="px-3 py-2">
        {row.sheet_id && row.rect ? (
          <div className="space-y-1">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={api.sheetCrop(row.sheet_id, row.rect, row.as_symbol ? 2 : 0.3, row.as_symbol ? 160 : 420)}
              alt={row.legend ?? row.code}
              loading="lazy"
              className={`${row.as_symbol ? "h-10" : "h-6"} max-w-full rounded-sm`}
            />
            <p className="text-xs text-muted">
              {row.as_symbol && "symbol: "}
              {row.legend}
              {row.legend_also.length > 0 && <span className="text-warn"> · also listed as: {row.legend_also.join("; ")}</span>}
            </p>
          </div>
        ) : (
          <span className="text-xs text-muted">{row.in_group ? "in a group, no meaning given" : "not found"}</span>
        )}
      </td>
      <td className="px-3 py-2">
        <div className="flex items-center gap-1">
          <input
            className="w-full rounded border border-transparent px-1.5 py-1 hover:border-line focus:border-accent"
            value={value}
            title={value}
            placeholder={row.status === "no_meaning" ? "Add a meaning…" : "—"}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && dirty) edit.mutate({ meaning: draft, set_meaning: true, confirmed: true });
              if (e.key === "Escape") setDraft(null);
            }}
          />
          {dirty && (
            <button
              className="rounded-full bg-ink px-2 py-1 text-xs text-white"
              onClick={() => edit.mutate({ meaning: draft, set_meaning: true, confirmed: true })}
            >
              Save
            </button>
          )}
        </div>
        {!dirty && row.legend && (row.status === "differs" || row.status === "legend_only") && (
          <button
            className="mt-1 text-xs text-accent hover:underline"
            onClick={() => edit.mutate({ meaning: row.legend, set_meaning: true, confirmed: true })}
          >
            {row.status === "legend_only" ? "Add to pack with the legend's meaning" : "Use the legend's wording"}
          </button>
        )}
        {edit.error && <p className="text-xs text-bad">{edit.error.message}</p>}
      </td>
      <td className="px-3 py-2">
        <span className={`rounded px-1.5 py-0.5 text-xs ${st.cls}`} title={st.hint}>
          {st.label}
        </span>
      </td>
      <td className="px-3 py-2">
        <div className="flex items-center gap-2">
          <input
            type="checkbox"
            aria-label={`Checked ${row.code}`}
            checked={row.confirmed}
            disabled={edit.isPending}
            onChange={(e) => edit.mutate({ confirmed: e.target.checked })}
          />
          {row.pack !== null || row.status !== "legend_only" ? (
            <button
              className="text-xs text-muted hover:text-bad"
              title="Remove this code from the pack"
              onClick={() => window.confirm(`Remove ${row.code} from the pack?`) && edit.mutate({ delete: true })}
            >
              ✕
            </button>
          ) : null}
        </div>
      </td>
    </tr>
  );
}

function NewEntryRow({ projectId, table }: { projectId: string; table: string }) {
  const invalidate = useInvalidate(projectId);
  const [code, setCode] = useState("");
  const [meaning, setMeaning] = useState("");
  const add = useMutation({
    mutationFn: () =>
      api.putEntry(projectId, { table, code: code.trim(), meaning: meaning.trim() || null, set_meaning: true, confirmed: true }),
    onSuccess: () => {
      setCode("");
      setMeaning("");
      invalidate();
    },
  });
  return (
    <tr className="bg-paper/50">
      <td className="px-3 py-2">
        <input
          className="w-full rounded border border-line px-1.5 py-1 font-mono text-xs"
          placeholder="New code"
          value={code}
          onChange={(e) => setCode(e.target.value)}
        />
      </td>
      <td className="px-3 py-2 text-xs text-muted">Added by engineer</td>
      <td className="px-3 py-2">
        <input
          className="w-full rounded border border-line px-1.5 py-1"
          placeholder="Meaning"
          value={meaning}
          onChange={(e) => setMeaning(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && code.trim() && add.mutate()}
        />
      </td>
      <td className="px-3 py-2" colSpan={2}>
        <button
          className="rounded border border-line bg-white px-2 py-1 text-xs disabled:opacity-50"
          disabled={!code.trim() || add.isPending}
          onClick={() => add.mutate()}
        >
          Add code
        </button>
        {add.error && <p className="text-xs text-bad">{add.error.message}</p>}
      </td>
    </tr>
  );
}

// ---------------------------------------------------------------- symbols

const SYMBOL_FILTERS: { key: "all" | SymbolState; label: string }[] = [
  { key: "all", label: "All" },
  { key: "proposed", label: "To check" },
  { key: "confirmed", label: "Confirmed" },
  { key: "rejected", label: "Not symbols" },
];

function SymbolsView({ projectId, data }: { projectId: string; data: RulebookData }) {
  const [filter, setFilter] = useState<"all" | SymbolState>("all");
  const [section, setSection] = useState<string>("all");
  const invalidate = useInvalidate(projectId);
  const sections = useMemo(
    () => Array.from(new Set(data.symbols.map((s) => s.section ?? "—"))),
    [data.symbols],
  );
  const shown = data.symbols.filter(
    (s) => (filter === "all" || s.state === filter) && (section === "all" || (s.section ?? "—") === section),
  );
  const confirmShown = useMutation({
    mutationFn: async () => {
      for (const s of shown.filter((s) => s.state === "proposed"))
        await api.putSymbol(projectId, s.id, { state: "confirmed" });
    },
    onSuccess: invalidate,
  });
  const missing = data.pack_symbols.filter((p) => !p.found);
  const toCheck = shown.filter((s) => s.state === "proposed").length;

  if (data.symbols.length === 0)
    return <p className="text-sm text-muted">No symbols yet. Read the legend sheets to find them.</p>;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <div className="flex overflow-hidden rounded border border-line bg-white">
          {SYMBOL_FILTERS.map((f) => (
            <button
              key={f.key}
              className={`px-3 py-1.5 ${filter === f.key ? "bg-ink text-white" : "hover:bg-paper"}`}
              onClick={() => setFilter(f.key)}
            >
              {f.label}
            </button>
          ))}
        </div>
        <select
          className="rounded border border-line bg-white px-2 py-1.5"
          value={section}
          onChange={(e) => setSection(e.target.value)}
          aria-label="Legend section"
        >
          <option value="all">All sections</option>
          {sections.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </select>
        <span className="text-muted">{shown.length} shown</span>
        {toCheck > 0 && (
          <button
            className="ml-auto rounded border border-ok px-3 py-1.5 text-ok hover:bg-green-50 disabled:opacity-50"
            disabled={confirmShown.isPending}
            onClick={() => confirmShown.mutate()}
          >
            {confirmShown.isPending ? "Confirming…" : `Confirm ${toCheck} shown`}
          </button>
        )}
      </div>
      {missing.length > 0 && (
        <p className="rounded border border-amber-200 bg-amber-50 px-3 py-2 text-sm">
          In the pack but not found on the legend: {missing.map((m) => m.name).join(", ")}
        </p>
      )}
      <div className="grid grid-cols-[repeat(auto-fill,minmax(200px,1fr))] gap-3">
        {shown.map((s) => (
          <SymbolCard key={s.id} projectId={projectId} symbol={s} categories={data.categories} />
        ))}
      </div>
    </div>
  );
}

function SymbolCard({ projectId, symbol, categories }: { projectId: string; symbol: LegendSymbol; categories: string[] }) {
  const invalidate = useInvalidate(projectId);
  const [name, setName] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: (body: { name?: string; category?: string; state?: SymbolState }) =>
      api.putSymbol(projectId, symbol.id, body),
    onSuccess: () => {
      setName(null);
      invalidate();
    },
  });
  const ring =
    symbol.state === "confirmed" ? "border-ok" : symbol.state === "rejected" ? "border-line opacity-60" : "border-line";

  return (
    <div className={`flex flex-col rounded-lg border bg-white ${ring}`}>
      <div className="flex h-28 items-center justify-center border-b border-line bg-white p-2">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={api.symbolImage(projectId, symbol.id)} alt={symbol.name} loading="lazy" className="max-h-full max-w-full" />
      </div>
      <div className="flex flex-1 flex-col gap-1.5 p-2 text-sm">
        <input
          className="w-full rounded border border-transparent px-1 py-0.5 font-medium hover:border-line focus:border-accent"
          value={name ?? symbol.name}
          onChange={(e) => setName(e.target.value)}
          onBlur={() => name !== null && name.trim() && name !== symbol.name && save.mutate({ name })}
          onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
          aria-label="Symbol name"
        />
        {symbol.legend_text !== symbol.name && <p className="px-1 text-xs text-muted">legend: {symbol.legend_text}</p>}
        <div className="flex flex-wrap items-center gap-1 px-1 text-xs text-muted">
          {symbol.section && <span className="rounded bg-paper px-1.5 py-0.5">{symbol.section}</span>}
          <select
            className="rounded border border-line bg-white px-1 py-0.5"
            value={symbol.category ?? ""}
            onChange={(e) => save.mutate({ category: e.target.value })}
            aria-label="Pack category"
          >
            <option value="">no category</option>
            {categories.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
          {symbol.tags.length > 0 && <span>tags {symbol.tags.join(" ")}</span>}
        </div>
        <div className="mt-auto flex gap-1 pt-1">
          <button
            className={`flex-1 rounded border px-2 py-1 text-xs ${symbol.state === "confirmed" ? "border-ok bg-green-50 text-ok" : "border-line hover:border-ok"}`}
            onClick={() => save.mutate({ state: symbol.state === "confirmed" ? "proposed" : "confirmed" })}
          >
            {symbol.state === "confirmed" ? "✓ Confirmed" : "Confirm"}
          </button>
          <button
            className={`flex-1 rounded border px-2 py-1 text-xs ${symbol.state === "rejected" ? "border-bad text-bad" : "border-line hover:border-bad"}`}
            onClick={() => save.mutate({ state: symbol.state === "rejected" ? "proposed" : "rejected" })}
          >
            {symbol.state === "rejected" ? "Not a symbol" : "Not a symbol?"}
          </button>
        </div>
        {save.error && <p className="text-xs text-bad">{save.error.message}</p>}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- gaps

function GapsView({ projectId, data }: { projectId: string; data: RulebookData }) {
  const open = data.gaps.filter((g) => !g.resolved);
  const done = data.gaps.filter((g) => g.resolved);
  return (
    <div className="space-y-3">
      <p className="text-sm text-muted">
        Questions the legend leaves open. Some come with the pack; others are codes the drawings use that the legend
        never defines. Define the codes or write the answer, then mark the question resolved.
      </p>
      {[...open, ...done].map((g) => (
        <GapCard key={g.id} projectId={projectId} gap={g} />
      ))}
    </div>
  );
}

function GapCard({ projectId, gap }: { projectId: string; gap: Gap }) {
  const invalidate = useInvalidate(projectId);
  const [answer, setAnswer] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);
  const save = useMutation({
    mutationFn: (resolved: boolean) => api.putGap(projectId, gap.id, { answer: answer ?? gap.answer, resolved }),
    onSuccess: () => {
      setAnswer(null);
      invalidate();
    },
  });
  const evidence = showAll ? gap.evidence : gap.evidence.slice(0, 12);
  const undefinedCount = gap.evidence.filter((e) => !e.defined).length;

  return (
    <section className={`rounded-lg border bg-white ${gap.resolved ? "border-line opacity-70" : "border-amber-200"}`}>
      <header className="flex flex-wrap items-start justify-between gap-2 px-4 py-3">
        <div>
          <p className="font-medium">{gap.text}</p>
          <p className="text-xs text-muted">
            {gap.source === "drawings" ? "found on the drawings" : "noted in the pack"}
            {gap.table && (
              <>
                {" "}
                · answered in table <span className="font-mono">{gap.table}</span>
              </>
            )}
            {gap.evidence.length > 0 && ` · ${undefinedCount} of ${gap.evidence.length} still undefined`}
          </p>
        </div>
        {gap.resolved ? (
          <span className="rounded bg-green-50 px-2 py-0.5 text-xs text-ok">Resolved</span>
        ) : (
          <span className="rounded bg-amber-50 px-2 py-0.5 text-xs text-warn">Open</span>
        )}
      </header>
      {gap.evidence.length > 0 && (
        <table className="w-full border-t border-line text-sm">
          <thead className="text-left text-xs text-muted">
            <tr>
              <th className="w-28 px-4 py-1.5 font-normal">Code</th>
              <th className="w-20 px-2 py-1.5 font-normal">Uses</th>
              <th className="px-2 py-1.5 font-normal">Seen on</th>
              <th className="px-2 py-1.5 font-normal">{gap.table ? "Meaning" : ""}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {evidence.map((e) => (
              <EvidenceRow key={e.code} projectId={projectId} gap={gap} code={e.code} count={e.count}
                sheets={e.sheets} example={e.example} defined={e.defined} />
            ))}
          </tbody>
        </table>
      )}
      {gap.evidence.length > 12 && (
        <button className="px-4 py-1 text-xs text-accent hover:underline" onClick={() => setShowAll(!showAll)}>
          {showAll ? "Show fewer" : `Show all ${gap.evidence.length}`}
        </button>
      )}
      <div className="flex flex-wrap items-end gap-2 border-t border-line px-4 py-3">
        <textarea
          className="min-h-[2.25rem] flex-1 rounded border border-line px-2 py-1.5 text-sm"
          rows={1}
          placeholder="Answer or note (e.g. who confirmed it)"
          value={answer ?? gap.answer ?? ""}
          onChange={(e) => setAnswer(e.target.value)}
        />
        {answer !== null && answer !== (gap.answer ?? "") && (
          <button className="rounded-full border border-line px-4 py-1.5 text-sm" onClick={() => save.mutate(gap.resolved)}>
            Save note
          </button>
        )}
        <button
          className={`rounded px-3 py-1.5 text-sm ${gap.resolved ? "border border-line" : "bg-ink text-white"}`}
          disabled={save.isPending}
          onClick={() => save.mutate(!gap.resolved)}
        >
          {gap.resolved ? "Reopen" : "Mark resolved"}
        </button>
        {save.error && <p className="w-full text-xs text-bad">{save.error.message}</p>}
      </div>
    </section>
  );
}

function EvidenceRow({
  projectId,
  gap,
  code,
  count,
  sheets,
  example,
  defined,
}: {
  projectId: string;
  gap: Gap;
  code: string;
  count: number;
  sheets?: string[];
  example?: string | null;
  defined: boolean;
}) {
  const invalidate = useInvalidate(projectId);
  const [meaning, setMeaning] = useState("");
  const define = useMutation({
    mutationFn: () =>
      api.putEntry(projectId, { table: gap.table!, code, meaning: meaning.trim(), set_meaning: true, confirmed: true }),
    onSuccess: () => {
      setMeaning("");
      invalidate();
    },
  });
  return (
    <tr className="align-top">
      <td className="px-4 py-1.5 font-mono text-xs">{code}</td>
      <td className="px-2 py-1.5 tabular-nums text-muted">{count}</td>
      <td className="px-2 py-1.5 text-xs text-muted">
        {sheets?.slice(0, 3).map((s) => s.replace("KMS-PR-PID-", "")).join(", ")}
        {sheets && sheets.length > 3 && " …"}
        {example && <p className="font-mono text-ink">{example}</p>}
      </td>
      <td className="px-2 py-1.5">
        {gap.table &&
          (defined ? (
            <span className="text-xs text-ok">defined in {gap.table}</span>
          ) : (
            <form
              className="flex gap-1"
              onSubmit={(e) => {
                e.preventDefault();
                if (meaning.trim()) define.mutate();
              }}
            >
              <input
                className="w-full rounded border border-line px-1.5 py-1 text-sm"
                placeholder="What does it mean?"
                value={meaning}
                onChange={(e) => setMeaning(e.target.value)}
              />
              <button className="rounded border border-line px-2 text-xs disabled:opacity-50" disabled={!meaning.trim()}>
                Define
              </button>
            </form>
          ))}
        {define.error && <p className="text-xs text-bad">{define.error.message}</p>}
      </td>
    </tr>
  );
}
