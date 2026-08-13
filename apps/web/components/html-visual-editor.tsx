"use client";

import { useEffect, useRef, useState } from "react";

export type HtmlEditorHandle = {
  getDocument: () => string;
  undo: () => void;
  removeSelected: () => void;
};

type EditorRuntime = {
  destroy: () => void;
  selected: Element[];
};

const EDITOR_STYLE_ID = "autograf-visual-editor-style";
const SELECTABLE_HTML = [
  "[data-component-id]", ".component", ".panel", ".group", ".group-label",
  ".mode-label", ".figure-title", ".caption", "article", "section", "header",
].join(",");

export function HtmlVisualEditor({
  source,
  onReady,
}: {
  source: string;
  onReady: (handle: HtmlEditorHandle | null) => void;
}) {
  const frame = useRef<HTMLIFrameElement>(null);
  const runtime = useRef<EditorRuntime | null>(null);
  const history = useRef<string[]>([]);
  const [selectionLabel, setSelectionLabel] = useState("Nothing selected");

  function cleanDocument() {
    const document = frame.current?.contentDocument;
    if (!document) return source;
    const clone = document.documentElement.cloneNode(true) as HTMLElement;
    clone.querySelector(`#${EDITOR_STYLE_ID}`)?.remove();
    clone.querySelectorAll(".moveable-control-box,.selecto-selection").forEach((item) => item.remove());
    clone.querySelectorAll("[contenteditable]").forEach((item) => item.removeAttribute("contenteditable"));
    clone.querySelectorAll("[data-autograf-selected]").forEach((item) => item.removeAttribute("data-autograf-selected"));
    return `<!doctype html>\n${clone.outerHTML}`;
  }

  function remember() {
    history.current.push(cleanDocument());
    history.current = history.current.slice(-30);
  }

  function reload(next: string) {
    runtime.current?.destroy();
    runtime.current = null;
    if (frame.current) frame.current.srcdoc = next;
  }

  function removeSelected() {
    const current = runtime.current;
    if (!current?.selected.length) return;
    remember();
    current.selected.forEach(removeVisualElement);
    current.selected = [];
    setSelectionLabel("Nothing selected");
  }

  function undo() {
    const previous = history.current.pop();
    if (previous) reload(previous);
  }

  useEffect(() => {
    onReady({ getDocument: cleanDocument, undo, removeSelected });
    return () => {
      runtime.current?.destroy();
      onReady(null);
    };
  }, [onReady]);

  async function initialize() {
    const iframe = frame.current;
    const document = iframe?.contentDocument;
    if (!iframe || !document?.body) return;
    runtime.current?.destroy();

    const [{ default: Moveable }, { default: Selecto }, svgModule] = await Promise.all([
      import("moveable"), import("selecto"), import("@svgdotjs/svg.js"),
    ]);
    if (frame.current !== iframe || !document.body) return;

    const style = document.createElement("style");
    style.id = EDITOR_STYLE_ID;
    style.textContent = `
      body{user-select:none!important}.figure{overflow:visible!important}
      ${SELECTABLE_HTML}{cursor:move!important}
      svg.connections{pointer-events:auto!important}
      svg.connections > path:not(.halo):not(.edge-halo),svg.connections > line,svg.connections > polyline,
      svg.connections > g.edge > path:not(.halo):not(.edge-halo),
      svg.connections > g:not(.edge) > path:not(.halo):not(.edge-halo){pointer-events:stroke!important;cursor:move!important}
      [data-autograf-selected]{outline:3px solid #087e78!important;outline-offset:3px}
      [contenteditable=true]{cursor:text!important;user-select:text!important;outline:3px solid #e09a18!important}
    `;
    document.head.appendChild(style);

    const svgApi = svgModule.SVG;
    let selected: Element[] = [];
    let dragStarted = false;
    const selectableTargets = () => Array.from(document.querySelectorAll(SELECTABLE_HTML))
      .filter((item) => !item.closest("svg.connections"));
    const arrowTargets = () => findArrowTargets(document);

    const moveable = new Moveable(document.body, {
      target: [], draggable: true, resizable: true, rotatable: false,
      origin: false, snappable: true, snapThreshold: 6,
      elementGuidelines: selectableTargets() as HTMLElement[],
    });
    const selecto = new Selecto({
      container: document.body,
      dragContainer: document.documentElement,
      selectableTargets: [SELECTABLE_HTML, "svg.connections > path:not(.halo):not(.edge-halo)", "svg.connections > g.edge > path:not(.halo):not(.edge-halo)", "svg.connections > g:not(.edge) > path:not(.halo):not(.edge-halo)"],
      selectByClick: true, selectFromInside: false, continueSelect: false,
      hitRate: 15, toggleContinueSelect: ["shift"],
    });

    function applySelection(next: Element[]) {
      selected.forEach((item) => item.removeAttribute("data-autograf-selected"));
      selected = uniqueTargets(next);
      selected.forEach((item) => item.setAttribute("data-autograf-selected", "true"));
      moveable.target = selected as Array<HTMLElement | SVGElement>;
      runtime.current!.selected = selected;
      const arrows = selected.filter(isArrowTarget).length;
      setSelectionLabel(selected.length
        ? `${selected.length} selected${arrows ? ` · ${arrows} arrow${arrows > 1 ? "s" : ""}` : ""}`
        : "Nothing selected");
    }

    selecto.on("dragStart", (event) => {
      if (moveable.isMoveableElement(event.inputEvent.target)) event.stop();
    });
    selecto.on("selectEnd", (event) => applySelection(event.selected));

    moveable.on("dragStart", () => { remember(); dragStarted = true; });
    moveable.on("drag", (event) => moveTarget(event.target, event.beforeTranslate, svgApi));
    moveable.on("dragGroupStart", () => { remember(); dragStarted = true; });
    moveable.on("dragGroup", (event) => event.events.forEach((item) => moveTarget(
      item.target, item.beforeTranslate, svgApi,
    )));
    moveable.on("resizeStart", () => { remember(); dragStarted = true; });
    moveable.on("resize", (event) => resizeTarget(event.target, event.width, event.height));
    moveable.on("resizeGroupStart", () => { remember(); dragStarted = true; });
    moveable.on("resizeGroup", (event) => event.events.forEach((item) => resizeTarget(
      item.target, item.width, item.height,
    )));
    moveable.on("dragEnd", () => { dragStarted = false; });
    moveable.on("dragGroupEnd", () => { dragStarted = false; });

    document.addEventListener("dblclick", (event) => {
      const target = (event.target as Element).closest("strong,small,h1,h2,h3,p,text");
      if (!target || isSvgElement(target)) return;
      event.preventDefault();
      remember();
      target.setAttribute("contenteditable", "true");
      (target as HTMLElement).focus();
      const range = document.createRange();
      range.selectNodeContents(target);
      document.getSelection()?.removeAllRanges();
      document.getSelection()?.addRange(range);
      target.addEventListener("blur", () => target.removeAttribute("contenteditable"), { once: true });
    });
    document.addEventListener("keydown", (event) => {
      if ((event.key === "Delete" || event.key === "Backspace")
          && !(event.target as Element).closest("[contenteditable=true]")) {
        event.preventDefault();
        removeSelected();
      }
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "z") {
        event.preventDefault(); undo();
      }
    });

    // Re-querying here makes SVG.js normalize access to every editable arrow node.
    arrowTargets().forEach((target) => svgApi(target));
    runtime.current = {
      selected,
      destroy: () => {
        if (dragStarted) dragStarted = false;
        moveable.destroy(); selecto.destroy();
      },
    };
  }

  return (
    <div className="html-visual-editor">
      <div className="visual-editor-status">
        <span>{selectionLabel}</span>
        <span>Click or drag-select · Shift for multiple · Double-click text</span>
      </div>
      <iframe
        ref={frame}
        title="Editable HTML figure"
        sandbox="allow-same-origin"
        srcDoc={source}
        onLoad={initialize}
      />
    </div>
  );
}

