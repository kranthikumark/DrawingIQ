// Thin typed client for the DrawingIQ API.
// Types mirror services/core/src/drawingiq/api/schemas.py (to be generated with openapi-typescript).

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type SheetStatus = "queued" | "processing" | "done" | "failed";
export type PageKind = "register" | "vector_text" | "vector_outlined" | "scanned" | "blank";
export type FileRole = "legend" | "drawings";

export interface ProjectSummary {
  id: string;
  name: string;
  client: string | null;
  created_at: string;
  file_count: number;
  sheet_count: number;
  sheets_by_status: Partial<Record<SheetStatus, number>>;
  pack_confirmed: boolean;
  text_status: "idle" | "building" | "decoding" | "done" | "failed";
  text_report: TextReport | null;
  legend_status: "idle" | "running" | "done" | "failed";
  legend_report: { error?: string; sheets?: number; symbols?: number; tables?: number; codes?: number } | null;
  extract_status: "idle" | "running" | "done" | "failed";
  extract_report: { error?: string; sheets?: number; templates?: number; totals?: Record<string, number> } | null;
  graph_status: "idle" | "running" | "done" | "failed";
  graph_report: GraphReport | null;
  document_status: "idle" | "running" | "done" | "failed";
  document_report: DocumentReport | null;
}

export interface DocumentReport {
  error?: string;
  sheets?: number;
  chapters?: number;
  bytes?: number;
  seconds?: number;
  graph_built?: boolean;
  generated?: string;
  accepted?: Record<string, number>;
  pending?: number;
  findings?: number;
  registers?: { bytes: number; rows: Record<string, number> };
}

export interface AIProvider {
  provider: string;
  label: string;
  kind: "openai" | "gemini" | "azure" | "anthropic";
  note: string;
  key_url: string;
  needs: string[];
  default_base_url: string | null;
  default_model: string | null;
  suggested_models: string[];
  configured: boolean;
  key_hint: string | null;
  enabled: boolean;
  is_default: boolean;
  model: string | null;
  base_url: string | null;
  options: Record<string, string>;
  status: "untested" | "ok" | "failed";
  status_detail: string | null;
  models_available: string[];
  checked_at: string | null;
}

export interface AISettings {
  providers: AIProvider[];
  default: string | null;
  policy: { allow_drawing_data: boolean };
}

export interface NodeLite {
  id: string;
  sheet_id: string | null;
  type: string;
  key: string | null;
  attrs: Record<string, unknown>;
  review_state: string;
  confidence: number;
}

export interface GraphReport {
  error?: string;
  matching?: { matched: number; pairable: number; rate: number | null; label_mismatches: number; shared: number };
  valves_on_line_number?: number;
  sheets?: number;
  connectors?: number;
  directions?: Record<string, number>;
  pairs?: number;
  unmatched?: number;
  broken?: number;
  broken_with_counterpart?: number;
  lines?: number;
  lines_on_several_sheets?: number;
  line_conflicts?: number;
  loops?: number;
  loop_status?: Record<string, number>;
  findings?: Record<string, number>;
}

export interface ConnectorRef {
  sheet_id: string;
  drawing_no: string;
  index: number;
  target: string;
  text: string;
  rect: number[];
  direction: "in" | "out" | "unknown";
  fluid: string | null;
  label: string | null;
  line_number: string | null;
  line_no: string | null;
  attached: boolean;
  reason?: string;
  counterpart?: string;
}

export interface GraphLine {
  line_no: string;
  plant: string | null;
  origin: string | null;
  origin_present: boolean | null;
  sheets: string[];
  sheet_ids: string[];
  fluid: string | null;
  size: string | null;
  material: string | null;
  temp_class: string | null;
  insulation: string | null;
  labels: number;
  conflicts: string[];
}

