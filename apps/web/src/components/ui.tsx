"use client";

// Shared pieces of the workspace look: hero, section titles, pill buttons, feature cards, results strip.

import Link from "next/link";
import { Icon, type IconName } from "@/components/icons";

export function Hero({
  title,
  eyebrow,
  right,
}: {
  title: string;
  eyebrow?: React.ReactNode;
  right?: React.ReactNode;
}) {
  return (
    <section className="hero-wash -mx-5 -mt-5 flex flex-wrap items-end justify-between gap-6 rounded-t-[28px] px-5 pb-8 pt-8 sm:-mx-10 sm:-mt-8 sm:px-10 sm:pt-12">
      <div className="min-w-0">
        {eyebrow && <div className="mb-2 text-sm text-muted">{eyebrow}</div>}
        <h1 className="text-brand-gradient break-words text-4xl font-semibold leading-[1.05] tracking-tight sm:text-6xl">
          {title}
        </h1>
      </div>
      {right}
    </section>
  );
}

export function Initials({ text, size = "lg", badge }: { text: string; size?: "sm" | "lg"; badge?: string }) {
  const letters = text
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase())
    .join("");
  const dim = size === "lg" ? "h-20 w-20 text-2xl sm:h-24 sm:w-24" : "h-10 w-10 text-sm";
  return (
    <div className="relative shrink-0">
      <div
        className={`${dim} grid place-items-center rounded-full bg-gradient-to-br from-brand to-lime font-semibold text-white ring-4 ring-white shadow-sm`}
      >
        {letters || "?"}
      </div>
      {badge && (
        <span className="absolute -bottom-1 -right-2 rounded-md bg-brand-soft px-2 py-0.5 text-xs font-semibold text-ok shadow-sm">
          {badge}
        </span>
      )}
    </div>
  );
}

export function SectionTitle({ children, aside }: { children: React.ReactNode; aside?: React.ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <h2 className="text-2xl font-semibold tracking-tight sm:text-[28px]">{children}</h2>
      {aside}
    </div>
  );
}

const PILL =
  "inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-full px-4 py-2 text-sm font-medium transition disabled:opacity-50";
const PILL_KIND = {
  outline: "border border-line bg-white text-ink hover:border-ink",
  solid: "bg-ink text-white hover:bg-black",
  soft: "bg-brand-soft text-ok hover:bg-[#d8f3d5]",
};

export function Pill({
  kind = "outline",
  className = "",
  ...rest
}: React.ButtonHTMLAttributes<HTMLButtonElement> & { kind?: keyof typeof PILL_KIND }) {
  return <button className={`${PILL} ${PILL_KIND[kind]} ${className}`} {...rest} />;
}

export function PillLink({
  href,
  kind = "outline",
  children,
  external,
}: {
  href: string;
  kind?: keyof typeof PILL_KIND;
  children: React.ReactNode;
  external?: boolean;
}) {
  if (external)
    return (
      <a href={href} className={`${PILL} ${PILL_KIND[kind]}`}>
        {children}
      </a>
    );
  return (
    <Link href={href} className={`${PILL} ${PILL_KIND[kind]}`}>
      {children}
    </Link>
  );
}

export function Badge({ children, tone = "brand" }: { children: React.ReactNode; tone?: "brand" | "warn" | "muted" | "bad" }) {
  const t = {
    brand: "bg-brand-soft text-ok",
    warn: "bg-amber-100 text-warn",
    muted: "bg-paper text-muted",
    bad: "bg-red-100 text-bad",
  }[tone];
  return <span className={`inline-flex items-center rounded-md px-2.5 py-1 text-xs font-semibold ${t}`}>{children}</span>;
}

export function FeatureCard({
  href,
  icon,
  title,
  before,
  value,
  children,
}: {
  href?: string;
  icon?: IconName;
  title: string;
  before?: string;
  value?: string;
  children: React.ReactNode;
}) {
  const I = icon ? Icon[icon] : null;
  const body = (
    <>
      <div className="flex items-start justify-between gap-3">
        <h3 className="flex flex-wrap items-baseline gap-x-2 text-lg font-semibold leading-snug">
          {before && <span className="text-muted line-through decoration-2">{before}</span>}
          {value && <span>{value}</span>}
          <span>{title}</span>
        </h3>
        {href ? (
          <Icon.chevron className="mt-1 h-5 w-5 shrink-0 text-muted transition group-hover:translate-x-0.5 group-hover:text-ink" />
        ) : (
          I && <I className="mt-1 h-5 w-5 shrink-0 text-muted" />
        )}
      </div>
      <p className="mt-2 text-[15px] leading-relaxed text-muted">{children}</p>
    </>
  );
  const cls = "group block rounded-2xl bg-paper p-5 transition";
  return href ? (
    <Link href={href} className={`${cls} hover:bg-[#eef0ec]`}>
      {body}
    </Link>
  ) : (
    <div className={cls}>{body}</div>
  );
}

export function ResultsStrip({
  title,
  subtitle,
  tiles,
}: {
  title: string;
  subtitle: string;
  tiles: { value: string; label: string }[];
}) {
  return (
    <section className="relative overflow-hidden rounded-[28px] border border-line bg-white p-6 sm:p-8">
      {/* a faint rising line behind the tiles, as in a results chart */}
      <svg viewBox="0 0 600 160" preserveAspectRatio="none" className="pointer-events-none absolute inset-y-0 right-0 hidden h-full w-2/3 lg:block" aria-hidden="true">
        {[40, 80, 120].map((y) => (
          <line key={y} x1="0" x2="600" y1={y} y2={y} stroke="#eef0ec" />
        ))}
        <path d="M0 160 C 120 120, 160 70, 260 80 S 420 60, 600 14" fill="none" stroke="#2fcb63" strokeOpacity="0.35" strokeWidth="3" />
        <path d="M0 160 C 140 140, 220 110, 300 120 S 460 70, 600 50" fill="none" stroke="#c4ee8a" strokeWidth="3" />
      </svg>
      <div className="relative flex flex-wrap items-center gap-6">
        <div className="min-w-[220px] flex-1">
          <h2 className="text-2xl font-semibold tracking-tight">{title}</h2>
          <p className="mt-2 text-muted">{subtitle}</p>
        </div>
        <div className="grid w-full grid-cols-2 gap-3 sm:w-auto sm:grid-cols-4">
          {tiles.map((t) => (
            <div key={t.label} className="tile-gradient rounded-2xl px-5 py-5 text-center shadow-[0_8px_24px_-12px_rgba(47,203,99,0.45)]">
              <p className="text-2xl font-semibold tabular-nums sm:text-3xl">{t.value}</p>
              <p className="mt-1 text-sm text-ink/80">{t.label}</p>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

export function pct(n: number | null | undefined, digits = 0): string {
  if (n == null || Number.isNaN(n)) return "—";
  return `${(n * 100).toFixed(digits)}%`;
}
