"use client";

// Settings: AI model providers. Keys are write-only here: the API returns only their last characters.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Icon } from "@/components/icons";
import { Badge, Pill, SectionTitle } from "@/components/ui";
import { api, type AIProvider, type AISettings } from "@/lib/api";

const ACCENT: Record<string, string> = {
  openai: "from-[#10a37f] to-[#5cd6b4]",
  gemini: "from-[#4285f4] to-[#9b72cb]",
  copilot: "from-[#0078d4] to-[#50e6ff]",
  grok: "from-[#111111] to-[#6b6b6b]",
  muse: "from-[#0866ff] to-[#7aa7ff]",
  anthropic: "from-[#c96442] to-[#e8a27c]",
};

export default function SettingsPage() {
  const qc = useQueryClient();
  const settings = useQuery({ queryKey: ["ai-settings"], queryFn: api.aiSettings });
  const set = (d: AISettings) => qc.setQueryData(["ai-settings"], d);

  if (settings.isLoading) return <p className="text-sm text-muted">Loading…</p>;
  if (settings.error) return <p className="text-sm text-bad">Cannot reach the API: {settings.error.message}</p>;
  const s = settings.data!;

  return (
    <div className="space-y-10">
      <header className="border-b border-line pb-5">
        <p className="text-sm text-muted">Settings</p>
        <h1 className="mt-1 flex items-center gap-3 text-3xl font-semibold tracking-tight">
          <span className="grid h-10 w-10 place-items-center rounded-xl bg-brand-soft text-ok">
            <Icon.settings className="h-5 w-5" />
          </span>
          AI models
        </h1>
        <p className="mt-2 max-w-3xl text-muted">
          Store an API key for each provider you use, test it, and choose the default model the application calls.
          Keys are kept encrypted on this server and are never shown again in full.
        </p>
      </header>

      <DefaultCard s={s} onChange={set} />

      <section>
        <SectionTitle>Providers</SectionTitle>
        <div className="grid gap-4 xl:grid-cols-2">
          {s.providers.map((p) => (
            <ProviderCard key={p.provider} p={p} onChange={set} />
          ))}
        </div>
      </section>

      <TryPrompt s={s} />
    </div>
  );
}

function DefaultCard({ s, onChange }: { s: AISettings; onChange: (d: AISettings) => void }) {
  const configured = s.providers.filter((p) => p.configured && p.enabled);
  const current = s.providers.find((p) => p.provider === s.default);
  const def = useMutation({ mutationFn: (p: string | null) => api.setAIDefault(p), onSuccess: onChange });
  const pol = useMutation({ mutationFn: (v: boolean) => api.setAIPolicy(v), onSuccess: onChange });
  return (
    <section className="grid gap-4 lg:grid-cols-2">
      <div className="rounded-2xl bg-paper p-5">
        <p className="text-sm text-muted">Default model</p>
        <p className="mt-1 text-2xl font-semibold tracking-tight">
          {current ? current.label : "None chosen"}
          {current && (
            <span className="ml-2 text-base font-normal text-muted">
              {current.model ?? current.default_model ?? current.options.deployment ?? ""}
            </span>
          )}
        </p>
        <div className="mt-4 flex flex-wrap items-center gap-2">
          <select
            aria-label="Default AI provider"
            className="rounded-full border border-line bg-white px-4 py-2 text-sm"
            value={s.default ?? ""}
            onChange={(e) => def.mutate(e.target.value || null)}
            disabled={def.isPending}
          >
            <option value="">No default</option>
            {configured.map((p) => (
              <option key={p.provider} value={p.provider}>
                {p.label}
              </option>
            ))}
          </select>
          {!configured.length && <span className="text-sm text-muted">Add a key below first.</span>}
        </div>
        {def.error && <p className="mt-2 text-sm text-bad">{def.error.message}</p>}
      </div>
      <div className="rounded-2xl bg-paper p-5">
        <div className="flex items-start justify-between gap-4">
          <div>
            <p className="font-semibold">Send drawing data to AI models</p>
            <p className="mt-1 text-sm text-muted">
              Off by default. When on, steps may send crops of the client&apos;s drawings to the default provider. Turn it
              on only once the client has agreed in writing, and use a provider plan that does not train on your data.
            </p>
          </div>
          <Toggle
            on={s.policy.allow_drawing_data}
            label="Send drawing data to AI models"
            onClick={() => pol.mutate(!s.policy.allow_drawing_data)}
            disabled={pol.isPending}
          />
        </div>
        <p className="mt-3 text-sm">
          {s.policy.allow_drawing_data ? (
            <Badge tone="warn">Drawing data may be sent</Badge>
          ) : (
            <Badge tone="brand">No drawing data leaves this server</Badge>
          )}
        </p>
      </div>
    </section>
  );
}

