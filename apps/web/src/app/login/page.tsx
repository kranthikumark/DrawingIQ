"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { api } from "@/lib/api";

export default function LoginPage() {
  return (
    <Suspense>
      <Login />
    </Suspense>
  );
}

function Login() {
  const params = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.login(email, password);
      const next = params.get("next");
      // only same-site paths: never redirect to another site after sign-in
      window.location.href = next && next.startsWith("/") && !next.startsWith("//") ? next : "/";
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed");
      setBusy(false);
    }
  };

  return (
    <div className="hero-wash relative flex min-h-screen items-center justify-center overflow-hidden bg-canvas px-4 py-10">
      <PipeArt />
      <div className="relative grid w-full max-w-5xl items-center gap-10 lg:grid-cols-[1.1fr_1fr]">
        <section className="hidden lg:block">
          <div className="grid h-12 w-12 place-items-center rounded-2xl bg-ink text-base font-bold text-white">
            <span>
              d<span className="text-brand">iq</span>
            </span>
          </div>
          <h1 className="text-brand-gradient mt-8 text-7xl font-semibold leading-[1.02] tracking-tight">DrawingIQ</h1>
          <p className="mt-5 max-w-md text-lg leading-relaxed text-ink/80">
            Read P&amp;ID drawing sets against their legend, trace every line across sheets, and write the project
            document.
          </p>
          <ul className="mt-8 space-y-3 text-[15px] text-ink/80">
            {["Symbols, tags and line numbers from vector drawings", "Connectors paired across sheets, loops checked",
              "Word document and Excel registers, drawing by drawing"].map((t) => (
              <li key={t} className="flex items-center gap-3">
                <span className="grid h-6 w-6 place-items-center rounded-full bg-brand-soft text-ok">
                  <svg viewBox="0 0 24 24" className="h-3.5 w-3.5" fill="none" stroke="currentColor" strokeWidth={2.4}>
                    <path d="m5 12.5 4.5 4.5L19 7.5" strokeLinecap="round" strokeLinejoin="round" />
                  </svg>
                </span>
                {t}
              </li>
            ))}
          </ul>
        </section>

        <section className="mx-auto w-full max-w-md rounded-[28px] bg-white p-8 shadow-[0_24px_60px_-28px_rgba(20,24,31,0.35)] sm:p-10">
          <div className="mb-8 flex items-center gap-3 lg:hidden">
            <div className="grid h-11 w-11 place-items-center rounded-xl bg-ink text-[15px] font-bold text-white">
              <span>
                d<span className="text-brand">iq</span>
              </span>
            </div>
            <span className="text-brand-gradient text-2xl font-semibold tracking-tight">DrawingIQ</span>
          </div>
          <h2 className="text-3xl font-semibold tracking-tight">Welcome back</h2>
          <p className="mt-2 text-muted">Sign in to your P&amp;ID workspace.</p>

          <form className="mt-8 space-y-5" onSubmit={submit}>
            <label className="block">
              <span className="mb-1.5 block text-sm font-medium">Email</span>
              <input
                type="email"
                autoComplete="username"
                required
                autoFocus
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@company.com"
                className="w-full rounded-2xl border border-line bg-white px-4 py-3 text-[15px] outline-none transition focus:border-ink focus:ring-4 focus:ring-brand/15"
              />
            </label>
            <label className="block">
              <span className="mb-1.5 block text-sm font-medium">Password</span>
              <div className="relative">
                <input
                  type={show ? "text" : "password"}
                  autoComplete="current-password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Your password"
                  className="w-full rounded-2xl border border-line bg-white px-4 py-3 pr-20 text-[15px] outline-none transition focus:border-ink focus:ring-4 focus:ring-brand/15"
                />
                <button
                  type="button"
                  onClick={() => setShow(!show)}
                  aria-label={show ? "Hide password" : "Show password"}
                  className="absolute inset-y-0 right-2 my-auto h-9 rounded-xl px-3 text-sm text-muted hover:text-ink"
                >
                  {show ? "Hide" : "Show"}
                </button>
              </div>
            </label>

            {error && (
              <p role="alert" className="rounded-2xl bg-red-50 px-4 py-3 text-sm text-bad">
                {error.charAt(0).toUpperCase() + error.slice(1)}.
              </p>
            )}

            <button
              type="submit"
              disabled={busy}
              className="w-full rounded-full bg-ink py-3.5 text-[15px] font-semibold text-white transition hover:bg-black disabled:opacity-60"
            >
              {busy ? "Signing in…" : "Sign in"}
            </button>
          </form>
          <p className="mt-8 text-center text-sm text-muted">Access is for registered users. Ask your administrator to reset a password.</p>
        </section>
      </div>
    </div>
  );
}

/** Faint pipe-and-valve line art in the background. */
function PipeArt() {
  return (
    <svg className="pointer-events-none absolute inset-0 h-full w-full" viewBox="0 0 1200 800" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      <g fill="none" stroke="#2fcb63" strokeOpacity="0.16" strokeWidth="2">
        <path d="M-20 640 H360 V520 H620 V700 H1220" />
        <path d="M-20 140 H240 V260 H900 V90 H1220" />
        <path d="M980 800 V520 H1220" />
        <circle cx="620" cy="520" r="22" />
        <path d="M290 628 l20 12 l-20 12 z M330 628 l-20 12 l20 12 z" />
        <path d="M720 248 l20 12 l-20 12 z M760 248 l-20 12 l20 12 z" />
        <rect x="1060" y="70" width="80" height="40" rx="4" />
        <circle cx="240" cy="260" r="4" fill="#2fcb63" fillOpacity="0.25" />
        <circle cx="900" cy="260" r="4" fill="#2fcb63" fillOpacity="0.25" />
      </g>
    </svg>
  );
}
