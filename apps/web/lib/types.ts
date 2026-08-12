export type Evidence = {
  id: string;
  type: "paper" | "code" | "user";
  source: string;
  path?: string | null;
  symbol?: string | null;
  line_start?: number | null;
  line_end?: number | null;
  page?: number | null;
  section?: string | null;
  quote?: string | null;
  confidence: number;
};

export type FigureNode = {
  id: string;
  label: string;
  role: string;
  description?: string | null;
  evidence_ids: string[];
  position?: { x: number; y: number } | null;
  size?: { width: number; height: number };
  metadata: { code_symbols?: string[]; rule?: string; [key: string]: unknown };
};

export type FigureEdge = {
  id: string;
  source: string;
  target: string;
  label?: string | null;
  role?: string;
  evidence_ids?: string[];
};

export type FigureDocument = {
  id: string;
  title: string;
  figure_type: string;
  nodes: FigureNode[];
  edges: FigureEdge[];
  evidence: Evidence[];
  groups: Array<{ id: string; label: string; description?: string | null }>;
  metadata: {
    planning_source?: string;
    planning_fallback_reason?: string;
    planning_rationale?: string;
    sketch_guidance_applied?: boolean;
    inconsistencies?: Inconsistency[];
    semantic_alignments?: unknown[];
    [key: string]: unknown;
  };
  canvas?: { width: number; height: number; [key: string]: unknown };
};

export type Inconsistency = {
  severity: "info" | "warning" | "error";
  paper_evidence_ids: string[];
  code_evidence_ids: string[];
  message: string;
  suggestion?: string | null;
};

export type Project = {
  id: string;
  name: string;
  repository_path?: string | null;
  paper_path?: string | null;
  sketch_path?: string | null;
  reference_path?: string | null;
  created_at: string;
  updated_at: string;
};

export type Figure = {
  id: string;
  project_id: string;
  title: string;
  current_version: number;
  document: FigureDocument;
  validation: ValidationReport;
  created_at: string;
  updated_at: string;
};

export type FigureSummary = Omit<Figure, "document" | "validation">;

export type VersionSummary = {
  figure_id: string;
  version: number;
  source: string;
  instruction?: string | null;
  created_at: string;
};

export type Version = VersionSummary & {
  document: FigureDocument;
  validation: ValidationReport;
  provider_audit?: ProviderAudit | null;
};

export type Job = {
  id: string;
  project_id?: string | null;
  figure_id?: string | null;
  kind: string;
  status: string;
  error?: string | null;
  result?: { figure_id?: string; version?: number; planning_source?: string; fallback_reason?: string | null; [key: string]: unknown } | null;
};

export type ValidationReport = {
  valid: boolean;
  errors: number;
  warnings: number;
  issues: Array<{ code: string; message: string; severity: string; node_ids: string[] }>;
};

export type ProviderAudit = {
  provider: string;
  api_mode?: string | null;
  model_requested: string;
  model_returned?: string | null;
  duration_ms: number;
  input_tokens?: number | null;
  output_tokens?: number | null;
  total_tokens?: number | null;
};

export type PresetCatalog = {
  templates: Array<{ id: string; name: string; direction: string }>;
  themes: Array<{ id: string; name: string; swatches: string[] }>;
};
