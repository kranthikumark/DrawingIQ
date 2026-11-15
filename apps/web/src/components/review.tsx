"use client";

// Step 6: one sheet in a zoomable viewer with every extracted item boxed, a review queue
// (accept / correct / reject), the sheet's counts and its document section.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type ReviewNode, type ReviewState, type SheetReview } from "@/lib/api";

const TYPE_LABEL: Record<string, string> = {
  Instrument: "Instrument",
  Valve: "Valve",
  Fitting: "Fitting",
  Equipment: "Equipment",
  LineNumber: "Line number",
  OffPageReference: "Off-sheet ref.",
};
const TYPE_COLOUR: Record<string, string> = {
  Instrument: "#1f5fbf",
  Valve: "#be1e1e",
  Fitting: "#1d7a46",
  Equipment: "#783caa",
  LineNumber: "#5b6676",
  OffPageReference: "#0f766e",
};
const STATE_LABEL: Record<ReviewState, string> = {
  needs_review: "To review",
  auto: "Auto-accepted",
  approved: "Accepted",
  corrected: "Corrected",
  rejected: "Rejected",
};
const STATE_CLS: Record<ReviewState, string> = {
  needs_review: "bg-amber-50 text-warn",
  auto: "bg-paper text-muted",
  approved: "bg-green-50 text-ok",
  corrected: "bg-blue-50 text-accent",
  rejected: "bg-red-50 text-bad",
};

function label(n: ReviewNode): string {
  if (n.key) return n.key;
  const sym = n.attrs.symbol as string | undefined;
  return sym ? sym.split(" / ")[0].split(".")[0] : TYPE_LABEL[n.type] ?? n.type;
}

