"use client";

import {
  AlertCircle, AlertTriangle, ArrowLeft, BrainCircuit, CheckCircle2, ChevronDown, Code2, Download,
  FileArchive, FileJson, FileText, GitBranch, History, Image, LoaderCircle, Maximize2,
  Minus, Palette, PanelsTopLeft, Plus, PlusCircle, RefreshCw, RotateCcw, Save, Send, Trash2, Upload, Waypoints,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { api, waitForJob } from "@/lib/api";
import type {
  Evidence, Figure, FigureDocument, FigureNode, FigureSummary, Job,
  PresetCatalog, Project, Version, VersionSummary,
} from "@/lib/types";

type InspectorTab = "evidence" | "issues" | "versions" | "changes";

export function Workbench() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectId, setProjectId] = useState("");
  const [figures, setFigures] = useState<FigureSummary[]>([]);
  const [figure, setFigure] = useState<Figure | null>(null);
  const [versions, setVersions] = useState<VersionSummary[]>([]);
  const [versionDocs, setVersionDocs] = useState<Record<number, Version>>({});
  const [viewedVersion, setViewedVersion] = useState<number | null>(null);
  const [svg, setSvg] = useState("");
  const [htmlPreview, setHtmlPreview] = useState("");
  const [htmlCanvasSize, setHtmlCanvasSize] = useState({ width: 1600, height: 900 });
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>("evidence");
  const [projectName, setProjectName] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [paperFile, setPaperFile] = useState<File | null>(null);
  const [sketchFile, setSketchFile] = useState<File | null>(null);
  const [referenceFile, setReferenceFile] = useState<File | null>(null);
  const [planningMode, setPlanningMode] = useState<"rules" | "ai" | "auto">("ai");
  const [targetFigureType, setTargetFigureType] = useState("");
  const [templateId, setTemplateId] = useState("auto");
  const [themeId, setThemeId] = useState("auto");
  const [visualMode, setVisualMode] = useState<"deterministic" | "ai_sketch">("ai_sketch");
  const [visualModel, setVisualModel] = useState("gpt-image-2");
  const [drawerMode, setDrawerMode] = useState<"deterministic" | "ai_html">("ai_html");
  const [drawerModel, setDrawerModel] = useState("gpt-5.6-sol");
  const [drawerApiMode, setDrawerApiMode] = useState<"responses" | "chat" | "json">("json");
  const [plannerModel, setPlannerModel] = useState("");
  const [plannerApiMode, setPlannerApiMode] = useState<"responses" | "chat" | "json" | "">("");
  const [presets, setPresets] = useState<PresetCatalog>({ templates: [], themes: [] });
  const [instruction, setInstruction] = useState("");
  const [useSketchForRefinement, setUseSketchForRefinement] = useState(false);
  const [model, setModel] = useState("");
  const [apiMode, setApiMode] = useState<"responses" | "chat" | "json" | "">("");
  const [zoom, setZoom] = useState(0.72);
  const [busy, setBusy] = useState(false);
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState("");
  const [editMode, setEditMode] = useState(false);
  const [draftDocument, setDraftDocument] = useState<FigureDocument | null>(null);
  const [editHistory, setEditHistory] = useState<FigureDocument[]>([]);
  const [draggingNode, setDraggingNode] = useState<string | null>(null);
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null);
  const [connectingFrom, setConnectingFrom] = useState<string | null>(null);
  const [editableHtml, setEditableHtml] = useState("");
  const [htmlEditHistory, setHtmlEditHistory] = useState<string[]>([]);
  const [htmlSelectedId, setHtmlSelectedId] = useState<string | null>(null);
  const htmlFrameRef = useRef<HTMLIFrameElement>(null);

  const selectedProject = projects.find((item) => item.id === projectId) ?? null;
  const currentVersion = figure?.current_version ?? null;
  const displayVersion = viewedVersion ?? currentVersion;
  const displayDocument = useMemo(() => {
    if (!figure || displayVersion == null) return null;
    return displayVersion === figure.current_version
      ? figure.document
      : versionDocs[displayVersion]?.document ?? null;
  }, [displayVersion, figure, versionDocs]);
  useEffect(() => {
    if (!editMode) setDraftDocument(displayDocument ? structuredClone(displayDocument) : null);
  }, [displayDocument, editMode]);
  useEffect(() => {
    setHtmlCanvasSize({
      width: displayDocument?.canvas?.width ?? 1600,
      height: displayDocument?.canvas?.height ?? 900,
    });
  }, [displayDocument, htmlPreview]);
  const hasKnowledgeMaps = Boolean(displayDocument?.metadata.repository_map);
  const canDirectEditHtml = htmlPreview.includes("data-component-id");
  const htmlEditMode = editMode && canDirectEditHtml;

  const loadProjects = useCallback(async () => {
    const items = await api.listProjects();
    setProjects(items);
    return items;
  }, []);

  const loadProject = useCallback(async (id: string) => {
    setProjectId(id);
    setFigure(null);
    setVersions([]);
    setViewedVersion(null);
    const items = await api.listFigures(id);
    setFigures(items);
    if (items[0]) {
      const [nextFigure, nextVersions] = await Promise.all([
        api.getFigure(items[0].id), api.listVersions(items[0].id),
      ]);
      setFigure(nextFigure);
      setVersions(nextVersions);
      setViewedVersion(nextFigure.current_version);
    }
  }, []);

  useEffect(() => {
    loadProjects()
      .then((items) => items[0] && loadProject(items[0].id))
      .catch((reason) => setError(reason.message));
  }, [loadProject, loadProjects]);

  useEffect(() => {
    api.listPresets().then(setPresets).catch((reason) => setError(reason.message));
  }, []);

  useEffect(() => {
    if (!figure || displayVersion == null) {
      setSvg("");
      setHtmlPreview("");
      return;
    }
    Promise.all([api.fetchSvg(figure.id, displayVersion), api.fetchHtml(figure.id, displayVersion)])
      .then(([nextSvg, nextHtml]) => { setSvg(nextSvg); setHtmlPreview(nextHtml); })
      .catch((reason) => setError(reason.message));
  }, [displayVersion, figure]);

  async function selectFigure(id: string) {
    setError("");
    const [nextFigure, nextVersions] = await Promise.all([
      api.getFigure(id), api.listVersions(id),
    ]);
    setFigure(nextFigure);
    setVersions(nextVersions);
    setVersionDocs({});
    setViewedVersion(nextFigure.current_version);
    setSelectedNodeId(null);
  }

  async function createProject() {
    if (!projectName.trim()) return;
    setBusy(true);
    setError("");
    try {
      const created = await api.createProject(projectName.trim());
      setProjectName("");
      await loadProjects();
      await loadProject(created.id);
    } catch (reason) {
      setError(message(reason));
    } finally {
      setBusy(false);
    }
  }

  async function uploadAndGenerate() {
    if (!projectId || (!selectedProject?.repository_path && !file)) return;
    setBusy(true);
    setError("");
    try {
      if (file) await api.uploadRepository(projectId, file);
      if (paperFile) await api.uploadPaper(projectId, paperFile);
      if (sketchFile) await api.uploadSketch(projectId, sketchFile);
      if (referenceFile) await api.uploadReferences(projectId, referenceFile);
      const queued = await api.generate(projectId, {
        template_id: templateId, theme_id: themeId, planning_mode: planningMode,
        ...(targetFigureType ? { target_figure_type: targetFigureType } : {}),
        ...(plannerModel ? { model: plannerModel } : {}),
        ...(plannerApiMode ? { api_mode: plannerApiMode } : {}),
        visual_mode: visualMode,
        ...(visualModel ? { visual_model: visualModel } : {}),
        drawer_mode: drawerMode,
        ...(drawerMode === "ai_html" && drawerModel ? { drawer_model: drawerModel } : {}),
        ...(drawerMode === "ai_html" ? { drawer_api_mode: drawerApiMode } : {}),
      });
      setJob(queued);
      const completed = await waitForJob(queued.id, setJob);
      await loadProjects();
      await loadProject(projectId);
      if (completed.result?.figure_id) await selectFigure(completed.result.figure_id);
      setFile(null);
      setPaperFile(null);
      setSketchFile(null);
      setReferenceFile(null);
    } catch (reason) {
      const detail = message(reason);
      setError(detail.startsWith("Stopped waiting")
        ? detail
        : `Generation failed; the canvas still shows the previous figure. ${detail}`);
    } finally {
      setBusy(false);
    }
  }

  async function refine() {
    if (!figure || !instruction.trim()) return;
    setBusy(true);
    setError("");
    try {
      const queued = await api.refine(figure.id, {
        instruction: instruction.trim(),
        ...(model ? { model } : {}),
        ...(apiMode ? { api_mode: apiMode } : {}),
        ...(useSketchForRefinement ? { use_sketch: true } : {}),
      });
      setJob(queued);
      await waitForJob(queued.id, setJob);
      setInstruction("");
      await selectFigure(figure.id);
      const refreshed = await api.listFigures(projectId);
      setFigures(refreshed);
    } catch (reason) {
      setError(message(reason));
    } finally {
      setBusy(false);
    }
  }

  async function selectVersion(version: number) {
    if (!figure) return;
    setViewedVersion(version);
    setSelectedNodeId(null);
    if (version !== figure.current_version && !versionDocs[version]) {
      const item = await api.getVersion(figure.id, version);
      setVersionDocs((current) => ({ ...current, [version]: item }));
    }
  }

  async function restoreVersion(version: number) {
    if (!figure) return;
    setBusy(true);
    setError("");
    try {
      await api.restoreVersion(figure.id, version);
      await selectFigure(figure.id);
    } catch (reason) {
      setError(message(reason));
    } finally {
      setBusy(false);
    }
  }

  function handleSvgClick(event: React.MouseEvent<HTMLDivElement>) {
    const target = event.target as Element;
    const node = target.closest?.('[id^="node-"]');
    if (!node) return;
    setSelectedNodeId(node.id.slice(5));
    setInspectorTab("evidence");
  }

  function updateDraft(mutator: (next: FigureDocument) => void) {
    if (!draftDocument) return;
    const next = structuredClone(draftDocument);
    setEditHistory((items) => [...items.slice(-19), draftDocument]);
    mutator(next);
    setDraftDocument(next);
  }

  function beginEdit() {
    if (!figure || displayVersion !== figure.current_version || !displayDocument) return;
    if (canDirectEditHtml) {
      setEditableHtml(htmlPreview);
      setHtmlEditHistory([]);
      setHtmlSelectedId(null);
      setEditMode(true);
      return;
    }
    const next = structuredClone(displayDocument);
    next.nodes.forEach((node, index) => { node.position ??= { x: 60 + (index % 4) * 250, y: 70 + Math.floor(index / 4) * 130 }; node.size ??= { width: 180, height: 72 }; });
    setDraftDocument(next);
    setEditHistory([]);
    setEditMode(true);
  }

  function undoEdit() {
    if (htmlEditMode) {
      const previous = htmlEditHistory.at(-1);
      if (!previous) return;
      setEditableHtml(previous);
      setHtmlEditHistory((items) => items.slice(0, -1));
      setHtmlSelectedId(null);
      return;
    }
    const previous = editHistory.at(-1);
    if (!previous) return;
    setDraftDocument(previous);
    setEditHistory((items) => items.slice(0, -1));
  }

  function removeNode(nodeId: string) {
    updateDraft((next) => {
      next.nodes = next.nodes.filter((node) => node.id !== nodeId);
      next.edges = next.edges.filter((edge) => edge.source !== nodeId && edge.target !== nodeId);
    });
    setSelectedNodeId(null);
  }

  function addNode() {
    if (!draftDocument) return;
    const id = `manual-${Date.now()}`;
    updateDraft((next) => {
      const evidenceId = `user-${Date.now()}`;
      next.evidence.push({ id: evidenceId, type: "user", source: "Manual canvas edit", confidence: 1 });
      next.nodes.push({ id, label: "New component", role: "process", description: "Manual component", evidence_ids: [evidenceId], position: { x: 120, y: 120 }, size: { width: 180, height: 72 }, metadata: { origin: "user", style_fill: "#ffffff" } });
    });
    setSelectedNodeId(id);
  }

  function selectEditableNode(nodeId: string) {
    if (connectingFrom && connectingFrom !== nodeId) {
      updateDraft((next) => next.edges.push({ id: `manual-edge-${Date.now()}`, source: connectingFrom, target: nodeId, role: "data_flow", evidence_ids: [] }));
      setConnectingFrom(null);
    }
    setSelectedNodeId(nodeId); setSelectedEdgeId(null);
  }

  function removeSelectedEdge() {
    if (!selectedEdgeId) return;
    updateDraft((next) => { next.edges = next.edges.filter((edge) => edge.id !== selectedEdgeId); });
    setSelectedEdgeId(null);
  }

  async function saveEdit() {
    if (!figure || (!htmlEditMode && !draftDocument)) return;
    setBusy(true); setError("");
    try {
      if (htmlEditMode) {
        const current = htmlFrameRef.current?.contentDocument;
        if (!current) throw new Error("The editable HTML canvas is not ready");
        await api.manualHtmlEdit(figure.id, snapshotEditorHtml(current), "Direct visual HTML edit");
      } else if (draftDocument) {
        await api.manualEdit(figure.id, draftDocument, "Manual canvas edit");
      }
      setEditMode(false); setEditHistory([]); setHtmlEditHistory([]); await selectFigure(figure.id);
    } catch (reason) { setError(message(reason)); } finally { setBusy(false); }
  }

  function setupHtmlEditor(frame: HTMLIFrameElement) {
    const doc = frame.contentDocument;
    if (!doc?.body || doc.querySelector("style[data-autograf-editor]")) return;
    const editorStyle = doc.createElement("style");
    editorStyle.dataset.autografEditor = "true";
    editorStyle.textContent = `
      [data-component-id]{cursor:move}
      [data-autograf-selected="true"]{outline:3px solid #0f6fec!important;outline-offset:3px;resize:both;overflow:auto}
      [contenteditable="true"]{cursor:text;outline:2px solid #f59e0b!important}
    `;
    doc.head.appendChild(editorStyle);
    const clearSelection = () => doc.querySelectorAll("[data-autograf-selected]").forEach((item) => item.removeAttribute("data-autograf-selected"));
    const select = (element: HTMLElement | null) => {
      clearSelection();
      if (!element) { setHtmlSelectedId(null); return; }
      element.dataset.autografSelected = "true";
      setHtmlSelectedId(element.dataset.componentId ?? null);
    };
    doc.addEventListener("pointerdown", (event) => {
      const element = (event.target as Element | null)?.closest?.<HTMLElement>("[data-component-id]") ?? null;
      select(element);
      if (!element || event.button !== 0) return;
      const bounds = element.getBoundingClientRect();
      if (bounds.right - event.clientX < 18 && bounds.bottom - event.clientY < 18) return;
      const before = snapshotEditorHtml(doc);
      const startX = event.clientX, startY = event.clientY;
      const baseX = Number(element.dataset.autografX ?? 0);
      const baseY = Number(element.dataset.autografY ?? 0);
      const move = (moveEvent: PointerEvent) => {
        const x = baseX + moveEvent.clientX - startX;
        const y = baseY + moveEvent.clientY - startY;
        element.dataset.autografX = String(x);
        element.dataset.autografY = String(y);
        element.style.translate = `${x}px ${y}px`;
      };
      const up = () => {
        doc.removeEventListener("pointermove", move);
        doc.removeEventListener("pointerup", up);
        if (element.dataset.autografX !== String(baseX) || element.dataset.autografY !== String(baseY)) {
          setHtmlEditHistory((items) => [...items.slice(-19), before]);
        }
      };
      doc.addEventListener("pointermove", move);
      doc.addEventListener("pointerup", up);
      event.preventDefault();
    });
    doc.addEventListener("dblclick", (event) => {
      const element = (event.target as Element | null)?.closest?.<HTMLElement>("[data-component-id]");
      if (!element) return;
      setHtmlEditHistory((items) => [...items.slice(-19), snapshotEditorHtml(doc)]);
      element.contentEditable = "true";
      element.focus();
      element.addEventListener("blur", () => element.removeAttribute("contenteditable"), { once: true });
      event.preventDefault();
    });
  }

  function addHtmlElement() {
    const doc = htmlFrameRef.current?.contentDocument;
    if (!doc) return;
    setHtmlEditHistory((items) => [...items.slice(-19), snapshotEditorHtml(doc)]);
    const host = doc.querySelector<HTMLElement>("main.figure, main, .figure") ?? doc.body;
    const element = doc.createElement("div");
    element.dataset.componentId = `manual-${Date.now()}`;
    element.textContent = "New component";
    element.style.cssText = "position:absolute;left:80px;top:80px;min-width:140px;min-height:56px;padding:14px;background:#fff;border:1px solid #64748b;display:grid;place-items:center;z-index:20";
    host.appendChild(element);
    element.dataset.autografSelected = "true";
    setHtmlSelectedId(element.dataset.componentId);
  }

  function removeHtmlElement() {
    const doc = htmlFrameRef.current?.contentDocument;
    if (!doc || !htmlSelectedId) return;
    const element = Array.from(doc.querySelectorAll<HTMLElement>("[data-component-id]")).find(
      (item) => item.dataset.componentId === htmlSelectedId,
    );
    if (!element) return;
    setHtmlEditHistory((items) => [...items.slice(-19), snapshotEditorHtml(doc)]);
    element.remove();
    setHtmlSelectedId(null);
  }

  function dragNode(event: React.PointerEvent<HTMLDivElement>, nodeId: string) {
    if (!draftDocument) return;
    const canvas = event.currentTarget.closest(".canvas-viewport") as HTMLElement | null;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const scale = zoom * (rect.width / (draftDocument.canvas?.width ?? 1200));
    const node = draftDocument.nodes.find((item) => item.id === nodeId);
    if (!node) return;
    const start = { x: event.clientX, y: event.clientY, nx: node.position?.x ?? 0, ny: node.position?.y ?? 0 };
    setEditHistory((items) => [...items.slice(-19), draftDocument]);
    const move = (moveEvent: PointerEvent) => setDraftDocument((current) => { if (!current) return current; const next = structuredClone(current); const item = next.nodes.find((candidate) => candidate.id === nodeId); if (item) item.position = { x: Math.max(0, start.nx + (moveEvent.clientX - start.x) / scale), y: Math.max(0, start.ny + (moveEvent.clientY - start.y) / scale) }; return next; });
    const up = () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); setDraggingNode(null); };
    setDraggingNode(nodeId); window.addEventListener("pointermove", move); window.addEventListener("pointerup", up);
  }

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="brand"><Waypoints aria-hidden="true" /><span>AutoGraph</span></div>
        <div className="header-context">
          <span>{selectedProject?.name ?? "Workspace"}</span>
          {figure && <><span className="context-separator">/</span><strong>{figure.title}</strong></>}
        </div>
        <div className="header-actions">
          <Status job={job} busy={busy} />
          {figure && <>
            <a className="icon-button" href={api.artifactUrl(figure.id, "json", displayVersion ?? undefined)} aria-label="Download Figure IR" title="Download Figure IR"><FileJson /></a>
            <a className="icon-button" href={api.artifactUrl(figure.id, "visual-design", displayVersion ?? undefined)} aria-label="Download Visual Design IR" title="Download Visual Design IR"><PanelsTopLeft /></a>
            {displayDocument?.metadata.visual_design_available && <a className="icon-button" href={api.artifactUrl(figure.id, "html", displayVersion ?? undefined)} aria-label="Download HTML figure" title="Download HTML figure"><FileText /></a>}
            {hasKnowledgeMaps && <>
              <a className="icon-button" href={api.artifactUrl(figure.id, "paper-map", displayVersion ?? undefined)} aria-label="Download Paper Map" title="Download Paper Map"><FileText /></a>
              <a className="icon-button" href={api.artifactUrl(figure.id, "repository-map", displayVersion ?? undefined)} aria-label="Download Repository Map" title="Download Repository Map"><Code2 /></a>
              <a className="icon-button" href={api.artifactUrl(figure.id, "code-context", displayVersion ?? undefined)} aria-label="Download selected code context" title="Download selected code context"><GitBranch /></a>
            </>}
            <a className="icon-button" href={api.artifactUrl(figure.id, "drawio", displayVersion ?? undefined)} aria-label="Download draw.io" title="Download draw.io"><Download /></a>
          </>}
        </div>
      </header>

      {error && <div className="error-banner"><AlertCircle aria-hidden="true" /><span>{error}</span><button onClick={() => setError("")} aria-label="Dismiss error">x</button></div>}

      <div className="workspace-grid">
        <aside className="project-sidebar">
          <div className="sidebar-heading"><span>Projects</span><span className="count">{projects.length}</span></div>
          <div className="project-create">
            <input value={projectName} onInput={(event) => setProjectName(event.currentTarget.value)} placeholder="New project" maxLength={120} onKeyDown={(event) => event.key === "Enter" && createProject()} />
            <button className="icon-button" onClick={createProject} disabled={busy || !projectName.trim()} aria-label="Create project" title="Create project"><Plus /></button>
          </div>
          <div className="project-list">
            {projects.map((project) => (
              <button key={project.id} className={`project-row ${project.id === projectId ? "selected" : ""}`} onClick={() => loadProject(project.id)}>
                <GitBranch aria-hidden="true" /><span>{project.name}</span>
                {project.repository_path && <CheckCircle2 className="row-check" aria-label="Repository uploaded" />}
              </button>
            ))}
          </div>
          {selectedProject && <div className="repository-section">
            <div className="section-label">Sources & design</div>
            <span className="source-label">Code repository</span>
            <label className={`upload-field ${file ? "has-file" : ""}`}>
              <input type="file" accept=".zip,application/zip" onChange={(event) => setFile(event.target.files?.[0] ?? null)} />
              {file ? <FileArchive aria-hidden="true" /> : <Upload aria-hidden="true" />}
              <span>{file?.name ?? (selectedProject.repository_path ? "Repository uploaded" : "Select ZIP archive")}</span>
            </label>
            <span className="source-label">Research paper</span>
            <label className={`upload-field ${paperFile ? "has-file" : ""}`}>
              <input type="file" accept=".pdf,application/pdf" onChange={(event) => setPaperFile(event.target.files?.[0] ?? null)} />
              <FileText aria-hidden="true" />
              <span>{paperFile?.name ?? (selectedProject.paper_path ? "Paper uploaded" : "Select PDF (optional)")}</span>
            </label>
            <span className="source-label">Layout sketch</span>
            <label className={`upload-field ${sketchFile ? "has-file" : ""}`}>
              <input type="file" accept=".png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp" onChange={(event) => setSketchFile(event.target.files?.[0] ?? null)} />
              <Image aria-hidden="true" />
              <span>{sketchFile?.name ?? (selectedProject.sketch_path ? "Sketch uploaded" : "Select image (optional)")}</span>
            </label>
            <span className="source-label">Reference figures</span>
            <label className={`upload-field ${referenceFile ? "has-file" : ""}`}>
              <input type="file" accept=".zip,application/zip" onChange={(event) => setReferenceFile(event.target.files?.[0] ?? null)} />
              <FileArchive aria-hidden="true" />
              <span>{referenceFile?.name ?? (selectedProject.reference_path ? "References uploaded" : "Select ZIP (optional)")}</span>
            </label>
            <div className="preset-grid">
              <label><span><BrainCircuit />Planner</span><select value={planningMode} onChange={(event) => setPlanningMode(event.target.value as typeof planningMode)}><option value="ai">AI required</option><option value="auto">AI with rule fallback</option><option value="rules">Rules only</option></select></label>
              <label><span><Waypoints />Figure type</span><select value={targetFigureType} onChange={(event) => setTargetFigureType(event.target.value)}><option value="">AI chooses</option><option value="method_pipeline">Method pipeline</option><option value="model_architecture">Model architecture</option><option value="system_pipeline">System pipeline</option></select></label>
              <label><span><PanelsTopLeft />Template</span><select value={templateId} onChange={(event) => setTemplateId(event.target.value)}><option value="auto">AI chooses</option>{presets.templates.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
              <label><span><Palette />Theme</span><select value={themeId} onChange={(event) => setThemeId(event.target.value)}><option value="auto">AI chooses</option>{presets.themes.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select><span className="theme-swatches">{presets.themes.find((item) => item.id === themeId)?.swatches.map((color) => <i key={color} style={{ background: color }} />)}</span></label>
              <label><span><Image />Visual draft</span><select value={visualMode} onChange={(event) => setVisualMode(event.target.value as typeof visualMode)}><option value="deterministic">Prompt only</option><option value="ai_sketch">AI composition sketch</option></select></label>
              {visualMode === "ai_sketch" && <label><span><Image />Image model</span><input value={visualModel} onChange={(event) => setVisualModel(event.target.value)} placeholder="gpt-image-2" /></label>}
              <label><span><Code2 />Final drawer</span><select value={drawerMode} onChange={(event) => setDrawerMode(event.target.value as typeof drawerMode)}><option value="ai_html">AI HTML</option><option value="deterministic">Local renderer</option></select></label>
              {drawerMode === "ai_html" && <label><span><BrainCircuit />Drawer model</span><select value={drawerModel} onChange={(event) => setDrawerModel(event.target.value)}><option value="gpt-5.6-sol">Sol</option><option value="gpt-5.6-terra">Terra</option></select></label>}
              {drawerMode === "ai_html" && <label><span><Code2 />Drawer API</span><select value={drawerApiMode} onChange={(event) => setDrawerApiMode(event.target.value as typeof drawerApiMode)}><option value="json">JSON compatibility</option><option value="responses">Responses</option><option value="chat">Chat schema</option></select></label>}
              {planningMode !== "rules" && <>
                <label><span><BrainCircuit />AI model</span><select value={plannerModel} onChange={(event) => setPlannerModel(event.target.value)}><option value="">Server default</option><option value="gpt-5.6-luna">Luna</option><option value="gpt-5.6-terra">Terra</option><option value="gpt-5.6-sol">Sol</option></select></label>
                <label><span><Code2 />AI API</span><select value={plannerApiMode} onChange={(event) => setPlannerApiMode(event.target.value as typeof plannerApiMode)}><option value="">Server default</option><option value="responses">Responses</option><option value="chat">Chat schema</option><option value="json">JSON compatibility</option></select></label>
              </>}
            </div>
            <button className="primary-button" disabled={(!selectedProject.repository_path && !file) || busy} onClick={uploadAndGenerate}>
              {busy && job?.kind === "generate" ? <LoaderCircle className="spin" /> : <Waypoints />}
              Generate figure
            </button>
          </div>}
          <div className="sidebar-heading figures-heading"><span>Figures</span><span className="count">{figures.length}</span></div>
          <div className="figure-list">
            {figures.map((item) => (
              <button key={item.id} className={`figure-row ${figure?.id === item.id ? "selected" : ""}`} onClick={() => selectFigure(item.id)}>
                <span className="figure-mark" />
                <span><strong>{item.title}</strong><small>Version {item.current_version}</small></span>
              </button>
            ))}
          </div>
        </aside>

        <main className="canvas-column">
          <div className="canvas-toolbar">
            <div className="canvas-title">
              <strong>{displayDocument?.title ?? "Figure canvas"}</strong>
              {displayVersion && <span className="version-badge">v{displayVersion}</span>}
              {figure?.validation.warnings ? <span className="warning-badge">{figure.validation.warnings} warnings</span> : null}
              {job?.kind === "generate" && job.status === "failed" ? <span className="stale-badge">Previous result</span> : null}
            </div>
            <div className="zoom-controls">
              {!editMode ? <button className="secondary-button edit-button" onClick={beginEdit} disabled={!figure || displayVersion !== currentVersion}><PanelsTopLeft />Edit</button> : <>
                <button className="icon-button" onClick={htmlEditMode ? addHtmlElement : addNode} title="Add component" aria-label="Add component"><PlusCircle /></button>
                {!htmlEditMode && <button className={`icon-button ${connectingFrom ? "active" : ""}`} onClick={() => setConnectingFrom(selectedNodeId)} disabled={!selectedNodeId} title="Connect selected node" aria-label="Connect selected node"><Waypoints /></button>}
                <button className="icon-button" onClick={htmlEditMode ? removeHtmlElement : () => selectedEdgeId ? removeSelectedEdge() : selectedNodeId && removeNode(selectedNodeId)} disabled={htmlEditMode ? !htmlSelectedId : !selectedNodeId && !selectedEdgeId} title="Delete selection" aria-label="Delete selection"><Trash2 /></button>
                <button className="icon-button" onClick={undoEdit} disabled={htmlEditMode ? !htmlEditHistory.length : !editHistory.length} title="Undo" aria-label="Undo"><RotateCcw /></button>
                <button className="secondary-button edit-button" onClick={() => { setEditMode(false); setConnectingFrom(null); setHtmlSelectedId(null); }}><Minus />Cancel</button>
                <button className="secondary-button edit-button save-edit" onClick={saveEdit} disabled={busy}><Save />Save</button>
              </>}
              <button className="icon-button" onClick={() => setZoom((value) => Math.max(0.35, value - 0.1))} aria-label="Zoom out" title="Zoom out"><Minus /></button>
              <span>{Math.round(zoom * 100)}%</span>
              <button className="icon-button" onClick={() => setZoom((value) => Math.min(1.5, value + 0.1))} aria-label="Zoom in" title="Zoom in"><Plus /></button>
              <button className="icon-button" onClick={() => setZoom(0.72)} aria-label="Fit canvas" title="Fit canvas"><Maximize2 /></button>
            </div>
          </div>
          <div className="canvas-viewport">
            {htmlEditMode ? (
              <div className="html-stage html-edit-stage" style={{ transform: `scale(${zoom})` }}>
                <iframe
                  ref={htmlFrameRef}
                  title={`${displayDocument?.title ?? "HTML figure"} editor`}
                  srcDoc={editableHtml}
                  sandbox="allow-same-origin"
                  style={{ width: `${htmlCanvasSize.width}px`, height: `${htmlCanvasSize.height}px` }}
                  onLoad={(event) => setupHtmlEditor(event.currentTarget)}
                />
              </div>
            ) : editMode && draftDocument ? (
              <EditableCanvas document={draftDocument} zoom={zoom} selectedNodeId={selectedNodeId} selectedEdgeId={selectedEdgeId} draggingNode={draggingNode} connectingFrom={connectingFrom} onNode={selectEditableNode} onEdge={(id) => { setSelectedEdgeId(id); setSelectedNodeId(null); }} onDrag={dragNode} />
            ) : htmlPreview ? (
              <div className="html-stage" style={{ transform: `scale(${zoom})` }}>
                <iframe
                  title={displayDocument?.title ?? "HTML figure preview"}
                  srcDoc={htmlPreview}
                  sandbox="allow-same-origin"
                  style={{ width: `${htmlCanvasSize.width}px`, height: `${htmlCanvasSize.height}px` }}
                  onLoad={(event) => {
                    const frameDocument = event.currentTarget.contentDocument;
                    if (!frameDocument?.body) return;
                    setHtmlCanvasSize({
                      width: Math.ceil(Math.max(
                        frameDocument.documentElement.scrollWidth,
                        frameDocument.body.scrollWidth,
                      )),
                      height: Math.ceil(Math.max(
                        frameDocument.documentElement.scrollHeight,
                        frameDocument.body.scrollHeight,
                      )),
                    });
                  }}
                />
              </div>
            ) : svg ? (
              <div className="svg-stage" style={{ transform: `scale(${zoom})` }} onClick={handleSvgClick} dangerouslySetInnerHTML={{ __html: svg }} />
            ) : (
              <div className="empty-canvas">
                <Waypoints aria-hidden="true" />
                <strong>{selectedProject ? "Generate the first figure" : "Create a project"}</strong>
                <span>{selectedProject ? "Select a repository ZIP in the project panel." : "Projects keep repositories, figures, and versions together."}</span>
              </div>
            )}
          </div>
          {figure && <div className="refine-bar">
            <textarea value={instruction} onInput={(event) => setInstruction(event.currentTarget.value)} placeholder="Describe a precise figure change..." rows={2} />
            <div className="refine-options">
              <label>Model<select value={model} onChange={(event) => setModel(event.target.value)}><option value="">Server default</option><option value="gpt-5.6-luna">Luna</option><option value="gpt-5.6-terra">Terra</option><option value="gpt-5.6-sol">Sol</option></select><ChevronDown /></label>
              <label>API<select value={apiMode} onChange={(event) => setApiMode(event.target.value as typeof apiMode)}><option value="">Server default</option><option value="responses">Responses</option><option value="chat">Chat schema</option><option value="json">JSON compatibility</option></select><ChevronDown /></label>
              {selectedProject?.sketch_path && <label className="sketch-toggle"><input type="checkbox" checked={useSketchForRefinement} onChange={(event) => setUseSketchForRefinement(event.target.checked)} /><Image />Use sketch</label>}
              <button className="send-button" onClick={refine} disabled={!instruction.trim() || busy} aria-label="Apply refinement" title="Apply refinement"><Send /></button>
            </div>
          </div>}
        </main>

        <Inspector
          document={editMode ? draftDocument : displayDocument} versions={versions} viewedVersion={displayVersion}
          currentVersion={currentVersion} selectedNodeId={selectedNodeId}
          tab={inspectorTab} versionDocs={versionDocs} busy={busy}
          onTab={setInspectorTab} onNode={setSelectedNodeId}
          onVersion={selectVersion} onRestore={restoreVersion} editMode={editMode}
          onChangeNode={(nodeId, field, value) => updateDraft((next) => { const node = next.nodes.find((item) => item.id === nodeId); if (!node) return; if (field === "label" || field === "role") node[field] = value; else if (field === "width" || field === "height") node.size = { width: node.size?.width ?? 180, height: node.size?.height ?? 72, [field]: Number(value) }; else node.metadata.style_fill = value; })}
        />
      </div>
    </div>
  );
}

