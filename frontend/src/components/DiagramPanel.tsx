import { useEffect, useMemo, useRef, useState } from "react";
import DOMPurify from "dompurify";
import { SYSTEM_ID } from "../api";
import type { C4Model, DiagramView } from "../api";

type Notation = "c4" | "uml";

const VIEW_LABELS: Record<DiagramView["kind"], string> = {
  context: "Context: System Context",
  container: "Context: Containers",
  component: "Component diagram",
  uml: "All subsystems",
  baseline: "Diagram",
};
const ACCENT = "#1f5fd1";

function notationOf(view: DiagramView): Notation {
  return view.kind === "uml" ? "uml" : "c4";
}

/** The same scope in the other notation: Container <-> UML whole system, Component X <-> UML X. */
function counterpart(view: DiagramView, views: DiagramView[], notation: Notation): DiagramView | undefined {
  const candidates = views.filter((v) => notationOf(v) === notation);
  const match =
    notation === "uml"
      ? candidates.find((v) => v.scope_id === view.scope_id)
      : candidates.find((v) => (view.scope_id ? v.scope_id === view.scope_id : v.kind === "container"));
  return match ?? candidates[0];
}

interface Props {
  title: string;
  subtitle?: string;
  views: DiagramView[];
  model: C4Model | null;
  selected: string | null;
  highlighted: Set<string> | null; // model element ids
  running: boolean;
  runningView?: React.ReactNode;
  error: string | null;
  emptyHint: string;
  onSelect?: (elementId: string | null) => void;
  onRenderStatus?: (ok: boolean) => void;
}

function tabLabel(view: DiagramView, model: C4Model | null): string {
  if (view.scope_id) {
    const name = model?.containers.find((c) => c.id === view.scope_id)?.name ?? view.scope_id;
    return `Component diagram: ${name}`;
  }
  return VIEW_LABELS[view.kind];
}

/** Which box in this view stands for a model element (components appear as their container in
 * the Container view, and everything inside the system as the system in the Context view). */
export function shownAs(elementId: string, view: DiagramView, model: C4Model | null): string {
  if (!model) return elementId;
  const component = model.components.find((c) => c.id === elementId);
  const isContainer = model.containers.some((c) => c.id === elementId);
  // A UML diagram of the whole system shows containers as black boxes, like the Container view;
  // a UML diagram of one container opens only that container, like its Component view.
  const level = view.kind === "uml" ? (view.scope_id ? "component" : "container") : view.kind;
  if (level === "context" && (component || isContainer)) return SYSTEM_ID;
  if (level === "container" && component) return component.container_id;
  if (level === "component" && component && component.container_id !== view.scope_id) {
    return component.container_id;
  }
  return elementId;
}

function download(name: string, content: string, type: string) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}

function sanitise(svg: string): string {
  // PlantUML's own output, but the baseline's PlantUML was written by an LLM: strip anything
  // executable. Element links (#el-…) survive as plain fragment hrefs.
  return DOMPurify.sanitize(svg, {
    USE_PROFILES: { svg: true, svgFilters: true },
    ADD_TAGS: ["a"],
    ADD_ATTR: ["href", "xlink:href", "target"],
  });
}

function hrefOf(anchor: Element): string {
  return anchor.getAttribute("href") ?? anchor.getAttribute("xlink:href") ?? "";
}