function Toggle({ on, onClick, label, disabled }: { on: boolean; onClick: () => void; label: string; disabled?: boolean }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-label={label}
      onClick={onClick}
      disabled={disabled}
      className={`relative h-7 w-12 shrink-0 rounded-full transition ${on ? "bg-brand" : "bg-line"} disabled:opacity-50`}
    >
      <span className={`absolute top-1 h-5 w-5 rounded-full bg-white shadow transition-all ${on ? "left-6" : "left-1"}`} />
    </button>
  );
}

function statusBadge(p: AIProvider) {
  if (!p.configured) return <Badge tone="muted">Not set</Badge>;
  if (p.status === "ok") return <Badge tone="brand">Connected</Badge>;
  if (p.status === "failed") return <Badge tone="bad">Check failed</Badge>;
  return <Badge tone="muted">Key saved · untested</Badge>;
}

const FIELD = "w-full rounded-xl border border-line bg-white px-3 py-2 text-sm outline-none focus:border-ink";

function ProviderCard({ p, onChange }: { p: AIProvider; onChange: (d: AISettings) => void }) {
  const [key, setKey] = useState("");
  const [show, setShow] = useState(false);
  const [model, setModel] = useState(p.model ?? "");
  const [baseUrl, setBaseUrl] = useState(p.base_url ?? "");
  const [deployment, setDeployment] = useState(p.options.deployment ?? "");
  const [apiVersion, setApiVersion] = useState(p.options.api_version ?? "");
  useEffect(() => {
    setModel(p.model ?? "");
    setBaseUrl(p.base_url ?? "");
    setDeployment(p.options.deployment ?? "");
    setApiVersion(p.options.api_version ?? "");
  }, [p.model, p.base_url, p.options.deployment, p.options.api_version]);

  const save = useMutation({
    mutationFn: () =>
      api.saveAIProvider(p.provider, {
        ...(key.trim() ? { api_key: key.trim() } : {}),
        model,
        base_url: baseUrl,
        ...(p.kind === "azure" ? { options: { deployment, api_version: apiVersion } } : {}),
      }),
    onSuccess: (d) => {
      setKey("");
      onChange(d);
    },
  });
  const test = useMutation({
    mutationFn: async () => {
      if (key.trim() || dirty) await save.mutateAsync();
      return api.testAIProvider(p.provider);
    },
    onSuccess: onChange,
  });
  const makeDefault = useMutation({ mutationFn: () => api.setAIDefault(p.provider), onSuccess: onChange });
  const remove = useMutation({ mutationFn: () => api.saveAIProvider(p.provider, { clear_key: true }), onSuccess: onChange });

  const dirty =
    (model || "") !== (p.model ?? "") ||
    (baseUrl || "") !== (p.base_url ?? "") ||
    (deployment || "") !== (p.options.deployment ?? "") ||
    (apiVersion || "") !== (p.options.api_version ?? "");
  const models = p.models_available.length ? p.models_available : p.suggested_models;
  const busy = save.isPending || test.isPending || makeDefault.isPending || remove.isPending;
  const error = save.error ?? test.error ?? makeDefault.error ?? remove.error;
  const listId = `models-${p.provider}`;

  return (
    <div className={`rounded-2xl border p-5 ${p.is_default ? "border-brand shadow-[0_0_0_3px_rgba(47,203,99,0.15)]" : "border-line"}`}>
      <div className="flex items-start gap-4">
        <span className={`grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-gradient-to-br text-lg font-semibold text-white ${ACCENT[p.provider] ?? "from-ink to-muted"}`}>
          {p.label[0]}
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-lg font-semibold">{p.label}</h3>
            {statusBadge(p)}
            {p.is_default && <Badge tone="brand">Default</Badge>}
          </div>
          <p className="mt-1 text-sm text-muted">{p.note}</p>
          <a href={p.key_url} target="_blank" rel="noreferrer" className="mt-1 inline-flex items-center gap-1 text-sm text-accent hover:underline">
            Get an API key <Icon.external className="h-3.5 w-3.5" />
          </a>
        </div>
      </div>

      <form
        className="mt-4 space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <label className="block text-sm">
          <span className="mb-1 block text-muted">API key</span>
          <div className="flex gap-2">
            <input
              className={FIELD}
              type={show ? "text" : "password"}
              autoComplete="off"
              spellCheck={false}
              value={key}
              onChange={(e) => setKey(e.target.value)}
              placeholder={p.configured ? `Stored, ends in ${p.key_hint || "…"}. Type a new key to replace it.` : "Paste the key"}
            />
            <button type="button" className="rounded-xl border border-line px-3 text-sm text-muted hover:text-ink" onClick={() => setShow(!show)}>
              {show ? "Hide" : "Show"}
            </button>
          </div>
        </label>

        {p.kind === "azure" ? (
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="block text-sm sm:col-span-3">
              <span className="mb-1 block text-muted">Endpoint</span>
              <input className={FIELD} value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} placeholder="https://your-resource.openai.azure.com" />
            </label>
            <label className="block text-sm sm:col-span-2">
              <span className="mb-1 block text-muted">Deployment name</span>
              <input className={FIELD} value={deployment} onChange={(e) => setDeployment(e.target.value)} placeholder="e.g. gpt-4o-prod" />
            </label>
            <label className="block text-sm">
              <span className="mb-1 block text-muted">API version</span>
              <input className={FIELD} value={apiVersion} onChange={(e) => setApiVersion(e.target.value)} placeholder="2024-10-21" />
            </label>
          </div>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block text-sm">
              <span className="mb-1 block text-muted">Model</span>
              <input
                className={FIELD}
                list={listId}
                value={model}
                onChange={(e) => setModel(e.target.value)}
                placeholder={p.default_model ?? (p.models_available.length ? "Choose from the list" : "Test the key to list models")}
              />
              <datalist id={listId}>
                {models.map((m) => (
                  <option key={m} value={m} />
                ))}
              </datalist>
            </label>
            {p.kind === "openai" && (
              <label className="block text-sm">
                <span className="mb-1 block text-muted">Base URL</span>
                <input className={FIELD} value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} placeholder={p.default_base_url ?? ""} />
              </label>
            )}
          </div>
        )}

        {p.status_detail && (
          <p className={`text-sm ${p.status === "failed" ? "text-bad" : "text-muted"}`}>
            {p.status_detail}
            {p.checked_at && <span className="text-muted"> · checked {new Date(p.checked_at).toLocaleString()}</span>}
          </p>
        )}
        {error && <p className="text-sm text-bad">{error.message}</p>}

        <div className="flex flex-wrap gap-2 pt-1">
          <Pill kind="solid" type="submit" disabled={busy || (!key.trim() && !dirty)}>
            {save.isPending ? "Saving…" : "Save"}
          </Pill>
          <Pill type="button" onClick={() => test.mutate()} disabled={busy || (!p.configured && !key.trim())}>
            <Icon.key className="h-4 w-4" />
            {test.isPending ? "Testing…" : "Test connection"}
          </Pill>
          {!p.is_default && (
            <Pill type="button" kind="soft" onClick={() => makeDefault.mutate()} disabled={busy || !p.configured}>
              Make default
            </Pill>
          )}
          {p.configured && (
            <Pill
              type="button"
              onClick={() => {
                if (window.confirm(`Remove the stored ${p.label} key?`)) remove.mutate();
              }}
              disabled={busy}
            >
              Remove key
            </Pill>
          )}
        </div>
      </form>
    </div>
  );
}