function Inspector({ document, versions, viewedVersion, currentVersion, selectedNodeId, tab,
  versionDocs, busy, onTab, onNode, onVersion, onRestore, editMode, onChangeNode }: {
  document: FigureDocument | null; versions: VersionSummary[]; viewedVersion: number | null;
  currentVersion: number | null; selectedNodeId: string | null; tab: InspectorTab;
  versionDocs: Record<number, Version>; busy: boolean;
  onTab: (tab: InspectorTab) => void; onNode: (id: string | null) => void;
  onVersion: (version: number) => void; onRestore: (version: number) => void;
  editMode: boolean; onChangeNode: (nodeId: string, field: "label" | "role" | "width" | "height" | "fill", value: string) => void;
}) {
  const selectedNode = document?.nodes.find((node) => node.id === selectedNodeId) ?? null;
  const evidence = selectedNode
    ? document?.evidence.filter((item) => selectedNode.evidence_ids.includes(item.id)) ?? []
    : [];
  const previous = viewedVersion && viewedVersion > 1 ? versionDocs[viewedVersion - 1]?.document : null;
  const diff = document && previous ? compareDocuments(previous, document) : null;
  return <aside className="inspector">
    <div className="inspector-tabs" role="tablist">
      <button className={tab === "evidence" ? "active" : ""} onClick={() => onTab("evidence")}><Code2 />Evidence</button>
      <button className={tab === "issues" ? "active" : ""} onClick={() => onTab("issues")}><AlertTriangle />Issues</button>
      <button className={tab === "versions" ? "active" : ""} onClick={() => onTab("versions")}><History />Versions</button>
      <button className={tab === "changes" ? "active" : ""} onClick={() => onTab("changes")}><GitBranch />Changes</button>
    </div>
    <div className="inspector-content">
      {tab === "evidence" && <>
        {selectedNode ? <>{editMode && <NodeEditor node={selectedNode} onChange={onChangeNode} />}<NodeEvidence node={selectedNode} evidence={evidence} onBack={() => onNode(null)} /></> : <NodeList document={document} onNode={onNode} />}
      </>}
      {tab === "issues" && <ConsistencyIssues document={document} />}
      {tab === "versions" && <div className="version-list">
        {versions.slice().reverse().map((version) => <button key={version.version} className={`version-row ${viewedVersion === version.version ? "selected" : ""}`} onClick={() => onVersion(version.version)}>
          <span className="version-line"><strong>Version {version.version}</strong>{version.version === currentVersion && <span className="current-label">Current</span>}</span>
          <span>{version.source}</span><small>{formatDate(version.created_at)}</small>
        </button>)}
        {viewedVersion !== currentVersion && viewedVersion != null && <button className="secondary-button restore-button" disabled={busy} onClick={() => onRestore(viewedVersion)}><RotateCcw />Restore as new version</button>}
      </div>}
      {tab === "changes" && <ChangeList diff={diff} viewedVersion={viewedVersion} />}
    </div>
  </aside>;
}

