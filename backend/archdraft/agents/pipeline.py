"""The ArchDraft agent graph, built on the ADK 2.x graph Workflow.

The pipeline follows the C4 model's zoom levels (c4model.com): first the System Context and
Containers, then the Components inside each application container.

    START
      -> prepare_input              (code)  keep the requirements in session state
      -> requirements_analyst       (LLM)   requirements, actors, external systems, data
                                            classes, design obligations, open questions
      -> build_container_request    (code)
      -> system_decomposer        (LLM)   C4 levels 1-2: people, external systems,
                                            containers, container relationships
      -> build_component_request    (code)
      -> component_designer         (LLM)   C4 level 3: components with interfaces, their
                                            relationships, one fulfilment per obligation
      -> merge_model                (code)  one hierarchical C4 model
      -> validate_model             (code)  C4 abstraction, notation and traceability rules
           REPAIR -> build_repair_request -> component_reviser (LLM) -> validate_model
           REVIEW -> build_review_request -> component_reviewer (LLM) -> review_router (code)
                       REVISE -> build_revision_request -> component_reviser -> validate
                       ACCEPT -> render_views
           ACCEPT -> render_views   (code)  the views as PlantUML (SVG is rendered by the service)

The analyst, architect/designer and critic correspond to the Requirements Analyst, Component
Synthesizer and Constraint Validator roles of the Agent Garden design. Validation and diagram
generation are code, so they are repeatable and cannot hallucinate.

`build_single_agent` is the v1 comparison (one architect call for the whole model), and
`build_baseline` the naive one-prompt PlantUML diagram.
"""

import dataclasses
import json
import time
from typing import Any

from google.adk import Agent, Context, Event, Workflow
from google.adk.agents.readonly_context import ReadonlyContext
from google.adk.models import BaseLlm, FallbackModel, Gemini
from google.adk.workflow import START, RetryConfig
from google.genai import types

from archdraft.config import (
    PROMPTS_DIR,
    fallback_model_names,
    thinking_level,
    time_budget_seconds,
)
from archdraft.render.plantuml import model_to_puml
from archdraft.schema import (
    C4Model,
    ComponentDesign,
    ContainerModel,
    CriticReport,
    JudgeReport,
    Obligation,
    RequirementsAnalysis,
)
from archdraft.validation.rules import blocking, validate_model

PIPELINE_NAME = "archdraft_pipeline"
SINGLE_AGENT_NAME = "archdraft_single_agent"
ANALYST_NAME = "requirements_analyst"
DECOMPOSER_NAME = "system_decomposer"
COMPONENT_NAME = "component_designer"
REVISER_NAME = "component_reviser"
REVIEWER_NAME = "component_reviewer"
SINGLE_NAME = "c4_architect"
BASELINE_NAME = "naive_baseline"
JUDGE_NAME = "independent_judge"
LLM_AGENT_NAMES = {
    ANALYST_NAME,
    DECOMPOSER_NAME,
    COMPONENT_NAME,
    REVISER_NAME,
    REVIEWER_NAME,
    SINGLE_NAME,
    BASELINE_NAME,
    JUDGE_NAME,
}
DESIGN_AGENT_NAMES = {DECOMPOSER_NAME, COMPONENT_NAME, REVISER_NAME, SINGLE_NAME}

MAX_REPAIRS_PER_ROUND = 1  # deterministic-rule repair, as in the original brief
MAX_REVISIONS = 1  # critic-driven revision rounds
REPAIR = "REPAIR"
REVIEW = "REVIEW"
REVISE = "REVISE"
ACCEPT = "ACCEPT"