function TryPrompt({ s }: { s: AISettings }) {
  const [prompt, setPrompt] = useState("In one sentence, what does the line number RW-2\"-A1-IV-C30-702032 on a P&ID describe?");
  const [provider, setProvider] = useState<string>("");
  const run = useMutation({ mutationFn: () => api.tryAI(prompt, provider || undefined) });
  const configured = s.providers.filter((p) => p.configured && p.enabled);
  return (
    <section>
      <SectionTitle>Try a prompt</SectionTitle>
      <div className="rounded-2xl bg-paper p-5">
        <p className="text-sm text-muted">
          Sends this text only (no drawing data) to the default model, or the provider you pick, so you can check the setup.
          It uses a few tokens on your account.
        </p>
        <textarea
          aria-label="Prompt"
          className={`${FIELD} mt-3 min-h-[90px]`}
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
        />
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <select
            aria-label="Provider for this prompt"
            className="rounded-full border border-line bg-white px-4 py-2 text-sm"
            value={provider}
            onChange={(e) => setProvider(e.target.value)}
          >
            <option value="">Default model{s.default ? ` (${s.providers.find((p) => p.provider === s.default)?.label})` : ""}</option>
            {configured.map((p) => (
              <option key={p.provider} value={p.provider}>
                {p.label}
              </option>
            ))}
          </select>
          <Pill kind="solid" onClick={() => run.mutate()} disabled={run.isPending || !prompt.trim() || (!s.default && !provider)}>
            {run.isPending ? "Asking…" : "Send"}
          </Pill>
        </div>
        {run.error && <p className="mt-3 text-sm text-bad">{run.error.message}</p>}
        {run.data && (
          <div className="mt-4 rounded-xl bg-white p-4 text-sm">
            <p className="text-xs font-semibold uppercase tracking-wide text-muted">
              {run.data.label} · {run.data.model}
            </p>
            <p className="mt-2 whitespace-pre-wrap">{run.data.answer}</p>
          </div>
        )}
      </div>
    </section>
  );
}