function NodeEditor({ node, onChange }: { node: FigureNode; onChange: (nodeId: string, field: "label" | "role" | "width" | "height" | "fill", value: string) => void }) {
  return <div className="node-editor"><div className="section-label">Manual properties</div>
    <label><span>Label</span><input value={node.label} onChange={(event) => onChange(node.id, "label", event.target.value)} /></label>
    <label><span>Role</span><select value={node.role} onChange={(event) => onChange(node.id, "role", event.target.value)}><option value="input">Input</option><option value="data">Data</option><option value="process">Process</option><option value="model">Model</option><option value="decision">Decision</option><option value="output">Output</option></select></label>
    <div className="editor-pair"><label><span>Width</span><input type="number" min="60" value={node.size?.width ?? 180} onChange={(event) => onChange(node.id, "width", event.target.value)} /></label><label><span>Height</span><input type="number" min="36" value={node.size?.height ?? 72} onChange={(event) => onChange(node.id, "height", event.target.value)} /></label></div>
    <label><span>Fill</span><input type="color" value={String(node.metadata.style_fill ?? "#ffffff")} onChange={(event) => onChange(node.id, "fill", event.target.value)} /></label>
  </div>;
}

function EditableCanvas({ document, zoom, selectedNodeId, selectedEdgeId, draggingNode, connectingFrom, onNode, onEdge, onDrag }: {
  document: FigureDocument; zoom: number; selectedNodeId: string | null; selectedEdgeId: string | null; draggingNode: string | null; connectingFrom: string | null;
  onNode: (id: string) => void; onEdge: (id: string) => void; onDrag: (event: React.PointerEvent<HTMLDivElement>, id: string) => void;
}) {
  const width = document.canvas?.width ?? 1200, height = document.canvas?.height ?? 700;
  const nodes = new Map(document.nodes.map((node, index) => [node.id, { ...node, position: node.position ?? { x: 60 + (index % 4) * 250, y: 70 + Math.floor(index / 4) * 130 }, size: node.size ?? { width: 180, height: 72 } }]));
  return <div className="editable-stage" style={{ width, height, transform: `scale(${zoom})` }}>
    <svg viewBox={`0 0 ${width} ${height}`}><defs><marker id="edit-arrow" markerWidth="10" markerHeight="8" refX="9" refY="4" orient="auto"><path d="M0,0 L10,4 L0,8 z" /></marker></defs>
      {document.edges.map((edge) => { const source = nodes.get(edge.source), target = nodes.get(edge.target); if (!source || !target) return null; const sx = source.position.x + source.size.width, sy = source.position.y + source.size.height / 2, tx = target.position.x, ty = target.position.y + target.size.height / 2, mx = (sx + tx) / 2; return <path key={edge.id} className={selectedEdgeId === edge.id ? "selected" : ""} d={`M${sx},${sy} L${mx},${sy} L${mx},${ty} L${tx},${ty}`} markerEnd="url(#edit-arrow)" onPointerDown={(event) => { event.stopPropagation(); onEdge(edge.id); }} />; })}
    </svg>
    {[...nodes.values()].map((node) => <div key={node.id} className={`editable-node ${selectedNodeId === node.id ? "selected" : ""} ${connectingFrom === node.id ? "connecting" : ""} ${draggingNode === node.id ? "dragging" : ""}`} style={{ left: node.position.x, top: node.position.y, width: node.size.width, height: node.size.height, background: String(node.metadata.style_fill ?? "#ffffff") }} onPointerDown={(event) => { event.stopPropagation(); onNode(node.id); onDrag(event, node.id); }}><strong>{node.label}</strong><small>{node.role}</small></div>)}
  </div>;
}