# Session state keys. Kept in one place because the service reads them back after a run.
STATE_REQUIREMENTS = "requirements_text"
STATE_ANALYSIS = "analysis"
STATE_CONTAINERS = "container_model"
STATE_MODEL = "model"
STATE_ATTEMPT = "attempt"
STATE_ROUND_ATTEMPTS = "round_attempts"
STATE_ERRORS = "validation_errors"
STATE_HISTORY = "validation_history"
STATE_REVIEW = "review"
STATE_REVIEW_HISTORY = "review_history"
STATE_REVISIONS = "revisions"
STATE_STARTED = "started_at"  # wall-clock seconds when the run started
STATE_DESIGN_STARTED = "design_started_at"
STATE_REWRITE_ESTIMATE = "rewrite_estimate_s"  # how long a full model rewrite should take
STATE_SKIPPED = "skipped_steps"


# Gemini answers 503 "high demand" and 429 during busy periods. Waiting on an overloaded model
# is what made runs take 10+ minutes, so the primary model gets one try and ADK's FallbackModel
# moves the request straight on to GEMINI_FALLBACK_MODEL (when set); each backup gets one quick
# retry. Without a fallback the primary keeps a short retry of its own.
RETRYABLE = [429, 500, 502, 503, 504]
PRIMARY_RETRY = types.HttpRetryOptions(attempts=1, http_status_codes=RETRYABLE)
PRIMARY_ONLY_RETRY = types.HttpRetryOptions(
    attempts=3, initial_delay=2, max_delay=5, http_status_codes=RETRYABLE
)
FALLBACK_RETRY = types.HttpRetryOptions(
    attempts=2, initial_delay=2, max_delay=5, http_status_codes=RETRYABLE
)

# If every model is still overloaded, or the answer does not parse against the schema, ADK
# re-runs the whole agent node once after a short pause.
NODE_RETRY = RetryConfig(
    max_attempts=2,
    initial_delay=3,
    max_delay=10,
    exceptions=["ServerError", "ValidationError", "JSONDecodeError"],
)

# Before the component designer has been timed, a rewrite is assumed to take this share of the
# time budget.
DEFAULT_REWRITE_SHARE = 0.4


def with_retries(model: str | BaseLlm) -> BaseLlm:
    """Wrap a model name in ADK's Gemini class with retries and an optional fallback.

    Stub models used by the tests pass through unchanged."""
    if not isinstance(model, str):
        return model
    backups = [name for name in fallback_model_names() if name != model]
    if not backups:
        return Gemini(model=model, retry_options=PRIMARY_ONLY_RETRY)
    primary = Gemini(model=model, retry_options=PRIMARY_RETRY)
    return FallbackModel(
        models=[primary, *(Gemini(model=name, retry_options=FALLBACK_RETRY) for name in backups)]
    )


def generation_config() -> types.GenerateContentConfig:
    """Thinking level for every agent (GEMINI_THINKING_LEVEL, low by default)."""
    level = types.ThinkingLevel(thinking_level().upper())
    return types.GenerateContentConfig(thinking_config=types.ThinkingConfig(thinking_level=level))


def load_prompt(name: str) -> str:
    """Read a prompt file. Called on every model request, so prompt edits apply without restart."""
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


def _prompt(*names: str) -> Any:
    # An instruction provider (rather than a string) also stops ADK from treating any
    # {braces} a teammate writes in the Markdown files as session-state placeholders.
    def provider(_ctx: ReadonlyContext) -> str:
        return "\n\n---\n\n".join(load_prompt(name) for name in names)

    return provider


def _analysis(ctx: Context) -> RequirementsAnalysis | None:
    raw = ctx.state.get(STATE_ANALYSIS)
    return RequirementsAnalysis.model_validate(raw) if raw else None


def _dump(model: Any) -> str:
    return model.model_dump_json(indent=1)


def _requirements_block(ctx: Context) -> str:
    analysis = _analysis(ctx)
    block = f"## Original requirements\n{ctx.state.get(STATE_REQUIREMENTS, '')}\n"
    if analysis and analysis.obligations:
        obligations = "\n".join(
            f"- {o.id} ({', '.join(o.requirement_ids)}): {o.statement}"
            for o in analysis.obligations
        )
        block += f"\n## Design obligations\n{obligations}\n"
    return block