export interface GraphLoop {
  loop: string;
  variable: string;
  number: string;
  members: { tag: string; role: string; sheet: string | null; sheet_id: string | null }[];
  sheets: string[];
  roles: Record<string, number>;
  status: string;
}

export interface Finding {
  rule: string;
  severity: "warning" | "info";
  text: string;
  where: { drawing_no: string; sheet_id?: string; rect?: number[] }[];
}

export interface Graph {
  status: ProjectSummary["graph_status"];
  report: GraphReport | null;
  pairing: {
    pairs: { a: ConnectorRef; b: ConnectorRef; score: number; evidence: string[] }[];
    unmatched: ConnectorRef[];
    broken: ConnectorRef[];
  };
  lines: GraphLine[];
  loops: GraphLoop[];
  findings: Finding[];
}

export interface LineTrace {
  line_no: string;
  found: boolean;
  plant?: string | null;
  other_plants?: (string | null)[];
  record?: GraphLine;
  hops?: { from: string; to: string; known_direction: boolean; connectors: number }[];
  sheets_in_flow_order?: string[];
}

export interface TextReport {
  error?: string;
  sheets?: number;
  dictionary?: {
    clusters: number;
    labelled_clusters: number;
    human_labels: number;
    glyph_coverage: number;
    text_glyph_coverage: number;
  };
  totals?: Record<string, number>;
}

export interface SourceFile {
  id: string;
  role: FileRole;
  filename: string;
  size_bytes: number;
  page_count: number | null;
  created_at: string;
}

export interface Sheet {
  id: string;
  file_id: string;
  page_index: number;
  status: SheetStatus;
  error: string | null;
  kind: PageKind | null;
  drawing_no: string | null;
  title: string | null;
  series: string | null;
  unit_series: string | null;
  probe: { path_count?: number; word_count?: number; stamp_extra?: string[] } | null;
  text_stats: {
    line_numbers?: number;
    line_numbers_valid?: number;
    text_runs?: number;
    text_runs_fully_read?: number;
    geometry?: Record<string, number>;
  } | null;
  extract_stats: Record<string, number> | null;
}

export interface ItemInstrument {
  tag: string;
  letters: string;
  loop: string | null;
  location: string;
  frame: string;
  rect: number[];
  confidence: number;
  source: "glyphs" | "ocr";
}

export interface ItemValve {
  name: string;
  key: string | null;
  rect: number[];
  confidence: number;
  score: number | null;
  rotation: number | null;
  source?: "tag";
  review?: string;
  line_number?: string | null;
  tag?: { text: string; size: string | null; type: string; spec: string; extra: string | null };
}

export interface SheetItems {
  instruments: ItemInstrument[];
  valves: ItemValve[];
  fittings: { name: string; rect: number[]; confidence: number }[];
  equipment: { tag: string; prefix: string; rect: number[] }[];
  references: { drawing_no: string; text: string }[];
  valve_tags_unlinked: { text: string; rect: number[] }[];
  stats: Record<string, number>;
}

export interface LineNumberHit {
  raw: string;
  canonical: string;
  fluid: string;
  size: string;
  material: string;
  temp_class: string;
  insulation: string | null;
  insulation_mm: number | null;
  line_no: string;
  issues: string[];
  corrections: string[];
  confidence: number;
  rect: number[];
}

export interface SheetText {
  runs: { text: string; rect: number[]; orientation: string; confidence: number; unknown: number }[];
  line_numbers: LineNumberHit[];
  stats: Record<string, number>;
}

export interface Glyph {
  id: number;
  label: string | null;
  label_source: string | null;
  confidence: number;
  count: number;
  in_text: number;
  votes: Record<string, number>;
  has_image: boolean;
}

export interface GlyphList {
  stats: NonNullable<TextReport["dictionary"]>;
  total: number;
  items: Glyph[];
}

export interface CoverageRow {
  drawing_no: string;
  description: string | null;
  variant: string;
  remarks: string | null;
  present: boolean;
  sheet_ids: string[];
}