export function ReviewWorkspace({ projectId, sheetId }: { projectId: string; sheetId: string }) {
  const qc = useQueryClient();
  const review = useQuery({ queryKey: ["review", sheetId], queryFn: () => api.sheetReview(sheetId) });
  const summary = useQuery({ queryKey: ["summary", sheetId], queryFn: () => api.sheetSummary(sheetId) });
  const [selected, setSelected] = useState<string | null>(null);
  const [queue, setQueue] = useState<"pending" | "all">("pending");
  const [hidden, setHidden] = useState<Set<string>>(new Set(["OffPageReference"]));

  const nodes = useMemo(() => review.data?.nodes ?? [], [review.data]);
  const pending = nodes.filter((n) => n.review_state === "needs_review");
  const listed = (queue === "pending" ? pending : nodes).filter((n) => !hidden.has(n.type));
  const current = nodes.find((n) => n.id === selected) ?? null;

  const replace = useCallback(
    (updated: ReviewNode[]) => {
      qc.setQueryData<SheetReview>(["review", sheetId], (old) =>
        old ? { ...old, nodes: old.nodes.map((n) => updated.find((u) => u.id === n.id) ?? n) } : old,
      );
      qc.invalidateQueries({ queryKey: ["summary", sheetId] });
    },
    [qc, sheetId],
  );

  const act = useMutation({
    mutationFn: (v: { node: ReviewNode; action: string; key?: string | null }) =>
      api.reviewNode(v.node.id, { action: v.action, key: v.key }),
    onSuccess: (n) => {
      replace([n]);
      if (n.review_state !== "needs_review") {
        const next = pending.find((p) => p.id !== n.id && !hidden.has(p.type));
        if (queue === "pending" && next) setSelected(next.id);
      }
    },
  });
  const bulk = useMutation({
    mutationFn: (ids: string[]) => api.reviewBulk(ids, "accept"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["review", sheetId] }).then(() =>
      qc.invalidateQueries({ queryKey: ["summary", sheetId] })),
  });

  // keyboard: a accept, r reject, j / k next / previous in the list
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if ((e.target as HTMLElement)?.tagName === "INPUT") return;
      const i = listed.findIndex((n) => n.id === selected);
      if (e.key === "j" || e.key === "ArrowDown") setSelected(listed[Math.min(listed.length - 1, i + 1)]?.id ?? null);
      else if (e.key === "k" || e.key === "ArrowUp") setSelected(listed[Math.max(0, i - 1)]?.id ?? null);
      else if (e.key === "a" && current) act.mutate({ node: current, action: "accept" });
      else if (e.key === "r" && current) act.mutate({ node: current, action: "reject" });
      else return;
      e.preventDefault();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [listed, selected, current, act]);

  if (review.isLoading) return <p className="text-sm text-muted">Loading sheet…</p>;
  if (review.error) return <p className="text-sm text-bad">{review.error.message}</p>;
  const data = review.data!;
  const s = summary.data;
  const types = Array.from(new Set(nodes.map((n) => n.type)));

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <Link href={`/projects/${projectId}`} className="text-sm text-accent hover:underline">
            ← Project
          </Link>
          <h1 className="font-mono text-xl font-semibold">{data.sheet.drawing_no ?? "Sheet"}</h1>
          <p className="text-sm text-muted">{data.sheet.title}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-sm">
          {s && (
            <span className="text-muted">
              {s.review.pending} to review · {s.review.accepted} accepted · {s.review.rejected} rejected
            </span>
          )}
          <a
            href={api.sheetDocument(sheetId)}
            className="rounded-full bg-ink px-4 py-2 font-medium text-white"
            title="This drawing's section of the project document, from accepted items"
          >
            Download section (.docx)
          </a>
        </div>
      </div>

      <div className="flex flex-wrap gap-2 text-xs">
        {types.map((t) => (
          <label key={t} className="flex cursor-pointer items-center gap-1 rounded-full border border-line bg-white px-2 py-1">
            <input
              type="checkbox"
              checked={!hidden.has(t)}
              onChange={() => {
                const h = new Set(hidden);
                if (h.has(t)) h.delete(t);
                else h.add(t);
                setHidden(h);
              }}
            />
            <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: TYPE_COLOUR[t] ?? "#999" }} />
            {TYPE_LABEL[t] ?? t} ({nodes.filter((n) => n.type === t).length})
          </label>
        ))}
      </div>

      <div className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <SheetViewer
          sheetId={sheetId}
          page={data.page}
          tiles={data.tiles}
          nodes={nodes.filter((n) => !hidden.has(n.type))}
          selected={selected}
          onSelect={setSelected}
        />
        <aside className="flex max-h-[78vh] flex-col gap-3">
          {current ? (
            <ItemCard
              key={current.id}
              node={current}
              busy={act.isPending}
              onAction={(action, key) => act.mutate({ node: current, action, key })}
            />
          ) : (
            <p className="rounded-lg border border-line bg-white p-3 text-sm text-muted">
              Select an item on the drawing or in the list. Keys: <b>a</b> accept, <b>r</b> reject, <b>j</b>/<b>k</b> next
              and previous.
            </p>
          )}
          {act.error && <p className="text-sm text-bad">{act.error.message}</p>}
          <div className="flex min-h-0 flex-1 flex-col rounded-lg border border-line bg-white">
            <div className="flex items-center gap-1 border-b border-line p-2 text-sm">
              <button
                className={`rounded-full px-3 py-1 ${queue === "pending" ? "bg-ink text-white" : "text-muted"}`}
                onClick={() => setQueue("pending")}
              >
                To review ({pending.length})
              </button>
              <button
                className={`rounded-full px-3 py-1 ${queue === "all" ? "bg-ink text-white" : "text-muted"}`}
                onClick={() => setQueue("all")}
              >
                All ({nodes.length})
              </button>
              {queue === "pending" && listed.length > 0 && (
                <button
                  className="ml-auto rounded border border-line px-2 py-1 text-xs hover:border-ok disabled:opacity-50"
                  disabled={bulk.isPending}
                  onClick={() =>
                    window.confirm(`Accept all ${listed.length} items shown without looking at each?`) &&
                    bulk.mutate(listed.map((n) => n.id))
                  }
                >
                  Accept all shown
                </button>
              )}
            </div>
            <ul className="min-h-0 flex-1 divide-y divide-line overflow-auto text-sm">
              {listed.map((n) => (
                <li
                  key={n.id}
                  onClick={() => setSelected(n.id)}
                  className={`flex cursor-pointer items-center gap-2 px-3 py-1.5 ${n.id === selected ? "bg-paper" : "hover:bg-paper"}`}
                >
                  <span className="inline-block h-2.5 w-2.5 shrink-0 rounded-sm" style={{ background: TYPE_COLOUR[n.type] }} />
                  <span className="truncate font-mono text-xs">{label(n)}</span>
                  <span className={`ml-auto shrink-0 rounded px-1.5 py-0.5 text-[11px] ${STATE_CLS[n.review_state]}`}>
                    {STATE_LABEL[n.review_state]}
                  </span>
                </li>
              ))}
              {listed.length === 0 && (
                <li className="p-4 text-center text-muted">
                  {queue === "pending" ? "Nothing left to review on this sheet." : "No items."}
                </li>
              )}
            </ul>
          </div>
        </aside>
      </div>

      {s && <SheetCounts summary={s} />}
    </div>
  );
}