def _fits_in_budget(ctx: Context) -> bool:
    """Whether a full model rewrite (repair or revision) should still finish inside the time
    budget. Runs without a recorded start time (e.g. the single-agent variant) are not limited."""
    started = ctx.state.get(STATE_STARTED)
    if started is None:
        return True
    budget = time_budget_seconds()
    estimate = ctx.state.get(STATE_REWRITE_ESTIMATE) or budget * DEFAULT_REWRITE_SHARE
    return time.time() - float(started) + float(estimate) <= budget


def _skip(ctx: Context, step: str) -> None:
    elapsed = round(time.time() - float(ctx.state.get(STATE_STARTED, time.time())))
    ctx.state[STATE_SKIPPED] = [
        *ctx.state.get(STATE_SKIPPED, []),
        f"{step} skipped: {elapsed} s into the run, it would not finish within the "
        f"{time_budget_seconds():.0f} s time budget",
    ]


# ---------------------------------------------------------------------------------------------
# Deterministic nodes. Plain functions: ADK wraps each one in a FunctionNode. `ctx` and
# `node_input` are bound by ADK; `node_input` is the previous node's output.
# ---------------------------------------------------------------------------------------------


def prepare_input(ctx: Context, node_input: str) -> str:
    """Keep the original requirements in session state; later nodes and the rules need them."""
    ctx.state[STATE_REQUIREMENTS] = node_input
    ctx.state[STATE_ATTEMPT] = 0
    ctx.state[STATE_ROUND_ATTEMPTS] = 0
    ctx.state[STATE_HISTORY] = []
    ctx.state[STATE_REVIEW_HISTORY] = []
    ctx.state[STATE_REVISIONS] = 0
    ctx.state[STATE_SKIPPED] = []
    ctx.state[STATE_STARTED] = time.time()
    return node_input


def build_container_request(ctx: Context, node_input: RequirementsAnalysis) -> str:
    ctx.state[STATE_ANALYSIS] = json.loads(node_input.model_dump_json())
    return (
        "Model the System Context and the Containers (C4 levels 1 and 2) for this requirements "
        "analysis.\n\n"
        f"## Requirements analysis\n{_dump(node_input)}\n\n" + _requirements_block(ctx)
    )


def build_component_request(ctx: Context, node_input: ContainerModel) -> str:
    ctx.state[STATE_CONTAINERS] = json.loads(node_input.model_dump_json())
    ctx.state[STATE_DESIGN_STARTED] = time.time()
    apps = [
        f"- {c.id}: {c.name} ({c.type}, {c.technology})"
        for c in node_input.containers
        if c.type not in {"database", "queue", "topic", "blob_store", "file_system"}
    ]
    analysis = _analysis(ctx)
    return (
        "Decompose the application containers below into C4 components (level 3), add the "
        "component relationships, and give one fulfilment per design obligation.\n\n"
        "## Application containers to decompose\n" + "\n".join(apps) + "\n\n"
        f"## System context and containers (fixed)\n{_dump(node_input)}\n\n"
        f"## Requirements analysis\n{_dump(analysis) if analysis else '(none)'}\n\n"
        + _requirements_block(ctx)
    )


def merge_model(ctx: Context, node_input: ComponentDesign) -> C4Model:
    """Combine the two design steps into one hierarchical model."""
    if (design_started := ctx.state.get(STATE_DESIGN_STARTED)) is not None:
        # A repair or revision writes out a model of the same size as the component design.
        ctx.state[STATE_REWRITE_ESTIMATE] = time.time() - float(design_started)
    containers = ContainerModel.model_validate(ctx.state[STATE_CONTAINERS])
    relationships = list(containers.relationships)
    taken = {r.id for r in relationships}
    for rel in node_input.relationships:
        if rel.id in taken:  # keep both; ids only need to be unique
            n = 2
            while f"{rel.id}-{n}" in taken:
                n += 1
            rel = rel.model_copy(update={"id": f"{rel.id}-{n}"})
        taken.add(rel.id)
        relationships.append(rel)
    return C4Model(
        system_name=containers.system_name,
        system_description=containers.system_description,
        requirements=containers.requirements,
        people=containers.people,
        external_systems=containers.external_systems,
        containers=containers.containers,
        components=node_input.components,
        relationships=relationships,
        unresolved=containers.unresolved,
        fulfilments=node_input.fulfilments,
    )