function ConsistencyIssues({ document }: { document: FigureDocument | null }) {
  if (!document) return <InspectorEmpty label="No figure selected" />;
  const issues = document.metadata.inconsistencies ?? [];
  const source = document.metadata.planning_source ?? "unknown";
  return <div className="issue-list">
    <div className="planning-summary">
      <strong>{source === "ai_joint" ? "AI joint plan" : "Rule-based plan"}</strong>
      <span>{document.metadata.planning_rationale ?? "Evidence-backed initial Figure IR"}</span>
      {document.metadata.planning_fallback_reason && <p>AI fallback: {document.metadata.planning_fallback_reason}</p>}
      {document.metadata.sketch_guidance_applied && <small>Sketch layout guidance applied</small>}
    </div>
    <div className="inspector-heading"><strong>Paper/code consistency</strong><span>{issues.length}</span></div>
    {issues.length ? issues.map((issue, index) => <div className={`issue-row issue-${issue.severity}`} key={`${issue.message}-${index}`}>
      <AlertTriangle />
      <div><small>{issue.severity}</small><strong>{issue.message}</strong>{issue.suggestion && <p>{issue.suggestion}</p>}<span>{issue.paper_evidence_ids.length} paper / {issue.code_evidence_ids.length} code sources</span></div>
    </div>) : <InspectorEmpty label="No paper/code inconsistency reported" />}
  </div>;
}

