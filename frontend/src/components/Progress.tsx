import { useEffect, useState } from "react";
import type { StepEvent } from "../api";

/** Human names for the ADK graph's nodes. Internal glue nodes are hidden. */
const NODE_LABELS: Record<string, string | null> = {
  prepare_input: "Read requirements",
  requirements_analyst: "Analyst agent: actors, external systems, data classes, design obligations",
  build_container_request: null,
  system_decomposer: "System decomposer: users, external systems and the applications the components live in",
  build_component_request: null,
  component_designer: "Component designer: the component diagram, with components and their interfaces",
  merge_model: null,
  validate_model_node: "Validator: component-diagram notation and traceability rules",
  build_repair_request: "Validator found errors: sent to the reviser",
  component_reviser: "Component reviser: corrected the component diagram",
  build_review_request: null,
  component_reviewer: "Component diagram reviewer: checks obligations and the review checklist",
  review_router: null,
  build_revision_request: "Reviewer found gaps: sent to the reviser for one revision",
  render_views: "Draw the component diagrams (C4 and UML) in PlantUML",
  c4_architect: "Architect agent: the whole C4 model in one call",
  naive_baseline: "One naive prompt",
  // Names used by runs saved before the component-diagram renaming.
  container_architect: "System decomposer: users, external systems and the applications the components live in",
  architecture_reviser: "Component reviser: corrected the component diagram",
  architecture_critic: "Component diagram reviewer: checks obligations and the review checklist",
};

/** What usually runs next, so the user sees which agent is working right now. */
const NEXT: Record<string, string> = {
  prepare_input: "Analyst agent is reading the requirements",
  requirements_analyst: "System decomposer is finding the users, external systems and applications",
  build_container_request: "System decomposer is finding the users, external systems and applications",
  system_decomposer: "Component designer is drawing up the components and their interfaces",
  build_component_request: "Component designer is drawing up the components and their interfaces",
  component_designer: "Validator is checking the model",
  merge_model: "Validator is checking the model",
  build_repair_request: "Component reviser is fixing the model",
  build_revision_request: "Component reviser is revising the model",
  component_reviser: "Validator is checking the model",
  build_review_request: "Component diagram reviewer is reviewing",
  component_reviewer: "Deciding whether a revision is needed",
  render_views: "Drawing the diagrams with PlantUML",
};

function baseName(node: string): string {
  return node.replace(/ \(run \d+\)$/, "");
}

function seconds(ms: number): string {
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${ms} ms`;
}

export function Progress({ steps, title }: { steps: StepEvent[]; title: string }) {
  const [now, setNow] = useState(Date.now());
  const [started] = useState(Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(timer);
  }, []);
  const visible = steps.filter((s) => NODE_LABELS[baseName(s.node)] !== null);
  const last = steps.length ? baseName(steps[steps.length - 1].node) : "";
  const working = steps.length === 0 ? "Starting" : (NEXT[last] ?? "Working");
  return (
    <div className="progress" role="status" aria-live="polite">
      <p>
        <strong>{title}</strong> <span className="muted">{Math.round((now - started) / 1000)} s</span>
      </p>
      <ol className="progress-steps">
        {visible.map((s, i) => {
          const run = s.node.match(/\(run (\d+)\)$/);
          return (
            <li key={i} className="done">
              <span aria-hidden="true">✓</span> {NODE_LABELS[baseName(s.node)] ?? s.node}
              {run ? <span className="muted"> (round {run[1]})</span> : null}
              <span className="muted"> · {seconds(s.ms)}</span>
            </li>
          );
        })}
        <li className="current">
          <span className="spinner-dot" aria-hidden="true">•</span> {working}…
        </li>
      </ol>
      <p className="muted small">The full pipeline aims to finish in 2–3 minutes; each agent waits for the previous one.</p>
    </div>
  );
}