def cite_requirements_not_obligations(model: C4Model, obligations: list[Obligation]) -> C4Model:
    """Replace obligation IDs cited in `satisfies` (a common slip) by the obligation's requirements.

    Obligations are derived from requirements, so the translation is exact; it saves a repair
    round that would otherwise only rewrite citations."""
    behind = {o.id.strip().upper(): o.requirement_ids for o in obligations}

    def fix(satisfies: list[str]) -> list[str]:
        cited: list[str] = []
        for rid in satisfies:
            for real in behind.get(rid.strip().upper(), [rid]):
                if real not in cited:
                    cited.append(real)
        return cited

    def owners(m: C4Model) -> list[Any]:
        return [*m.people, *m.external_systems, *m.containers, *m.components, *m.relationships]

    if not any(r.strip().upper() in behind for o in owners(model) for r in o.satisfies):
        return model
    model = model.model_copy(deep=True)
    for owner in owners(model):
        owner.satisfies = fix(owner.satisfies)
    return model


def validate_model_node(ctx: Context, node_input: C4Model) -> Event:
    """Run the C4 rules and choose the next edge. Never calls a model."""
    analysis = _analysis(ctx)
    if analysis:
        node_input = cite_requirements_not_obligations(node_input, analysis.obligations)
    ctx.state[STATE_MODEL] = json.loads(node_input.model_dump_json())
    errors = validate_model(
        node_input,
        ctx.state.get(STATE_REQUIREMENTS),
        analysis.obligations if analysis else None,
    )
    hard = blocking(errors)
    attempt = int(ctx.state.get(STATE_ATTEMPT, 0)) + 1
    round_attempts = int(ctx.state.get(STATE_ROUND_ATTEMPTS, 0)) + 1
    error_dicts = [e.model_dump() for e in errors]
    ctx.state[STATE_ATTEMPT] = attempt
    ctx.state[STATE_ROUND_ATTEMPTS] = round_attempts
    ctx.state[STATE_ERRORS] = error_dicts
    ctx.state[STATE_HISTORY] = [
        *ctx.state.get(STATE_HISTORY, []),
        {
            "attempt": attempt,
            "error_count": len(hard),
            "warning_count": len(errors) - len(hard),
            "errors": error_dicts,
        },
    ]
    repair = hard and round_attempts <= MAX_REPAIRS_PER_ROUND
    if repair and not _fits_in_budget(ctx):
        _skip(ctx, "Repair round")
        repair = False
    if repair:
        route = REPAIR
    elif analysis is not None:
        route = REVIEW
    else:
        route = ACCEPT
    return Event(route=route, output=node_input)


def build_repair_request(ctx: Context, node_input: C4Model) -> str:
    errors = "\n".join(
        f"- [{e['rule']}] {e['message']}"
        for e in ctx.state.get(STATE_ERRORS, [])
        if e.get("severity", "error") == "error"
    )
    return (
        "The model failed automatic C4 validation. Return the complete corrected model.\n\n"
        f"## Problems to fix\n{errors}\n\n"
        f"## Current model\n{_dump(node_input)}\n\n" + _requirements_block(ctx)
    )


