import { useEffect, useRef, useState } from "react";
import { DiagramPanel } from "./components/DiagramPanel";
import { designApi } from "./designApi";
import type {
  BranchHealth,
  DesignProgress,
  DesignResult,
  DesignStyle,
  Evidence,
  SavedDesign,
} from "./designApi";
import type { RequirementsAnalysis } from "./api";
import "./designStudio.css";

const SAMPLE = `FR-01: A member can search the catalogue by book title or author and view copy availability.
FR-02: A librarian can check out an available copy to a member and record its due date.
FR-03: A librarian can record a returned copy and make it available for lending again.
FR-04: A member can reserve a title when all its copies are on loan.
FR-05: When a reserved title becomes available, the system notifies the next member in the reservation queue by email.
FR-06: A member can view their current loans, due dates and reservations.`;
const NAMES: Record<string, string> = { A: "Gemini", B: "Qwen", C: "Nemotron" };
const STYLES: DesignStyle[] = [
  "Modular Monolith",
  "Microservices",
  "Event-Driven",
  "Serverless",
];

function download(name: string, text: string, type = "application/json") {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = name;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function promptText(entries: Evidence[]) {
  return entries
    .map(
      (e) =>
        `${e.branch} / ${e.stage} / attempt ${e.attempt}\nRequested: ${e.requested_model}\nAnswered: ${e.actual_model ?? "no answer"}\nPrompt hash: ${e.prompt_hash}\n\n${e.messages.map((m) => `${m.role.toUpperCase()}\n${m.content}`).join("\n\n")}\n\nOUTPUT\n${e.response || e.error || ""}`,
    )
    .join("\n\n====================\n\n");
}

export default function DesignStudio() {
  const [text, setText] = useState(SAMPLE);
  const [name, setName] = useState("Library Lending System");
  const [style, setStyle] = useState<DesignStyle>("Modular Monolith");
  const [merged, setMerged] = useState("");
  const [branches, setBranches] = useState<BranchHealth[]>([]);
  const [history, setHistory] = useState<SavedDesign[]>([]);
  const [events, setEvents] = useState<DesignProgress[]>([]);
  const [result, setResult] = useState<DesignResult | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState("design");
  const [evidenceBranch, setEvidenceBranch] = useState("A");
  const [copied, setCopied] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const controller = useRef<AbortController | null>(null);
  const refresh = () =>
    designApi
      .history()
      .then(setHistory)
      .catch(() => undefined);
  useEffect(() => {
    designApi
      .health()
      .then((data) => setBranches(data.branches))
      .catch(() =>
        setError("Cannot reach the backend. Start the API on port 8000."),
      );
    void refresh();
    return () => controller.current?.abort();
  }, []);
  const evidence = result
    ? [
        ...result.candidates.flatMap((c) => c.evidence),
        ...result.aggregator_evidence,
      ]
    : [];
  const shownEvidence = evidence.filter((e) => e.branch === evidenceBranch);
  const initial = result?.candidates.map(
    (c) =>
      c.evidence.find((e) => e.stage === "decomposition" && e.attempt === 1)
        ?.prompt_hash,
  );
  const matching =
    initial?.length === 3 &&
    initial.every(Boolean) &&
    new Set(initial).size === 1;
  const latest = (branch: string) =>
    events.filter((e) => e.branch === branch).at(-1);
  const ready = branches.length === 3 && branches.every((b) => b.configured);

  async function generate() {
    setError(null);
    setResult(null);
    setEvents([]);
    setSelected(null);
    setTab("design");
    let analysis: RequirementsAnalysis | null = null;
    if (merged.trim()) {
      try {
        analysis = JSON.parse(merged) as RequirementsAnalysis;
      } catch {
        setError("Merged analysis must be valid JSON.");
        return;
      }
    }
    const abort = new AbortController();
    controller.current = abort;
    setRunning(true);
    try {
      const data = await designApi.generate(
        {
          requirements_text: text,
          system_name: name,
          architecture_style: style,
          merged_analysis: analysis,
        },
        (event) => setEvents((old) => [...old, event]),
        abort.signal,
      );
      setResult(data);
      void refresh();
    } catch (e) {
      setError(
        (e as Error).name === "AbortError"
          ? "Run cancelled. No design was accepted."
          : (e as Error).message,
      );
    } finally {
      setRunning(false);
      controller.current = null;
    }
  }
  async function open(id: string) {
    if (!id) return;
    try {
      const data = await designApi.load(id);
      setResult(data);
      setEvents([]);
      setTab("design");
      setText(data.input.requirements_text);
      setName(data.input.system_name);
      setStyle(data.input.architecture_style);
      setMerged(
        data.input.merged_analysis
          ? JSON.stringify(data.input.merged_analysis, null, 2)
          : "",
      );
    } catch (e) {
      setError((e as Error).message);
    }
  }
  const blocking =
    result?.findings.filter((f) => f.severity !== "warning").length ?? 0;
  const status =
    result?.status === "ready_for_review"
      ? "Ready for human review"
      : result?.status === "needs_revision"
        ? "Revision needed"
        : "Incomplete run";

  return (
    <div className="design-studio">
      <header className="ds-header">
        <a className="ds-brand" href="/">
          I<span>—</span>Architect
        </a>
        <span className="ds-pill">Architecture design</span>
        <a href="?workflow=legacy" className="ds-legacy">
          Sequential comparison ↗
        </a>
      </header>
      <main className="ds-main">
        <div className="ds-intro">
          <p className="ds-eyebrow">
            FUNCTIONAL REQUIREMENTS → C4 ARCHITECTURE
          </p>
          <h1>
            Three perspectives.
            <br />
            <span>One considered design.</span>
          </h1>
          <p>
            Independent Gemini, Qwen and Nemotron branches receive the same
            design request. An aggregator compares all three before structural
            validation.
          </p>
        </div>
        {error && (
          <div role="alert" className="ds-alert">
            {error}
          </div>
        )}
        <div className="ds-workspace">
          <section className="ds-input ds-card">
            <div className="ds-section-title">
              <h2>Design input</h2>
              <span>01</span>
            </div>
            <label>
              System name
              <input
                value={name}
                disabled={running}
                onChange={(e) => setName(e.target.value)}
              />
            </label>
            <label>
              Architecture style
              <select
                value={style}
                disabled={running}
                onChange={(e) => setStyle(e.target.value as DesignStyle)}
              >
                {STYLES.map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
            </label>
            <label>
              Functional requirements
              <textarea
                aria-label="Functional requirements"
                rows={12}
                value={text}
                disabled={running}
                spellCheck={false}
                onChange={(e) => setText(e.target.value)}
              />
            </label>
            <p className="ds-help">
              Use one FR-01: requirement per entry. This module covers
              functional design only.
            </p>
            <details>
              <summary>Use merged analysis from the previous stage</summary>
              <p className="ds-help">
                Optional RequirementsAnalysis JSON. Its requirement IDs and text
                must match the source above. Without it, the source requirements
                are passed directly to design.
              </p>
              <textarea
                aria-label="Merged analysis JSON"
                rows={6}
                disabled={running}
                value={merged}
                onChange={(e) => setMerged(e.target.value)}
                placeholder="Paste merged_analysis.json here"
              />
            </details>
            <button
              className="ds-generate"
              disabled={running || !ready || !text.trim() || !name.trim()}
              onClick={() => void generate()}
            >
              {running
                ? "Design branches are working…"
                : "Generate three designs →"}
            </button>
            {running && (
              <button
                className="ds-link-button"
                onClick={() => controller.current?.abort()}
              >
                Cancel this run
              </button>
            )}
            {!ready && (
              <p className="ds-help">
                Waiting for all three provider credentials in the backend
                configuration.
              </p>
            )}
            <label className="ds-history">
              Saved design runs
              <select
                disabled={running}
                value=""
                onChange={(e) => void open(e.target.value)}
              >
                <option value="">Open a previous run…</option>
                {history.map((h) => (
                  <option key={h.id} value={h.id}>
                    {h.system_name} · {h.status.replaceAll("_", " ")} ·{" "}
                    {new Date(h.created_at).toLocaleString()}
                  </option>
                ))}
              </select>
            </label>
          </section>
          <div className="ds-results">
            <section className="ds-card">
              <div className="ds-section-title">
                <h2>Independent design branches</h2>
                <span>02</span>
              </div>
              <p className="ds-help">
                Shared decomposition prompt · shared component-design template ·
                parallel execution
              </p>
              <div className="ds-branches">
                {["A", "B", "C"].map((letter) => {
                  const health = branches.find((b) => b.branch === letter);
                  const event = latest(letter);
                  const candidate = result?.candidates.find(
                    (c) => c.branch === letter,
                  );
                  const failed =
                    candidate?.status === "failed" ||
                    event?.status === "failed";
                  const state =
                    candidate?.status ??
                    (event
                      ? `${event.stage}: ${event.status}`
                      : health?.configured
                        ? "Ready"
                        : "Not configured");
                  return (
                    <article
                      key={letter}
                      className={`ds-branch ${failed ? "ds-failed" : running && event?.status === "running" ? "ds-active" : ""}`}
                    >
                      <span className="ds-branch-letter">{letter}</span>
                      <h3>{NAMES[letter]}</h3>
                      <code>{health?.model ?? "Connecting…"}</code>
                      <p className="ds-state">{state.replaceAll("_", " ")}</p>
                      {candidate?.actual_models.length ? (
                        <p className="ds-help">
                          Answered by {candidate.actual_models.join(", ")}
                        </p>
                      ) : null}
                      {candidate?.model && (
                        <p className="ds-help">
                          {candidate.model.containers.length} containers ·{" "}
                          {candidate.model.components.length} components ·{" "}
                          {
                            candidate.findings.filter(
                              (f) => f.severity !== "warning",
                            ).length
                          }{" "}
                          blocking findings
                        </p>
                      )}
                      {(candidate?.error || event?.detail) && (
                        <p className="ds-error-text">{candidate?.error || event?.detail}</p>
                      )}
                      {candidate?.model && (
                        <button
                          className="ds-link-button"
                          onClick={() =>
                            download(
                              `candidate_${letter}.json`,
                              JSON.stringify(candidate.model, null, 2),
                            )
                          }
                        >
                          Download candidate
                        </button>
                      )}
                    </article>
                  );
                })}
              </div>
              <div className="ds-aggregation">
                <span className="ds-merge-icon">↳</span>
                <div>
                  <strong>Design Aggregator</strong>
                  <p>
                    {result?.aggregation
                      ? `${result.aggregation.strategy === "select" ? `Selected branch ${result.aggregation.selected_branch}` : "Reconciled the candidates"} · ${status}`
                      : latest("aggregator")
                        ? `${latest("aggregator")?.stage}: ${latest("aggregator")?.status}`
                        : "Starts after all three complete candidates arrive"}
                  </p>
                </div>
              </div>
              {result && (
                <p className="ds-help">
                  {matching
                    ? "✓ All three initial prompts match exactly (verified by hash)."
                    : "Initial prompt evidence is incomplete; inspect the run logs."}{" "}
                  · {(result.elapsed_ms / 1000).toFixed(1)} seconds
                </p>
              )}
              {result?.error && (
                <div className="ds-alert" role="alert">
                  {result.error}
                </div>
              )}
            </section>
            <section className="ds-card ds-output">
              <div className="ds-section-title">
                <h2>{result?.selected_model ? status : "Design workspace"}</h2>
                <span>03</span>
              </div>
              <div
                className="ds-tabs"
                role="tablist"
                aria-label="Design evidence"
              >
                {[
                  ["design", "Selected design"],
                  ["validation", "Validation & traceability"],
                  ["prompts", "Prompts & run evidence"],
                ].map(([id, label]) => (
                  <button
                    role="tab"
                    aria-selected={tab === id}
                    key={id}
                    className={tab === id ? "active" : ""}
                    onClick={() => setTab(id)}
                  >
                    {label}
                  </button>
                ))}
              </div>
              {!result && !running && (
                <div className="ds-empty">
                  <span>⌘</span>
                  <h3>A transparent design process</h3>
                  <p>
                    Start a run to compare three real candidates, inspect their
                    prompts and review one coherent architecture draft.
                  </p>
                </div>
              )}
              {running && (
                <div className="ds-run-log" aria-live="polite">
                  {events.slice(-8).map((e, i) => (
                    <p key={i}>
                      <span>
                        {e.branch === "aggregator"
                          ? "Aggregator"
                          : (NAMES[e.branch] ?? e.branch)}
                      </span>{" "}
                      {e.stage.replaceAll("_", " ")} ·{" "}
                      {e.status.replaceAll("_", " ")}
                      {e.round ? ` (round ${e.round})` : ""}
                    </p>
                  ))}
                </div>
              )}
              {result && tab === "design" && (
                <>
                  {result.aggregation && (
                    <div className="ds-rationale">
                      <strong>Why this design</strong>
                      <p>{result.aggregation.rationale}</p>
                      {result.aggregation.decisions.map((d, i) => (
                        <p key={i} className="ds-help">
                          {d.description}{" "}
                          <span>
                            ({d.requirement_ids.join(", ")} · branches{" "}
                            {d.source_branches.join(", ")})
                          </span>
                        </p>
                      ))}
                    </div>
                  )}
                  {result.selected_model && (
                    <>
                      <div className="ds-actions">
                        <button
                          onClick={() =>
                            download(
                              "selected_model.json",
                              JSON.stringify(result.selected_model, null, 2),
                            )
                          }
                        >
                          Download selected model
                        </button>
                        <button
                          onClick={() =>
                            download(
                              `${result.id}.json`,
                              JSON.stringify(result, null, 2),
                            )
                          }
                        >
                          Download complete run
                        </button>
                      </div>
                      <DiagramPanel
                        title={result.selected_model.system_name}
                        subtitle="C4 draft · human review required"
                        views={result.views}
                        model={result.selected_model}
                        selected={selected}
                        highlighted={null}
                        running={false}
                        error={
                          result.views.length
                            ? null
                            : "Diagram preview is unavailable while structural issues remain. The model and findings can still be downloaded."
                        }
                        emptyHint="Diagram source is included in the run evidence."
                        onSelect={setSelected}
                      />
                    </>
                  )}
                  {!result.selected_model && (
                    <p className="ds-help">
                      No combined design was produced. Review each branch’s
                      error and prompt evidence before retrying.
                    </p>
                  )}
                </>
              )}
              {result && tab === "validation" && (
                <>
                  <div className="ds-metrics">
                    <div>
                      <strong>{blocking}</strong>
                      <span>blocking findings</span>
                    </div>
                    <div>
                      <strong>
                        {
                          result.traceability.filter(
                            (r) => r.component_ids.length,
                          ).length
                        }
                        /{result.analysis.requirements.length}
                      </strong>
                      <span>requirements linked to components</span>
                    </div>
                    <div>
                      <strong>{result.correction_rounds}/2</strong>
                      <span>correction rounds</span>
                    </div>
                  </div>
                  <p className="ds-help">
                    A requirement link is traceability evidence, not proof that
                    its behaviour is correctly implemented. Every output remains
                    a draft for human review.
                  </p>
                  {result.findings.map((f, i) => (
                    <div
                      className={`ds-finding ${f.severity === "warning" ? "ds-warning" : ""}`}
                      key={i}
                    >
                      <strong>{f.rule.replaceAll("_", " ")}</strong>
                      <p>{f.message}</p>
                    </div>
                  ))}
                  <div className="ds-table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>Requirement</th>
                          <th>Supporting components</th>
                          <th>Relationships</th>
                        </tr>
                      </thead>
                      <tbody>
                        {result.traceability.map((row) => (
                          <tr key={row.requirement_id}>
                            <td>
                              <strong>{row.requirement_id}</strong>
                              <p>{row.text}</p>
                            </td>
                            <td>{row.component_ids.join(", ") || "Missing"}</td>
                            <td>
                              {row.relationship_ids.join(", ") || "Missing"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
              )}
              {result && tab === "prompts" && (
                <>
                  <p className="ds-help">
                    Exact submitted instructions and inputs, response schema,
                    provider request body, model that answered and returned
                    output. The component inputs differ because each branch
                    builds on its own decomposition.
                  </p>
                  <div className="ds-actions">
                    {["A", "B", "C", "aggregator"].map((b) => (
                      <button
                        key={b}
                        className={evidenceBranch === b ? "active" : ""}
                        onClick={() => setEvidenceBranch(b)}
                      >
                        {NAMES[b] ?? "Aggregator"}
                      </button>
                    ))}
                    <button
                      onClick={() =>
                        download(
                          "Exact_Prompts.txt",
                          promptText(evidence),
                          "text/plain",
                        )
                      }
                    >
                      Download all prompts
                    </button>
                    <button
                      onClick={() =>
                        download(
                          `${result.id}-evidence.json`,
                          JSON.stringify(evidence, null, 2),
                        )
                      }
                    >
                      Download evidence JSON
                    </button>
                  </div>
                  {shownEvidence.map((e, i) => (
                    <details
                      className="ds-prompt"
                      key={`${e.stage}-${i}`}
                      open={i === 0}
                    >
                      <summary>
                        {e.stage.replaceAll("_", " ")} · attempt {e.attempt} ·{" "}
                        {e.actual_model ?? e.requested_model}
                        {e.error ? " · failed" : ""}
                      </summary>
                      <p className="ds-help">
                        Requested: {e.requested_model}
                        <br />
                        Answered: {e.actual_model ?? "No answer"}
                        <br />
                        Prompt SHA-256: {e.prompt_hash}
                        <br />
                        {e.elapsed_ms} ms
                      </p>
                      <button
                        onClick={() => {
                          void navigator.clipboard
                            .writeText(promptText([e]))
                            .then(() => {
                              setCopied(true);
                              setTimeout(() => setCopied(false), 1500);
                            })
                            .catch(() =>
                              setError(
                                "Clipboard unavailable. Use Download all prompts.",
                              ),
                            );
                        }}
                      >
                        {copied ? "Copied" : "Copy this prompt"}
                      </button>
                      {e.messages.map((m, j) => (
                        <div key={j}>
                          <h4>{m.role}</h4>
                          <pre>{m.content}</pre>
                        </div>
                      ))}
                      <h4>Returned output</h4>
                      <pre>{e.response || e.error || "No output"}</pre>
                      <details>
                        <summary>
                          Schema, request settings & token usage
                        </summary>
                        <pre>
                          {JSON.stringify(
                            {
                              response_schema: e.response_schema,
                              request_body: e.request_body,
                              usage: e.usage,
                            },
                            null,
                            2,
                          )}
                        </pre>
                      </details>
                    </details>
                  ))}
                  {!shownEvidence.length && (
                    <p>No calls were recorded for this role.</p>
                  )}
                </>
              )}
            </section>
          </div>
        </div>
        <footer className="ds-footer">
          Functional architecture design · C4 Levels 1–3 · Human review required
        </footer>
      </main>
    </div>
  );
}