function ItemCard({
  node,
  busy,
  onAction,
}: {
  node: ReviewNode;
  busy: boolean;
  onAction: (action: string, key?: string | null) => void;
}) {
  const [key, setKey] = useState(node.key ?? "");
  const why = reason(node);
  const attrs = Object.entries(node.attrs).filter(
    ([k, v]) => v !== null && v !== undefined && v !== "" && !["symbol_key", "rotation"].includes(k) &&
      !(Array.isArray(v) && v.length === 0),
  );
  return (
    <div className="rounded-lg border border-line bg-white p-3 text-sm">
      <div className="flex items-center justify-between gap-2">
        <span className="font-medium">{TYPE_LABEL[node.type] ?? node.type}</span>
        <span className={`rounded px-1.5 py-0.5 text-xs ${STATE_CLS[node.review_state]}`}>
          {STATE_LABEL[node.review_state]}
        </span>
      </div>
      {why && <p className="mt-1 text-xs text-warn">{why}</p>}
      <label className="mt-2 block text-xs text-muted">
        Tag / value
        <input
          className="mt-0.5 w-full rounded border border-line px-2 py-1 font-mono text-sm"
          value={key}
          placeholder="(none)"
          onChange={(e) => setKey(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && key !== (node.key ?? "") && onAction("correct", key)}
        />
      </label>
      <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-xs">
        {attrs.map(([k, v]) => (
          <FragmentRow key={k} k={k} v={v} />
        ))}
        <dt className="text-muted">confidence</dt>
        <dd>
          {(node.confidence * 100).toFixed(0)}% · {node.source}
        </dd>
      </dl>
      <div className="mt-3 flex gap-2">
        {key !== (node.key ?? "") ? (
          <button className="flex-1 rounded-full bg-accent px-2 py-1.5 text-white disabled:opacity-50" disabled={busy}
            onClick={() => onAction("correct", key)}>
            Save correction
          </button>
        ) : (
          <button className="flex-1 rounded bg-ok px-2 py-1.5 text-white disabled:opacity-50" disabled={busy}
            onClick={() => onAction("accept")}>
            Accept (a)
          </button>
        )}
        <button className="flex-1 rounded border border-bad px-2 py-1.5 text-bad disabled:opacity-50" disabled={busy}
          onClick={() => onAction("reject")}>
          Reject (r)
        </button>
        {node.review_state !== "needs_review" && (
          <button className="rounded border border-line px-2 py-1.5 text-muted" disabled={busy}
            onClick={() => onAction("reopen")}>
            Reopen
          </button>
        )}
      </div>
    </div>
  );
}

function FragmentRow({ k, v }: { k: string; v: unknown }) {
  return (
    <>
      <dt className="text-muted">{k.replace(/_/g, " ")}</dt>
      <dd className="break-words">{Array.isArray(v) ? v.join("; ") : String(v)}</dd>
    </>
  );
}

function reason(n: ReviewNode): string | null {
  if (n.review_state !== "needs_review") return null;
  if (n.attrs.review) return `Flagged: ${n.attrs.review}`;
  if (n.source === "ocr") return "Tag read by OCR: check the letters.";
  const issues = n.attrs.issues as string[] | undefined;
  if (issues?.length) return `Check: ${issues.join("; ")}`;
  const corr = n.attrs.corrections as string[] | undefined;
  if (corr?.length) return `Repaired: ${corr.join("; ")}`;
  if (n.type === "Valve" && !n.key) return "Valve without a size-spec tag beside it.";
  if (n.type === "Instrument" && !n.attrs.loop) return "No loop number read.";
  return "Low confidence.";
}

// ---------------------------------------------------------------- viewer

type OSDViewer = import("openseadragon").Viewer;

function SheetViewer({
  sheetId,
  page,
  tiles,
  nodes,
  selected,
  onSelect,
}: {
  sheetId: string;
  page: { width: number; height: number };
  tiles: SheetReview["tiles"];
  nodes: ReviewNode[];
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  const host = useRef<HTMLDivElement>(null);
  const viewer = useRef<OSDViewer | null>(null);
  const osd = useRef<typeof import("openseadragon") | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    let destroyed = false;
    import("openseadragon").then((mod) => {
      if (destroyed || !host.current) return;
      const OSD = (mod.default ?? mod) as typeof import("openseadragon");
      osd.current = OSD;
      const v = OSD({
        element: host.current,
        // deep-zoom tiles rendered from the PDF on demand (sharp at every zoom)
        tileSources: {
          width: tiles.width,
          height: tiles.height,
          tileSize: tiles.tileSize,
          tileOverlap: 0,
          minLevel: Math.max(0, tiles.maxLevel - 6),
          maxLevel: tiles.maxLevel,
          getTileUrl: (level: number, x: number, y: number) => api.sheetTile(sheetId, level, x, y),
        } as unknown as string,
        showNavigationControl: true,
        showNavigator: true,
        navigatorPosition: "BOTTOM_RIGHT",
        maxZoomPixelRatio: 4,
        visibilityRatio: 0.8,
        gestureSettingsMouse: { clickToZoom: false, dblClickToZoom: true },
        prefixUrl: "https://cdn.jsdelivr.net/npm/openseadragon@5.0.1/build/openseadragon/images/",
      });
      v.addOnceHandler("open", () => setReady(true));
      viewer.current = v;
    });
    return () => {
      destroyed = true;
      viewer.current?.destroy();
      viewer.current = null;
    };
  }, [sheetId]); // eslint-disable-line react-hooks/exhaustive-deps

  // boxes: viewport units are image widths, so divide points by the page width
  useEffect(() => {
    const v = viewer.current;
    const OSD = osd.current;
    if (!ready || !v || !OSD) return;
    v.clearOverlays();
    for (const n of nodes) {
      const b = n.display_bbox;
      if (!b) continue;
      const pad = 1.2;
      const el = document.createElement("div");
      el.title = `${TYPE_LABEL[n.type] ?? n.type}: ${label(n)} (${STATE_LABEL[n.review_state]})`;
      const colour = TYPE_COLOUR[n.type] ?? "#999";
      const dashed = n.review_state === "needs_review";
      el.style.border = `${n.id === selected ? 3 : 1.5}px ${dashed ? "dashed" : "solid"} ${colour}`;
      el.style.background = n.id === selected ? `${colour}22` : n.review_state === "rejected" ? "#b4231822" : "transparent";
      el.style.cursor = "pointer";
      el.style.opacity = n.review_state === "rejected" ? "0.5" : "1";
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        onSelect(n.id);
      });
      // OSD swallows clicks on overlays unless they are marked as handled
      new OSD.MouseTracker({ element: el, clickHandler: () => onSelect(n.id) });
      const w = page.width;
      v.addOverlay({
        element: el,
        location: new OSD.Rect((b[0] - pad) / w, (b[1] - pad) / w, (b[2] - b[0] + 2 * pad) / w, (b[3] - b[1] + 2 * pad) / w),
      });
    }
  }, [ready, nodes, selected, onSelect, page.width]);

  // fly to the selected item
  useEffect(() => {
    const v = viewer.current;
    const OSD = osd.current;
    const n = nodes.find((x) => x.id === selected);
    if (!ready || !v || !OSD || !n?.display_bbox) return;
    const b = n.display_bbox;
    const w = page.width;
    const cx = (b[0] + b[2]) / 2 / w;
    const cy = (b[1] + b[3]) / 2 / w;
    const span = 70 / w;                    // show ~70 pt around the item
    v.viewport.fitBoundsWithConstraints(new OSD.Rect(cx - span / 2, cy - span / 3, span, (span * 2) / 3));
  }, [selected, ready]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="relative h-[78vh] overflow-hidden rounded-lg border border-line bg-white">
      <div ref={host} className="h-full w-full" />
      {!ready && <p className="absolute inset-0 grid place-items-center text-sm text-muted">Rendering the sheet…</p>}
    </div>
  );
}