def build_review_request(ctx: Context, node_input: C4Model) -> str:
    analysis = _analysis(ctx)
    notes = (
        "\n".join(
            f"- [{e['rule']}, {e.get('severity', 'error')}] {e['message']}"
            for e in ctx.state.get(STATE_ERRORS, [])
        )
        or "- none"
    )
    return (
        "Review this C4 model against the design obligations and the C4 rules.\n\n"
        f"## Requirements analysis and obligations\n{_dump(analysis) if analysis else '(none)'}"
        f"\n\n## Model\n{_dump(node_input)}\n\n"
        f"## Already reported by the automatic rules\n{notes}\n"
    )


def review_router(ctx: Context, node_input: CriticReport) -> Event:
    """Decide whether the critic's findings justify one revision round."""
    revisions = int(ctx.state.get(STATE_REVISIONS, 0))
    statuses = [c.status for c in node_input.obligation_checks]
    severities = [f.severity for f in node_input.findings]
    ctx.state[STATE_REVIEW] = json.loads(node_input.model_dump_json())
    ctx.state[STATE_REVIEW_HISTORY] = [
        *ctx.state.get(STATE_REVIEW_HISTORY, []),
        {
            "round": revisions + 1,
            "met": statuses.count("met"),
            "partial": statuses.count("partial"),
            "missing": statuses.count("missing"),
            "blocking": severities.count("blocking"),
            "major": severities.count("major"),
            "minor": severities.count("minor"),
        },
    ]
    needs_revision = (
        "blocking" in severities
        or "major" in severities
        or "missing" in statuses
        or "partial" in statuses
    )
    model = C4Model.model_validate(ctx.state[STATE_MODEL])
    revise = needs_revision and revisions < MAX_REVISIONS
    if revise and not _fits_in_budget(ctx):
        _skip(ctx, "Revision round")
        revise = False
    route = REVISE if revise else ACCEPT
    return Event(route=route, output=model)


def build_revision_request(ctx: Context, node_input: C4Model) -> str:
    ctx.state[STATE_REVISIONS] = int(ctx.state.get(STATE_REVISIONS, 0)) + 1
    ctx.state[STATE_ROUND_ATTEMPTS] = 0
    review = CriticReport.model_validate(ctx.state.get(STATE_REVIEW, {}))
    unmet = (
        "\n".join(
            f"- {c.obligation_id} is {c.status}: {c.reason}"
            for c in review.obligation_checks
            if c.status != "met"
        )
        or "- none"
    )
    findings = (
        "\n".join(f"- [{f.severity}] {f.problem} Fix: {f.fix}" for f in review.findings) or "- none"
    )
    return (
        "A senior architect reviewed the model. Return the complete revised model, addressing "
        "every unmet obligation and every blocking or major finding with real elements and "
        "relationships, and updating the fulfilments.\n\n"
        f"## Obligations not yet met\n{unmet}\n\n## Review findings\n{findings}\n\n"
        f"## Current model\n{_dump(node_input)}\n\n" + _requirements_block(ctx)
    )


def render_views(ctx: Context, node_input: C4Model) -> dict[str, Any]:
    """Final node: the model, every view as PlantUML, and everything the reviewers found."""
    views = [dataclasses.asdict(diagram) for diagram in model_to_puml(node_input)]
    return {
        "model": json.loads(node_input.model_dump_json()),
        "views": views,
        "validation_errors": ctx.state.get(STATE_ERRORS, []),
        "analysis": ctx.state.get(STATE_ANALYSIS),
        "review": ctx.state.get(STATE_REVIEW),
        "skipped_steps": ctx.state.get(STATE_SKIPPED, []),
    }


# ---------------------------------------------------------------------------------------------
# LLM agents and the graphs.
# ---------------------------------------------------------------------------------------------


def _agent(
    name: str, model: str | BaseLlm, description: str, prompt: Any, schema: type | None
) -> Agent:
    return Agent(
        name=name,
        model=with_retries(model),
        description=description,
        instruction=prompt,
        output_schema=schema,
        retry_config=NODE_RETRY,
        generate_content_config=generation_config() if isinstance(model, str) else None,
    )


