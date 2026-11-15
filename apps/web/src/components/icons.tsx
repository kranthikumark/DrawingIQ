// Small line icons (24px grid, 1.6 stroke), drawn here so the app needs no icon package.

type P = { className?: string };

function Svg({ className = "h-5 w-5", children }: P & { children: React.ReactNode }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.6} strokeLinecap="round"
      strokeLinejoin="round" className={className} aria-hidden="true">
      {children}
    </svg>
  );
}

export const Icon = {
  search: (p: P) => <Svg {...p}><circle cx="11" cy="11" r="6.5" /><path d="m20 20-4.2-4.2" /></Svg>,
  home: (p: P) => <Svg {...p}><path d="M4 10.5 12 4l8 6.5V20a1 1 0 0 1-1 1h-4.5v-6h-5v6H5a1 1 0 0 1-1-1z" /></Svg>,
  sheets: (p: P) => (
    <Svg {...p}><path d="M6 3h8l4 4v13a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z" /><path d="M14 3v4h4M8.5 12h7M8.5 15.5h7M8.5 8.5h3" /></Svg>
  ),
  review: (p: P) => (
    <Svg {...p}><path d="M4 5h16M4 12h9M4 19h9" /><path d="m15.5 17.5 2 2 4-4.5" /></Svg>
  ),
  network: (p: P) => (
    <Svg {...p}><circle cx="5.5" cy="12" r="2.2" /><circle cx="18.5" cy="5.5" r="2.2" /><circle cx="18.5" cy="18.5" r="2.2" /><path d="M7.6 11 16.4 6.6M7.6 13l8.8 4.4" /></Svg>
  ),
  rulebook: (p: P) => (
    <Svg {...p}><path d="M5 4.5A1.5 1.5 0 0 1 6.5 3H19v15H6.5A1.5 1.5 0 0 0 5 19.5z" /><path d="M5 19.5A1.5 1.5 0 0 0 6.5 21H19v-3M9 7.5h6M9 10.5h4" /></Svg>
  ),
  glyphs: (p: P) => <Svg {...p}><path d="M5 19 10 5l5 14M7 14h6M16 9h4M18 7v6" /></Svg>,
  coverage: (p: P) => (
    <Svg {...p}><rect x="4" y="4" width="16" height="16" rx="2" /><path d="M4 9.5h16M9.5 4v16" /><path d="m12.5 14.5 1.5 1.5 3-3.2" /></Svg>
  ),
  document: (p: P) => (
    <Svg {...p}><path d="M7 3h7l5 5v12a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z" /><path d="M14 3v5h5M12 11v6M9.5 14.5 12 17l2.5-2.5" /></Svg>
  ),
  bell: (p: P) => (
    <Svg {...p}><path d="M6 16V11a6 6 0 1 1 12 0v5l1.5 2h-15z" /><path d="M10 20.5a2 2 0 0 0 4 0" /></Svg>
  ),
  help: (p: P) => (
    <Svg {...p}><circle cx="12" cy="12" r="9" /><path d="M9.6 9.3a2.5 2.5 0 0 1 4.8.9c0 1.7-2.4 2.1-2.4 3.6M12 17.2v.1" /></Svg>
  ),
  chevron: (p: P) => <Svg {...p}><path d="m9.5 6 6 6-6 6" /></Svg>,
  plus: (p: P) => <Svg {...p}><path d="M12 5v14M5 12h14" /></Svg>,
  upload: (p: P) => <Svg {...p}><path d="M12 16V4M7.5 8.5 12 4l4.5 4.5M5 16v3a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-3" /></Svg>,
  spark: (p: P) => <Svg {...p}><path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6" /></Svg>,
  close: (p: P) => <Svg {...p}><path d="M6 6l12 12M18 6 6 18" /></Svg>,
  table: (p: P) => (
    <Svg {...p}><rect x="4" y="5" width="16" height="14" rx="1.5" /><path d="M4 10h16M4 14.5h16M10 10v9" /></Svg>
  ),
  settings: (p: P) => (
    <Svg {...p}><circle cx="12" cy="12" r="3" /><path d="M12 2.8v2.4M12 18.8v2.4M2.8 12h2.4M18.8 12h2.4M5.5 5.5l1.7 1.7M16.8 16.8l1.7 1.7M5.5 18.5l1.7-1.7M16.8 7.2l1.7-1.7" /><circle cx="12" cy="12" r="6.6" /></Svg>
  ),
  key: (p: P) => <Svg {...p}><circle cx="8" cy="15" r="4" /><path d="m11 12 8.5-8.5M16 7l2.5 2.5M14 9l2 2" /></Svg>,
  external: (p: P) => <Svg {...p}><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5" /></Svg>,
  signout: (p: P) => <Svg {...p}><path d="M14 4h4a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-4M10 16l-4-4 4-4M6 12h10" /></Svg>,
  collapse: (p: P) => <Svg {...p}><rect x="4" y="4" width="16" height="16" rx="2.5" /><path d="M9.5 4v16M15.5 10l-2 2 2 2" /></Svg>,
  expand: (p: P) => <Svg {...p}><rect x="4" y="4" width="16" height="16" rx="2.5" /><path d="M9.5 4v16M13.5 10l2 2-2 2" /></Svg>,
};

export type IconName = keyof typeof Icon;