function findArrowTargets(document: Document) {
  const groups = Array.from(document.querySelectorAll("svg.connections > g.edge"));
  const groupedPaths = new Set(groups.flatMap((group) => Array.from(group.querySelectorAll("path,line,polyline"))));
  const loose = Array.from(document.querySelectorAll(
    "svg.connections > path:not(.halo):not(.edge-halo),svg.connections > line,svg.connections > polyline,"
    + "svg.connections > g:not(.edge) > path:not(.halo):not(.edge-halo)",
  )).filter((item) => !groupedPaths.has(item));
  return [...groups, ...loose];
}

function uniqueTargets(items: Element[]) {
  const result: Element[] = [];
  items.forEach((item) => {
    const target = item.closest("svg.connections > g.edge") ?? item;
    if (!result.includes(target) && !result.some((parent) => parent.contains(target))) result.push(target);
  });
  return result;
}

function isArrowTarget(target: Element) {
  return Boolean(target.closest("svg.connections"));
}

function moveTarget(target: HTMLElement | SVGElement, translate: number[], svgApi: typeof import("@svgdotjs/svg.js").SVG) {
  const [x, y] = translate;
  if (isSvgElement(target)) {
    svgApi(target).attr("transform", `translate(${round(x)} ${round(y)})`);
    return;
  }
  target.style.transform = `translate(${round(x)}px, ${round(y)}px)`;
}

function resizeTarget(target: HTMLElement | SVGElement, width: number, height: number) {
  if (isSvgElement(target)) return;
  target.style.width = `${round(width)}px`;
  target.style.height = `${round(height)}px`;
}

function removeVisualElement(target: Element) {
  if (!isArrowTarget(target)) {
    target.remove();
    return;
  }
  const group = target.closest("svg.connections > g.edge");
  if (group) {
    group.remove();
    return;
  }
  if (target.matches("path,line,polyline")) {
    const signature = target.getAttribute("d") ?? target.getAttribute("points");
    const previous = target.previousElementSibling;
    const parent = target.parentElement;
    if (previous?.matches(".halo,.edge-halo")
        && (previous.getAttribute("d") ?? previous.getAttribute("points")) === signature) previous.remove();
    const next = target.parentElement?.matches("svg.connections > g:not(.edge)")
      ? target.parentElement.nextElementSibling : target.nextElementSibling;
    target.remove();
    if (next?.matches("g.edge-label,g.label")) next.remove();
    if (parent?.matches("svg.connections > g:not(.edge)") && !parent.querySelector("path,line,polyline")) parent.remove();
  } else target.remove();
}

function round(value: number) {
  return Math.round(value * 10) / 10;
}

function isSvgElement(target: Element): target is SVGElement {
  return target.namespaceURI === "http://www.w3.org/2000/svg";
}
