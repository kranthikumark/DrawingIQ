"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Icon } from "@/components/icons";
import { projectStage, ProjectResults, WorkspaceCards } from "@/components/project-overview";
import { Badge, Hero, Initials, Pill, PillLink, SectionTitle } from "@/components/ui";
import { api, type ProjectSummary } from "@/lib/api";

export default function Dashboard() {
  const projects = useQuery({ queryKey: ["projects"], queryFn: api.projects });
  const list = projects.data ?? [];
  const sheets = list.reduce((n, p) => n + p.sheet_count, 0);
  const featured = list[0];

  return (
    <div className="space-y-12">
      <Hero
        title="DrawingIQ"
        eyebrow="P&ID workspace"
        right={
          <div className="flex items-center gap-5">
            <div className="text-right">
              <p className="text-2xl font-semibold tracking-tight sm:text-3xl">
                {list.length} {list.length === 1 ? "project" : "projects"}
              </p>
              <p className="mt-1 text-muted">{sheets} drawing pages</p>
            </div>
            <Initials text="Drawing IQ" />
          </div>
        }
      />

      <section>
        <SectionTitle>Manage your projects</SectionTitle>
        <div className="divide-y divide-line">
          {projects.isLoading && <p className="py-4 text-sm text-muted">Loading…</p>}
          {projects.error && <p className="py-4 text-sm text-bad">Cannot reach the API: {projects.error.message}</p>}
          {list.map((p) => (
            <ProjectRow key={p.id} p={p} />
          ))}
          <NewProject />
        </div>
      </section>

      {featured && (
        <section>
          <SectionTitle aside={<span className="text-sm text-muted">{featured.name}</span>}>Explore your workspace</SectionTitle>
          <WorkspaceCards p={featured} />
        </section>
      )}

      {featured && <ProjectResults p={featured} />}
    </div>
  );
}

function ProjectRow({ p }: { p: ProjectSummary }) {
  const stage = projectStage(p);
  const doc = p.document_status === "done";
  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-4 py-5">
      <Badge tone={stage.tone}>{stage.label}</Badge>
      <div className="min-w-[200px] flex-1">
        <p className="text-lg font-semibold">{p.name}</p>
        <p className="text-muted">
          {p.client ?? "—"} · {p.file_count} files · {p.sheet_count} sheets
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
        <PillLink href={`/projects/${p.id}`}>Open workspace</PillLink>
        <PillLink href={`/projects/${p.id}?tab=review`}>Review queue</PillLink>
      </div>
      <div className="hidden h-12 w-px bg-line lg:block" />
      <div className="flex min-w-[220px] items-center gap-3">
        <Icon.document className="h-6 w-6 text-muted" />
        <div>
          <p className="font-semibold">Project document</p>
          <p className="text-sm text-muted">{doc ? `Written ${p.document_report?.generated}` : "Not written yet"}</p>
        </div>
      </div>
      <div className="flex flex-wrap gap-2">
        {doc ? (
          <>
            <PillLink href={api.projectDocument(p.id)} external>
              Word
            </PillLink>
            <PillLink href={api.projectRegisters(p.id)} external>
              Excel
            </PillLink>
          </>
        ) : (
          <PillLink href={`/projects/${p.id}?tab=documents`}>Write it</PillLink>
        )}
      </div>
    </div>
  );
}

function NewProject() {
  const qc = useQueryClient();
  const router = useRouter();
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
    <form
      id="new-project"
      className="flex flex-wrap items-center gap-3 py-5"
      onSubmit={(e) => {
        e.preventDefault();
        if (name.trim()) create.mutate();
      }}
    >
      <Badge tone="muted">New</Badge>
      <input
        className="w-full rounded-full border border-line px-4 py-2 text-sm outline-none focus:border-ink sm:w-60"
        value={name}
        onChange={(e) => setName(e.target.value)}
        placeholder="Project name"
        aria-label="Project name"
        required
      />
      <input
        className="w-full rounded-full border border-line px-4 py-2 text-sm outline-none focus:border-ink sm:w-60"
        value={client}
        onChange={(e) => setClient(e.target.value)}
        placeholder="Client (optional)"
        aria-label="Client"
      />
      <Pill kind="solid" disabled={create.isPending}>
        <Icon.plus className="h-4 w-4" />
        {create.isPending ? "Creating…" : "New project"}
      </Pill>
      {create.error && <p className="w-full text-sm text-bad">{create.error.message}</p>}
    </form>
  );
}