function NodeList({ document, onNode }: { document: FigureDocument | null; onNode: (id: string) => void }) {
  if (!document) return <InspectorEmpty label="No figure selected" />;
  return <div className="node-list"><div className="inspector-heading"><strong>Figure elements</strong><span>{document.nodes.length} nodes</span></div>{document.nodes.map((node) => <button key={node.id} onClick={() => onNode(node.id)} className="node-row"><span className={`role-dot role-${node.role}`} /><span><strong>{node.label}</strong><small>{node.role} - {node.evidence_ids.length} sources</small></span><ChevronDown className="row-chevron" /></button>)}</div>;
}

function NodeEvidence({ node, evidence, onBack }: { node: FigureNode; evidence: Evidence[]; onBack: () => void }) {
  return <div className="evidence-view"><button className="back-button" onClick={onBack}><ArrowLeft />All elements</button><div className="node-summary"><span className={`role-dot role-${node.role}`} /><div><strong>{node.label}</strong><span>{node.role}</span></div></div>{node.metadata.code_symbols?.length ? <div className="symbol-list">{node.metadata.code_symbols.map((symbol) => <code key={symbol}>{symbol}</code>)}</div> : null}<div className="section-label evidence-label">Sources</div>{evidence.length ? evidence.map((item) => <div className="evidence-item" key={item.id}><div><span className={`source-type source-${item.type}`}>{item.type}</span><span className="confidence">{Math.round(item.confidence * 100)}%</span></div><strong>{item.type === "paper" ? item.source : (item.path ?? item.source)}</strong>{item.symbol && <code>{item.symbol}</code>}{item.line_start && <span>Lines {item.line_start}{item.line_end && item.line_end !== item.line_start ? `-${item.line_end}` : ""}</span>}{item.page && <span>Page {item.page}{item.section ? ` - ${item.section}` : ""}</span>}{item.quote && <p>{item.quote}</p>}</div>) : <InspectorEmpty label="No source attached" />}</div>;
}