def build_requirements_analyst(model: str | BaseLlm) -> Agent:
    return _agent(
        ANALYST_NAME,
        model,
        "Requirements, actors, data classes and C4-checkable design obligations.",
        _prompt(ANALYST_NAME),
        RequirementsAnalysis,
    )


def build_pipeline(model: str | BaseLlm) -> Workflow:
    """The ArchDraft pipeline. Add future agents as nodes in `edges`."""
    analyst = build_requirements_analyst(model)
    containers = _agent(
        DECOMPOSER_NAME,
        model,
        "C4 levels 1-2: context and containers.",
        _prompt(DECOMPOSER_NAME),
        ContainerModel,
    )
    components = _agent(
        COMPONENT_NAME,
        model,
        "C4 level 3: components with interfaces.",
        _prompt(COMPONENT_NAME),
        ComponentDesign,
    )
    reviser = _agent(
        REVISER_NAME,
        model,
        "Applies validation errors and review findings.",
        _prompt(REVISER_NAME),
        C4Model,
    )
    critic = _agent(
        REVIEWER_NAME,
        model,
        "Checks obligations and C4 rules against the model.",
        _prompt(REVIEWER_NAME),
        CriticReport,
    )
    return Workflow(
        name=PIPELINE_NAME,
        description="Requirements -> obligations -> C4 model (context, containers, components) "
        "-> validated and reviewed -> C4 and UML component diagrams in PlantUML.",
        edges=[
            (
                START,
                prepare_input,
                analyst,
                build_container_request,
                containers,
                build_component_request,
                components,
                merge_model,
                validate_model_node,
            ),
            (
                validate_model_node,
                {REPAIR: build_repair_request, REVIEW: build_review_request, ACCEPT: render_views},
            ),
            (build_repair_request, reviser, validate_model_node),
            (build_review_request, critic, review_router),
            (review_router, {REVISE: build_revision_request, ACCEPT: render_views}),
            (build_revision_request, reviser),
        ],
    )


def build_single_agent(model: str | BaseLlm) -> Workflow:
    """v1 for comparison: one architect call returns the whole C4 model, then rules + repair."""
    architect = _agent(
        SINGLE_NAME,
        model,
        "Whole C4 model in one call.",
        _prompt(DECOMPOSER_NAME, COMPONENT_NAME),
        C4Model,
    )
    reviser = _agent(
        REVISER_NAME, model, "Applies validation errors.", _prompt(REVISER_NAME), C4Model
    )
    return Workflow(
        name=SINGLE_AGENT_NAME,
        description="v1: one architect agent for the whole C4 model, validated and repaired once.",
        edges=[
            (START, prepare_input, architect, validate_model_node),
            (validate_model_node, {REPAIR: build_repair_request, ACCEPT: render_views}),
            (build_repair_request, reviser, validate_model_node),
        ],
    )


def build_baseline(model: str | BaseLlm) -> Workflow:
    """The naive comparison: one prompt, straight to PlantUML, no schema, no validation."""
    naive = _agent(
        BASELINE_NAME,
        model,
        "One naive prompt for a PlantUML component diagram.",
        _prompt("baseline"),
        None,
    )
    return Workflow(name="archdraft_baseline", edges=[(START, naive)])


def build_judge(model: str | BaseLlm) -> Workflow:
    """Independent examiner used only for evaluation."""
    judge = _agent(
        JUDGE_NAME,
        model,
        "Grades PlantUML diagrams against obligations and the C4 review checklist.",
        _prompt("judge"),
        JudgeReport,
    )
    return Workflow(name="archdraft_judge", edges=[(START, judge)])


def build_analyst_only(model: str | BaseLlm) -> Workflow:
    """Just the analyst, to get obligations for judging runs that have none."""
    return Workflow(name="archdraft_analyst", edges=[(START, build_requirements_analyst(model))])
