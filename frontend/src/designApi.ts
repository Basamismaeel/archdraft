import type {
  C4Model,
  DiagramView,
  RequirementsAnalysis,
  ValidationIssue,
} from "./api";

export type DesignStyle =
  "Modular Monolith" | "Microservices" | "Event-Driven" | "Serverless";
export interface DesignInput {
  requirements_text: string;
  system_name: string;
  architecture_style: DesignStyle;
  merged_analysis?: RequirementsAnalysis | null;
}
export interface Evidence {
  branch: string;
  stage: string;
  requested_model: string;
  actual_model: string | null;
  attempt: number;
  prompt_hash: string;
  messages: { role: string; content: string }[];
  response_schema: object;
  request_body: object;
  response: string;
  usage: object;
  elapsed_ms: number;
  error: string | null;
}
export interface Candidate {
  branch: string;
  provider: string;
  requested_model: string;
  actual_models: string[];
  status: "complete" | "failed";
  model: C4Model | null;
  findings: ValidationIssue[];
  error: string | null;
  evidence: Evidence[];
}
export interface DesignResult {
  id: string;
  created_at: string;
  status: "ready_for_review" | "needs_revision" | "incomplete";
  input: DesignInput;
  analysis: RequirementsAnalysis;
  candidates: Candidate[];
  aggregation: {
    strategy: string;
    selected_branch: string | null;
    rationale: string;
    decisions: {
      description: string;
      requirement_ids: string[];
      source_branches: string[];
    }[];
  } | null;
  aggregator_evidence: Evidence[];
  selected_model: C4Model | null;
  findings: ValidationIssue[];
  traceability: {
    requirement_id: string;
    text: string;
    component_ids: string[];
    relationship_ids: string[];
  }[];
  views: DiagramView[];
  correction_rounds: number;
  error: string | null;
  elapsed_ms: number;
}
export interface BranchHealth {
  branch: string;
  provider: string;
  model: string;
  configured: boolean;
  fallbacks: string[];
}
export interface DesignProgress {
  type: "progress";
  branch: string;
  stage: string;
  status: string;
  detail?: string;
  round?: number;
}
export interface SavedDesign {
  id: string;
  created_at: string;
  status: string;
  system_name: string;
}

async function get<T>(path: string): Promise<T> {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`Request failed (${response.status}).`);
  return response.json() as Promise<T>;
}
export const designApi = {
  health: () => get<{ branches: BranchHealth[] }>("/api/design/health"),
  history: () => get<SavedDesign[]>("/api/design/runs"),
  load: (id: string) =>
    get<DesignResult>(`/api/design/runs/${encodeURIComponent(id)}`),
  async generate(
    input: DesignInput,
    onProgress: (event: DesignProgress) => void,
    signal: AbortSignal,
  ): Promise<DesignResult> {
    const response = await fetch("/api/design/generate/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
      signal,
    });
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(
        typeof data.detail === "string"
          ? data.detail
          : `Request failed (${response.status}).`,
      );
    }
    if (!response.body)
      throw new Error("The backend did not return a progress stream.");
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let pending = "";
    try {
      for (;;) {
        const { value, done } = await reader.read();
        pending += decoder.decode(value, { stream: !done });
        const lines = pending.split("\n");
        pending = lines.pop() ?? "";
        if (done && pending.trim()) {
          lines.push(pending);
          pending = "";
        }
        for (const line of lines) {
          if (!line.trim()) continue;
          const event = JSON.parse(line);
          if (event.type === "progress") onProgress(event);
          if (event.type === "error") throw new Error(event.detail);
          if (event.type === "result") return event.result as DesignResult;
        }
        if (done)
          throw new Error(
            "The connection ended before the design result arrived.",
          );
      }
    } finally {
      await reader.cancel().catch(() => undefined);
      reader.releaseLock();
    }
  },
};