export interface Coverage {
  register_count: number;
  present: number;
  missing: CoverageRow[];
  rows: CoverageRow[];
  unregistered: Sheet[];
  unidentified: Sheet[];
  duplicates: Record<string, string[]>;
}

export interface Pack {
  pack: string;
  confirmed: boolean;
  line_number: { format: string; example: string };
  codes: Record<string, Record<string, string | null>>;
  gaps: { id: string; text: string }[];
}

export type RowStatus = "match" | "differs" | "legend_only" | "pack_only" | "no_meaning";

export interface RulebookRow {
  code: string;
  pack: string | null;
  legend: string | null;
  legend_code: string | null;
  legend_also: string[];
  status: RowStatus;
  similarity: number;
  score: number | null;
  sheet_id: string | null;
  rect: number[] | null;
  in_group: boolean;
  as_symbol: boolean;
  confirmed: boolean;
}

export interface RulebookTable {
  key: string;
  title: string;
  legend_header: string | null;
  in_pack: boolean;
  rows: RulebookRow[];
  counts: Partial<Record<RowStatus, number>>;
  confirmed: number;
}

export interface Evidence {
  code: string;
  count: number;
  sheets?: string[];
  example?: string | null;
  defined: boolean;
}

export interface Gap {
  id: string;
  text: string;
  source: "pack" | "drawings";
  table: string | null;
  answer: string | null;
  resolved: boolean;
  resolved_at: string | null;
  evidence: Evidence[];
}

export type SymbolState = "proposed" | "confirmed" | "rejected";

export interface LegendSymbol {
  id: string;
  sheet_id: string | null;
  name: string;
  legend_text: string;
  section: string | null;
  category: string | null;
  pack_name: string | null;
  bbox: number[];
  tags: string[];
  order_no: number;
  state: SymbolState;
  paths: number;
}

export interface Rulebook {
  status: ProjectSummary["legend_status"];
  report: ProjectSummary["legend_report"];
  has_pack: boolean;
  pack_name: string | null;
  pack_source: string | null;
  confirmed: boolean;
  confirmed_at: string | null;
  legend_sheets: string[];
  tables: RulebookTable[];
  groups: {
    table: string;
    name: string;
    sheet_id: string;
    rect: number[] | null;
    legend_codes: string[];
    pack_codes: string[];
    missing_on_legend: string[];
    missing_in_pack: string[];
  }[];
  gaps: Gap[];
  symbols: LegendSymbol[];
  pack_symbols: { category: string; name: string; found: boolean }[];
  categories: string[];
  summary: {
    rows?: number;
    confirmed?: number;
    by_status?: Partial<Record<RowStatus, number>>;
    gaps?: number;
    gaps_open?: number;
    symbols?: number;
    symbols_confirmed?: number;
    symbols_rejected?: number;
    pack_symbols_missing?: number;
  };
}

export interface EntryEdit {
  table: string;
  code: string;
  meaning?: string | null;
  set_meaning?: boolean;
  confirmed?: boolean;
  delete?: boolean;
}

export type ReviewState = "auto" | "needs_review" | "approved" | "corrected" | "rejected";

export interface ReviewNode {
  id: string;
  sheet_id: string | null;
  type: "Instrument" | "Valve" | "Fitting" | "Equipment" | "LineNumber" | "OffPageReference" | string;
  key: string | null;
  attrs: Record<string, unknown>;
  bbox: number[] | null;
  display_bbox?: number[];
  source: string;
  confidence: number;
  review_state: ReviewState;
}

export interface SheetReview {
  sheet: { id: string; drawing_no: string | null; title: string | null; project_id: string };
  page: { width: number; height: number };
  tiles: { width: number; height: number; tileSize: number; maxLevel: number };
  nodes: ReviewNode[];
}