function ChangeList({ diff, viewedVersion }: { diff: ReturnType<typeof compareDocuments> | null; viewedVersion: number | null }) {
  if (!viewedVersion || viewedVersion === 1) return <InspectorEmpty label="Version 1 is the baseline" />;
  if (!diff) return <InspectorEmpty label="Select this version again to load its comparison" />;
  const changes = [
    ...diff.added.map((label) => ({ kind: "Added", label, tone: "added" })),
    ...diff.removed.map((label) => ({ kind: "Removed", label, tone: "removed" })),
    ...diff.renamed.map((item) => ({ kind: "Renamed", label: `${item.from} -> ${item.to}`, tone: "renamed" })),
  ];
  return <div className="change-list"><div className="inspector-heading"><strong>Changes from v{viewedVersion - 1}</strong><span>{changes.length}</span></div>{changes.length ? changes.map((item, index) => <div className="change-row" key={`${item.kind}-${index}`}><span className={`change-mark ${item.tone}`} /> <div><small>{item.kind}</small><strong>{item.label}</strong></div></div>) : <InspectorEmpty label="No node-level changes" />}</div>;
}

function InspectorEmpty({ label }: { label: string }) { return <div className="inspector-empty"><span>{label}</span></div>; }

function Status({ job, busy }: { job: Job | null; busy: boolean }) {
  if (!busy && !job) return <span className="status-chip idle"><span />Ready</span>;
  if (busy) return <span className="status-chip working"><LoaderCircle className="spin" />{statusLabel(job?.status)}</span>;
  if (job?.status === "completed") return <span className="status-chip complete"><CheckCircle2 />Completed</span>;
  if (job?.status === "failed") return <span className="status-chip failed"><AlertCircle />Failed</span>;
  return <span className="status-chip idle"><span />Ready</span>;
}