export function DiagramPanel(props: Props) {
  const { views, model, selected, highlighted, running, onSelect, onRenderStatus } = props;
  const canvas = useRef<HTMLDivElement>(null);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [zoom, setZoom] = useState<number | null>(null); // null = fit to panel

  // Open the component diagram of the largest container: it is the level the project is about.
  useEffect(() => {
    const size = (v: DiagramView) => model?.components.filter((c) => c.container_id === v.scope_id).length ?? 0;
    const components = views.filter((v) => v.kind === "component").sort((a, b) => size(b) - size(a));
    setActiveId((components[0] ?? views[0])?.id ?? null);
    setZoom(null);
    // Reset only when a new result arrives; the model always comes with its views.
  }, [views]);

  const view = views.find((v) => v.id === activeId) ?? null;
  const notation: Notation = view ? notationOf(view) : "c4";
  const hasBoth = views.some((v) => notationOf(v) === "uml") && views.some((v) => notationOf(v) === "c4");
  // Component diagrams first; the System Context and Container views are supporting context.
  const tabs = views
    .filter((v) => notationOf(v) === notation)
    .sort((a, b) => Number(!a.scope_id) - Number(!b.scope_id));
  function show(next: DiagramView | undefined) {
    if (!next) return;
    setActiveId(next.id);
    setZoom(null);
  }
  const markup = useMemo(() => (view?.svg ? sanitise(view.svg) : ""), [view]);

  useEffect(() => {
    if (!view) return;
    onRenderStatus?.(!!view.svg && !view.error);
    // Report once per shown view; onRenderStatus is a callback prop.
  }, [view]);

  // Selection and highlighting: style the shapes inside the element's link.
  useEffect(() => {
    const root = canvas.current;
    if (!root || !view) return;
    const visibleSelected = selected ? shownAs(selected, view, model) : null;
    const visibleHighlighted = highlighted
      ? new Set([...highlighted].map((id) => shownAs(id, view, model)))
      : null;
    root.querySelectorAll("a").forEach((anchor) => {
      const href = hrefOf(anchor);
      if (!href.startsWith("#el-")) return;
      const id = href.slice(4);
      const on = id === visibleSelected || (!!visibleHighlighted && visibleHighlighted.has(id));
      anchor.classList.add("diagram-link");
      anchor.classList.toggle("is-dimmed", !!visibleHighlighted && !on);
      anchor.querySelectorAll<SVGElement>("rect, path, polygon, ellipse, circle").forEach((shape) => {
        if (shape.dataset.baseStyle === undefined) shape.dataset.baseStyle = shape.getAttribute("style") ?? "";
        shape.setAttribute("style", shape.dataset.baseStyle);
        if (on) {
          shape.style.setProperty("stroke", ACCENT, "important");
          shape.style.setProperty("stroke-width", "3px", "important");
        }
      });
    });
  }, [markup, selected, highlighted, view, model]);

  // PlantUML wraps elements in SVG links; stop the browser following them (it would change the
  // URL hash) before React's delegated handler even runs.
  useEffect(() => {
    const root = canvas.current;
    if (!root) return;
    const stop = (event: MouseEvent) => {
      if ((event.target as Element).closest("a")) event.preventDefault();
    };
    root.addEventListener("click", stop, true);
    return () => root.removeEventListener("click", stop, true);
  }, [markup]);

  // Zoom: "fit" scales the drawing to the panel; a number sets an explicit pixel width.
  useEffect(() => {
    const svg = canvas.current?.querySelector("svg");
    if (!svg) return;
    const natural = svg.viewBox.baseVal?.width || svg.getBoundingClientRect().width;
    svg.removeAttribute("height");
    svg.style.height = "auto";
    if (zoom === null) {
      svg.setAttribute("width", "100%");
      svg.style.width = "100%";
      svg.style.maxWidth = `${natural}px`;
    } else {
      svg.setAttribute("width", `${Math.round(natural * zoom)}`);
      svg.style.width = `${Math.round(natural * zoom)}px`;
      svg.style.maxWidth = "none";
    }
  }, [zoom, markup]);

  function handleClick(event: React.MouseEvent<HTMLDivElement>) {
    const anchor = (event.target as Element).closest("a");
    if (anchor) event.preventDefault(); // never navigate away from the app
    if (!onSelect) return;
    const href = anchor ? hrefOf(anchor) : "";
    const id = href.startsWith("#el-") ? href.slice(4) : null;
    onSelect(id && id !== SYSTEM_ID ? id : null);
  }

  const showEmpty = views.length === 0 && !running && !props.error;
  const base = (model?.system_name ?? "diagram").replace(/[^A-Za-z0-9]+/g, "-").toLowerCase();
  return (
    <section className="panel diagram-panel" aria-label={props.title}>
      <header className="panel-header">
        <div>
          <h2>{props.title}</h2>
          {props.subtitle && <p className="muted small">{props.subtitle}</p>}
        </div>
        {view && (
          <div className="zoom-controls" role="group" aria-label="Diagram tools">
            <button type="button" onClick={() => setZoom((z) => Math.max(0.3, (z ?? 1) - 0.25))}>
              −
            </button>
            <button type="button" onClick={() => setZoom(null)} aria-pressed={zoom === null}>
              Fit
            </button>
            <button type="button" onClick={() => setZoom((z) => Math.min(3, (z ?? 1) + 0.25))}>
              +
            </button>
            <button type="button" onClick={() => download(`${base}-${view.id}.puml`, view.puml, "text/plain")}>
              .puml
            </button>
            {view.svg && (
              <button type="button" onClick={() => download(`${base}-${view.id}.svg`, view.svg ?? "", "image/svg+xml")}>
                .svg
              </button>
            )}
          </div>
        )}
      </header>
      {views.length > 1 && !running && (
        <div className="view-nav">
          {hasBoth && view && (
            <div className="notation-toggle" role="radiogroup" aria-label="Notation">
              {(
                [
                  ["c4", "C4 notation"],
                  ["uml", "UML 2 notation"],
                ] as [Notation, string][]
              ).map(([value, label]) => (
                <button
                  key={value}
                  type="button"
                  role="radio"
                  aria-checked={notation === value}
                  className={notation === value ? "active" : ""}
                  onClick={() => notation !== value && show(counterpart(view, views, value))}
                >
                  {label}
                </button>
              ))}
            </div>
          )}
          <div className="view-tabs" role="tablist" aria-label={notation === "uml" ? "UML diagram" : "C4 level"}>
            {tabs.map((v) => (
              <button
                key={v.id}
                type="button"
                role="tab"
                aria-selected={v.id === activeId}
                className={v.id === activeId ? "active" : ""}
                onClick={() => show(v)}
              >
                {tabLabel(v, model)}
              </button>
            ))}
          </div>
        </div>
      )}
      <div className="diagram-body">
        {running && (props.runningView ?? <div className="diagram-status">Running…</div>)}
        {props.error && !running && <div className="diagram-status error-text">{props.error}</div>}
        {showEmpty && <div className="diagram-status muted">{props.emptyHint}</div>}
        {view && !running && view.error && (
          <div className="render-error">
            <strong>{view.svg ? "PlantUML reported a problem:" : "This diagram could not be drawn:"}</strong>
            <pre>{view.error}</pre>
            {!view.svg && (
              <details open>
                <summary>PlantUML source</summary>
                <pre>{view.puml}</pre>
              </details>
            )}
          </div>
        )}
        {view && !running && (
          <div
            ref={canvas}
            className="diagram-canvas"
            onClick={handleClick}
            dangerouslySetInnerHTML={{ __html: markup }}
          />
        )}
      </div>
    </section>
  );
}