export interface SheetSummary {
  counts: Record<string, number>;
  review: { accepted: number; pending: number; rejected: number; pending_by_type: Record<string, number> };
  line_numbers: { line_no: string; fluid: string; size: string; material: string; temp_class: string }[];
  instruments: { tag: string; description: string; location: string }[];
  instruments_by_variable: Record<string, number>;
  valves: { size: string | null; spec: string | null; type: string; count: number }[];
  equipment: string[];
  references: string[];
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  // the session cookie rides along; the API answers 401 when there is none
  const res = await fetch(`${API_URL}${path}`, { ...init, credentials: "include" });
  if (res.status === 401 && !path.startsWith("/auth/") && typeof window !== "undefined") {
    const here = window.location.pathname + window.location.search;
    if (!window.location.pathname.startsWith("/login")) window.location.href = `/login?next=${encodeURIComponent(here)}`;
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {}
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return res.json() as Promise<T>;
}

function json<T = { ok: boolean }>(path: string, method: string, body: unknown): Promise<T> {
  return request<T>(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}

export const api = {
  login: (email: string, password: string) => json<{ email: string }>("/auth/login", "POST", { email, password }),
  logout: () => json<{ ok: boolean }>("/auth/logout", "POST", {}),
  me: () => request<{ email: string | null; auth_required: boolean }>("/auth/me"),
  projects: () => request<ProjectSummary[]>("/projects"),
  project: (id: string) => request<ProjectSummary>(`/projects/${id}`),
  createProject: (body: { name: string; client?: string }) =>
    request<ProjectSummary>("/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  files: (id: string) => request<SourceFile[]>(`/projects/${id}/files`),
  sheets: (id: string) => request<Sheet[]>(`/projects/${id}/sheets`),
  coverage: (id: string) => request<Coverage>(`/projects/${id}/coverage`),
  pack: (id: string) => request<Pack>(`/projects/${id}/pack`),
  upload: (id: string, file: File, role: FileRole) => {
    const form = new FormData();
    form.append("file", file);
    form.append("role", role);
    return request<SourceFile>(`/projects/${id}/files`, { method: "POST", body: form });
  },
  runTextLayer: (id: string, rebuild: boolean) =>
    request<ProjectSummary>(`/projects/${id}/text-layer`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rebuild }),
    }),
  sheetText: (sheetId: string) => request<SheetText>(`/sheets/${sheetId}/text`),
  glyphs: (id: string, status: string) => request<GlyphList>(`/projects/${id}/glyphs?status=${status}&limit=120`),
  labelGlyph: (id: string, glyphId: number, body: { label?: string | null; ignore?: boolean }) =>
    request<Glyph>(`/projects/${id}/glyphs/${glyphId}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  runExtract: (id: string) => request<ProjectSummary>(`/projects/${id}/extract`, { method: "POST" }),
  sheetItems: (sheetId: string) => request<SheetItems>(`/sheets/${sheetId}/items`),
  runDocument: (id: string) => request<ProjectSummary>(`/projects/${id}/document`, { method: "POST" }),
  projectDocument: (id: string) => `${API_URL}/projects/${id}/document.docx`,
  projectRegisters: (id: string) => `${API_URL}/projects/${id}/registers.xlsx`,
  aiSettings: () => request<AISettings>("/settings/ai"),
  saveAIProvider: (
    provider: string,
    body: { api_key?: string; clear_key?: boolean; model?: string; base_url?: string; options?: Record<string, string>; enabled?: boolean },
  ) => json<AISettings>(`/settings/ai/providers/${provider}`, "PUT", body),
  testAIProvider: (provider: string) => json<AISettings>(`/settings/ai/providers/${provider}/test`, "POST", {}),
  setAIDefault: (provider: string | null) => json<AISettings>("/settings/ai/default", "PUT", { provider }),
  setAIPolicy: (allow_drawing_data: boolean) => json<AISettings>("/settings/ai/policy", "PUT", { allow_drawing_data }),
  tryAI: (prompt: string, provider?: string) =>
    json<{ provider: string; label: string; model: string | null; answer: string }>("/settings/ai/try", "POST", { prompt, provider }),
  nodes: (id: string, type?: string, reviewState?: string) =>
    request<NodeLite[]>(
      `/projects/${id}/nodes?limit=5000${type ? `&type=${type}` : ""}${reviewState ? `&review_state=${reviewState}` : ""}`,
    ),
  runGraph: (id: string) => request<ProjectSummary>(`/projects/${id}/graph`, { method: "POST" }),
  graph: (id: string) => request<Graph>(`/projects/${id}/graph`),
  traceLine: (id: string, lineNo: string, plant?: string) =>
    request<LineTrace>(
      `/projects/${id}/lines/${encodeURIComponent(lineNo)}/trace${plant ? `?plant=${encodeURIComponent(plant)}` : ""}`,
    ),
  sheetOverlay: (sheetId: string, dpi = 110) => `${API_URL}/sheets/${sheetId}/overlay?dpi=${dpi}`,
  sheetReview: (sheetId: string) => request<SheetReview>(`/sheets/${sheetId}/review`),
  sheetSummary: (sheetId: string) => request<SheetSummary>(`/sheets/${sheetId}/summary`),
  reviewNode: (nodeId: string, body: { action: string; key?: string | null; attrs?: Record<string, unknown> }) =>
    json<ReviewNode>(`/nodes/${nodeId}/review`, "POST", body),
  reviewBulk: (ids: string[], action: "accept" | "reject") =>
    json<{ reviewed: number }>(`/nodes/review-bulk`, "POST", { ids, action }),
  sheetDocument: (sheetId: string) => `${API_URL}/sheets/${sheetId}/document.docx`,
  sheetTile: (sheetId: string, level: number, x: number, y: number) =>
    `${API_URL}/sheets/${sheetId}/tiles/${level}/${x}/${y}.png`,
  viewerImage: (sheetId: string, dpi = 200) => `${API_URL}/sheets/${sheetId}/image?dpi=${dpi}&bold=true`,
  rulebook: (id: string) => request<Rulebook>(`/projects/${id}/rulebook`),
  runLegend: (id: string) => request<ProjectSummary>(`/projects/${id}/legend`, { method: "POST" }),
  putEntry: (id: string, body: EntryEdit) => json(`/projects/${id}/rulebook/entry`, "PUT", body),
  addTable: (id: string, key: string) => json(`/projects/${id}/rulebook/tables`, "POST", { key }),
  putGap: (id: string, gapId: string, body: { answer: string | null; resolved: boolean }) =>
    json(`/projects/${id}/rulebook/gaps/${encodeURIComponent(gapId)}`, "PUT", body),
  confirmPack: (id: string, confirmed: boolean) => json(`/projects/${id}/rulebook/confirm`, "POST", { confirmed }),
  putSymbol: (id: string, symbolId: string, body: { name?: string; category?: string; state?: SymbolState }) =>
    json<LegendSymbol>(`/projects/${id}/symbols/${symbolId}`, "PUT", body),
  symbolImage: (id: string, symbolId: string) => `${API_URL}/projects/${id}/symbols/${symbolId}/image`,
  sheetCrop: (sheetId: string, rect: number[], pad = 1.5, maxPx = 700) =>
    `${API_URL}/sheets/${sheetId}/crop?rect=${rect.map((v) => v.toFixed(1)).join(",")}&pad=${pad}&max_px=${maxPx}`,
  glyphImage: (id: string, glyphId: number) => `${API_URL}/projects/${id}/glyphs/${glyphId}/image`,
  // Thin CAD strokes vanish below ~50 dpi, so thumbnails use 60.
  sheetImage: (sheetId: string, dpi = 60) => `${API_URL}/sheets/${sheetId}/image?dpi=${dpi}`,
};
