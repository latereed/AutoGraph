import type { Figure, FigureDocument, FigureSummary, Job, PresetCatalog, Project, Version, VersionSummary } from "./types";

export const API_BASE = process.env.NEXT_PUBLIC_AUTOGRAF_API_URL ?? "http://127.0.0.1:8000";

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, options);
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new Error(payload?.error?.message ?? `Request failed (${response.status})`);
  }
  return response.json() as Promise<T>;
}

export const api = {
  listProjects: () => request<Project[]>("/projects"),
  createProject: (name: string) => request<Project>("/projects", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }),
  }),
  uploadRepository: (projectId: string, file: File) => {
    const body = new FormData();
    body.append("file", file);
    return request<Project>(`/projects/${projectId}/repositories`, { method: "POST", body });
  },
  uploadPaper: (projectId: string, file: File) => {
    const body = new FormData();
    body.append("file", file);
    return request<Project>(`/projects/${projectId}/paper`, { method: "POST", body });
  },
  uploadSketch: (projectId: string, file: File) => {
    const body = new FormData();
    body.append("file", file);
    return request<Project>(`/projects/${projectId}/sketch`, { method: "POST", body });
  },
  uploadReferences: (projectId: string, file: File) => {
    const body = new FormData();
    body.append("file", file);
    return request<Project>(`/projects/${projectId}/references`, { method: "POST", body });
  },
  listPresets: () => request<PresetCatalog>("/presets"),
  generate: (projectId: string, payload: {
    template_id: string; theme_id: string; planning_mode: "rules" | "ai" | "auto";
    target_figure_type?: string; model?: string; api_mode?: "responses" | "chat" | "json";
    visual_mode?: "deterministic" | "ai_sketch"; visual_model?: string; vision_model?: string;
    drawer_mode?: "deterministic" | "ai_html"; drawer_model?: string;
    drawer_api_mode?: "responses" | "chat" | "json";
  }) =>
    request<Job>(`/projects/${projectId}/generate`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    }),
  getJob: (jobId: string) => request<Job>(`/jobs/${jobId}`),
  listFigures: (projectId: string) => request<FigureSummary[]>(`/projects/${projectId}/figures`),
  getFigure: (figureId: string) => request<Figure>(`/figures/${figureId}`),
  listVersions: (figureId: string) => request<VersionSummary[]>(`/figures/${figureId}/versions`),
  getVersion: (figureId: string, version: number) => request<Version>(`/figures/${figureId}/versions/${version}`),
  restoreVersion: (figureId: string, version: number) => request<Version>(
    `/figures/${figureId}/versions/${version}/restore`, { method: "POST" },
  ),
  refine: (figureId: string, payload: {
    instruction: string; model?: string; api_mode?: "responses" | "chat" | "json"; use_sketch?: boolean;
  }) => request<Job>(`/figures/${figureId}/refine`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
  }),
  manualEdit: (figureId: string, document: FigureDocument, instruction?: string) => request<Version>(
    `/figures/${figureId}/manual-edit`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ document, instruction }),
    },
  ),
  manualHtmlEdit: (figureId: string, html: string, instruction?: string) => request<Version>(
    `/figures/${figureId}/manual-html-edit`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ html, instruction }),
    },
  ),
  artifactUrl: (figureId: string, format: "svg" | "drawio" | "json" | "paper-map" | "repository-map" | "code-context" | "visual-design" | "visual-prompt" | "reference-search" | "visual-sketch" | "sketch-layout" | "html", version?: number) =>
    `${API_BASE}/figures/${figureId}/artifacts/${format}${version ? `?version=${version}` : ""}`,
  fetchSvg: async (figureId: string, version?: number) => {
    const response = await fetch(api.artifactUrl(figureId, "svg", version));
    if (!response.ok) throw new Error("Unable to load SVG preview");
    return response.text();
  },
  fetchHtml: async (figureId: string, version?: number) => {
    const response = await fetch(api.artifactUrl(figureId, "html", version));
    if (!response.ok) throw new Error("Unable to load HTML preview");
    return response.text();
  },
};

export async function waitForJob(jobId: string, onStatus?: (job: Job) => void): Promise<Job> {
  const deadline = Date.now() + 900_000;
  while (Date.now() < deadline) {
    const job = await api.getJob(jobId);
    onStatus?.(job);
    if (job.status === "completed") return job;
    if (job.status === "failed") throw new Error(job.error ?? "Job failed");
    await new Promise((resolve) => setTimeout(resolve, 600));
  }
  const latest = await api.getJob(jobId);
  onStatus?.(latest);
  if (latest.status === "completed") return latest;
  if (latest.status === "failed") throw new Error(latest.error ?? "Job failed");
  throw new Error("Stopped waiting after 15 minutes; the backend job may still be running. Refresh the project to load it when complete.");
}
