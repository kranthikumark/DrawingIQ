"use client";

// Steps 8 and 9 UI: write the project document and the Excel registers, and download them.

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, type ProjectSummary } from "@/lib/api";

export function DocumentBar({ project }: { project: ProjectSummary }) {
  const qc = useQueryClient();
  const run = useMutation({
    mutationFn: () => api.runDocument(project.id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["project", project.id] }),
  });
  const status = project.document_status;
  const r = project.document_report;
  const running = status === "running";
  const ready = project.extract_status === "done";
  const a = r?.accepted ?? {};

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line bg-white px-4 py-3 text-sm">
      <div className="min-w-0 flex-1">
        <p className="font-medium">Project document and registers</p>
        <p className="text-muted">
          {!ready && status === "idle" && "Needs symbols and tags to be found first."}
          {ready && status === "idle" &&
            "Not written yet. A Word document, drawing by drawing, and Excel registers (lines, equipment, instruments, valves, take-off)."}
          {running && "Writing the document… (about 15 s)"}
          {status === "failed" && <span className="text-bad">Failed: {r?.error}</span>}
          {status === "done" && r && (
            <>
              {r.sheets} drawings in {r.chapters} chapters · {a.instruments ?? 0} instruments, {a.valves ?? 0} valves
              accepted · {r.pending} items still waiting for review are counted but not listed ·{" "}
              {((r.bytes ?? 0) / 1e6).toFixed(1)} MB · written {r.generated}
              {project.graph_status !== "done" && " · build the graph for interfaces and loops"}
            </>
          )}
        </p>
      </div>
      <div className="flex items-center gap-2">
        {status === "done" && (
          <a
            href={api.projectDocument(project.id)}
            className="rounded-full border border-ink px-4 py-2 font-medium text-ink hover:bg-paper"
          >
            Document .docx
          </a>
        )}
        {status === "done" && r?.registers && (
          <a
            href={api.projectRegisters(project.id)}
            className="rounded-full border border-ink px-4 py-2 font-medium text-ink hover:bg-paper"
          >
            Registers .xlsx
          </a>
        )}
        <button
          className="rounded-full bg-ink px-4 py-2 font-medium text-white disabled:opacity-50"
          disabled={!ready || running || run.isPending}
          onClick={() => run.mutate()}
        >
          {running ? "Working…" : status === "idle" ? "Write the document" : "Write again"}
        </button>
      </div>
      {run.error && <p className="w-full text-bad">{run.error.message}</p>}
    </div>
  );
}
