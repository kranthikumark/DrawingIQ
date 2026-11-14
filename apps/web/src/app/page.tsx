"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api } from "@/lib/api";

export default function ProjectsPage() {
  const qc = useQueryClient();
  const router = useRouter();
  const projects = useQuery({ queryKey: ["projects"], queryFn: api.projects });
  const [name, setName] = useState("");
  const [client, setClient] = useState("");

  const create = useMutation({
    mutationFn: () => api.createProject({ name, client: client || undefined }),
    onSuccess: (p) => {
      qc.invalidateQueries({ queryKey: ["projects"] });
      router.push(`/projects/${p.id}`);
    },
  });

  return (
    <div className="space-y-8">
      <section>
        <h1 className="text-2xl font-semibold">Projects</h1>
        <p className="mt-1 text-sm text-muted">
          Each project holds one legend and its drawing sets. The legend becomes the project&apos;s rulebook.
        </p>
      </section>

      <form
        className="flex flex-wrap items-end gap-3 rounded-lg border border-line bg-white p-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) create.mutate();
        }}
      >
        <label className="flex flex-col text-sm">
          <span className="mb-1 text-muted">Project name</span>
          <input
            className="w-64 rounded border border-line px-3 py-2"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Kaneka KMS"
            required
          />
        </label>
        <label className="flex flex-col text-sm">
          <span className="mb-1 text-muted">Client</span>
          <input
            className="w-64 rounded border border-line px-3 py-2"
            value={client}
            onChange={(e) => setClient(e.target.value)}
            placeholder="Optional"
          />
        </label>
        <button
          className="rounded bg-accent px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
          disabled={create.isPending}
        >
          {create.isPending ? "Creating…" : "New project"}
        </button>
        {create.error && <p className="w-full text-sm text-bad">{create.error.message}</p>}
      </form>

      <section className="overflow-hidden rounded-lg border border-line bg-white">
        {projects.isLoading && <p className="p-4 text-sm text-muted">Loading…</p>}
        {projects.error && (
          <p className="p-4 text-sm text-bad">Cannot reach the API: {projects.error.message}</p>
        )}
        {projects.data?.length === 0 && <p className="p-4 text-sm text-muted">No projects yet.</p>}
        <ul className="divide-y divide-line">
          {projects.data?.map((p) => (
            <li key={p.id}>
              <Link href={`/projects/${p.id}`} className="flex items-center justify-between p-4 hover:bg-paper">
                <div>
                  <p className="font-medium">{p.name}</p>
                  <p className="text-sm text-muted">{p.client ?? "—"}</p>
                </div>
                <p className="text-sm text-muted">
                  {p.file_count} files · {p.sheet_count} sheets
                </p>
              </Link>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