// ---------------------------------------------------------------- counts

function SheetCounts({ summary }: { summary: import("@/lib/api").SheetSummary }) {
  const c = summary.counts;
  return (
    <section className="rounded-lg border border-line bg-white p-4 text-sm">
      <p className="mb-3 font-medium">Counts from accepted items</p>
      <div className="mb-4 grid grid-cols-3 gap-3 sm:grid-cols-6">
        {[
          ["Process lines", c.line_numbers],
          ["Instruments", c.instruments],
          ["Valves", c.valves],
          ["Fittings", c.fittings],
          ["Equipment", c.equipment],
          ["Other sheets", c.references],
        ].map(([k, v]) => (
          <div key={k as string} className="rounded border border-line p-2">
            <p className="text-xs text-muted">{k}</p>
            <p className="text-xl font-semibold tabular-nums">{v}</p>
          </div>
        ))}
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <div>
          <p className="mb-1 text-xs uppercase tracking-wide text-muted">Valves by size and spec</p>
          <table className="w-full">
            <tbody className="divide-y divide-line">
              {summary.valves.map((v, i) => (
                <tr key={i}>
                  <td className="py-1 font-mono text-xs">{v.size ?? "—"}</td>
                  <td className="py-1 font-mono text-xs">{v.spec ?? "—"}</td>
                  <td className="py-1">{v.type}</td>
                  <td className="py-1 text-right tabular-nums">{v.count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div>
          <p className="mb-1 text-xs uppercase tracking-wide text-muted">Instruments by measured variable</p>
          <table className="w-full">
            <tbody className="divide-y divide-line">
              {Object.entries(summary.instruments_by_variable).map(([k, v]) => (
                <tr key={k}>
                  <td className="py-1">{k}</td>
                  <td className="py-1 text-right tabular-nums">{v}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {summary.equipment.length > 0 && (
            <p className="mt-3 text-xs text-muted">Equipment: {summary.equipment.join(", ")}</p>
          )}
        </div>
      </div>
    </section>
  );
}