function statusLabel(status?: string) {
  const labels: Record<string, string> = { pending: "Queued", scanning: "Scanning", planning: "Rule draft", extracting_paper: "Reading paper", aligning: "Aligning evidence", ai_planning: "Preparing AI planning", mapping_repository: "Mapping repository", mapping_paper: "Mapping paper", selecting_code_context: "Selecting code context", planning_figure_ir: "Planning Figure IR", styling: "Applying design", analyzing_visual_constraints: "Reading sketch and references", generating_sketch: "Generating visual draft", drawing_html: "Drawing HTML figure", drawer_reviewing: "Comparing screenshot and revising", refining: "Refining", rendering: "Rendering" };
  return labels[status ?? ""] ?? "Working";
}

function compareDocuments(before: FigureDocument, after: FigureDocument) {
  const oldNodes = new Map(before.nodes.map((node) => [node.id, node]));
  const newNodes = new Map(after.nodes.map((node) => [node.id, node]));
  return {
    added: after.nodes.filter((node) => !oldNodes.has(node.id)).map((node) => node.label),
    removed: before.nodes.filter((node) => !newNodes.has(node.id)).map((node) => node.label),
    renamed: after.nodes.filter((node) => oldNodes.has(node.id) && oldNodes.get(node.id)?.label !== node.label).map((node) => ({ from: oldNodes.get(node.id)!.label, to: node.label })),
  };
}

function formatDate(value: string) {
  return new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }).format(new Date(value));
}

function message(reason: unknown) { return reason instanceof Error ? reason.message : "Unexpected error"; }

function snapshotEditorHtml(document: Document) {
  const root = document.documentElement.cloneNode(true) as HTMLElement;
  root.querySelectorAll("style[data-autograf-editor]").forEach((item) => item.remove());
  root.querySelectorAll('script[type="application/json"]').forEach((item) => item.remove());
  root.querySelectorAll("[data-autograf-selected]").forEach((item) => item.removeAttribute("data-autograf-selected"));
  root.querySelectorAll("[contenteditable]").forEach((item) => item.removeAttribute("contenteditable"));
  root.querySelectorAll("[data-autograf-x]").forEach((item) => {
    item.removeAttribute("data-autograf-x");
    item.removeAttribute("data-autograf-y");
  });
  return `<!doctype html>\n${root.outerHTML}`;
}
