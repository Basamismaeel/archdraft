"""Concurrent design branches, an all-results barrier, aggregation and deterministic checks."""

import asyncio
import json
import operator
import re
import secrets
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph

from archdraft import config
from archdraft.design.contracts import (
    Aggregation,
    Candidate,
    ComponentPage,
    DesignRequest,
    DesignResult,
    TraceRow,
)
from archdraft.design.providers import (
    ModelConfig,
    ModelFailure,
    ProviderClient,
    check_configuration,
    compact_schema,
    configurations,
    prompt_messages,
    redact,
)
from archdraft.render.plantuml import model_to_puml
from archdraft.schema import (
    C4Model,
    ComponentDesign,
    ContainerModel,
    Requirement,
    RequirementsAnalysis,
)
from archdraft.service import DiagramView, render_views
from archdraft.validation.rules import ValidationError, blocking, validate_model

Progress = Callable[[dict[str, Any]], Awaitable[None]]
PROMPTS = Path(__file__).parent / "prompts"


class DesignState(TypedDict):
    candidates: Annotated[list[Candidate], operator.add]
    result: DesignResult | None


def prompt(name: str) -> str:
    return (PROMPTS / f"{name}.md").read_text()


def prepare(request: DesignRequest) -> RequirementsAnalysis:
    if re.search(r"\bNFR[-_ ]?\d+\b", request.requirements_text, re.I):
        raise ValueError(
            "This design module accepts functional requirements only. Remove NFR entries."
        )
    rows: list[tuple[str, str]] = []
    for line in request.requirements_text.strip().splitlines():
        line = line.strip()
        if not line:
            continue
        match = re.match(r"^(?:[-*]\s*)?(FR-\d+)\s*[:.)-]?\s*(.+)$", line, re.I)
        if match:
            rows.append((match[1].upper(), match[2]))
        elif rows:
            rid, text = rows[-1]
            rows[-1] = (rid, text + "\n" + line)
        else:
            raise ValueError(
                "Start each functional requirement with an ID, for example FR-01: Users can search."
            )
    if not rows or len({r[0] for r in rows}) != len(rows):
        raise ValueError("Provide at least one functional requirement with unique FR identifiers.")
    requirements = [Requirement(id=rid, text=text, kind="functional") for rid, text in rows]
    analysis = request.merged_analysis
    if analysis is not None:
        expected = {r.id: r.text for r in requirements}
        if any(r.kind != "functional" for r in analysis.requirements):
            raise ValueError("The merged analysis must contain functional requirements only.")
        if {r.id: r.text for r in analysis.requirements} != expected:
            raise ValueError(
                "Merged analysis IDs and requirement text must match "
                "the source requirements exactly."
            )
        known = set(expected)
        if any(not set(o.requirement_ids) <= known for o in analysis.obligations):
            raise ValueError("Merged analysis obligations reference unknown requirements.")
        return analysis
    # This is an input contract adapter, not a replacement requirements-analysis agent.
    return RequirementsAnalysis(
        system_name=request.system_name,
        system_description="Draft from supplied functional requirements.",
        requirements=requirements,
        actors=[],
        external_systems=[],
        data_classes=[],
        obligations=[],
        ambiguities=[],
    )


def model_findings(
    model: C4Model, request: DesignRequest, analysis: RequirementsAnalysis
) -> list[ValidationError]:
    findings = validate_model(model, request.requirements_text, analysis.obligations)
    expected = {r.id: r.text for r in analysis.requirements}
    actual = {r.id: r.text for r in model.requirements}
    if (
        expected != actual
        or len(model.requirements) != len(expected)
        or any(r.kind != "functional" for r in model.requirements)
    ):
        findings.append(
            ValidationError(
                rule="source_requirements",
                message=(
                    "Model requirements must preserve the original functional IDs and exact text."
                ),
            )
        )
    component_refs = {rid for c in model.components for rid in c.satisfies}
    for rid in expected.keys() - component_refs:
        findings.append(
            ValidationError(
                rule="component_traceability",
                requirement_id=rid,
                message=f"{rid} has no supporting Level 3 component.",
            )
        )
    for item in model.unresolved:
        findings.append(
            ValidationError(
                rule="unresolved_function", requirement_id=item.requirement_id, message=item.reason
            )
        )
    return findings


def combine(containers: ContainerModel, components: ComponentDesign) -> C4Model:
    # Conflicting IDs must fail validation, not be silently renamed without fixing endpoints.
    return C4Model(
        **containers.model_dump(),
        components=components.components,
        fulfilments=components.fulfilments,
    ).model_copy(update={"relationships": [*containers.relationships, *components.relationships]})


async def generate(
    request: DesignRequest, progress: Progress | None = None, client: ProviderClient | None = None
) -> DesignResult:
    started = time.monotonic()
    analysis = prepare(request)
    configs = configurations()
    check_configuration(configs)
    client = client or ProviderClient()

    async def emit(branch: str, stage: str, status: str, **extra: Any) -> None:
        if progress:
            await progress(
                {"type": "progress", "branch": branch, "stage": stage, "status": status, **extra}
            )

    common = {
        "original_requirements": [r.model_dump() for r in analysis.requirements],
        "merged_analysis": analysis.model_dump(),
        "architecture_style": request.architecture_style,
    }
    decomposition = prompt_messages(
        prompt("decomposition"), common, compact_schema(ContainerModel.model_json_schema())
    )

    async def branch(letter: str, cfg: ModelConfig) -> Candidate:
        candidate = Candidate(branch=letter, provider=cfg.provider, requested_model=cfg.model)
        try:
            await emit(letter, "decomposition", "running")
            containers = await client.call(
                cfg, letter, "decomposition", decomposition, ContainerModel, candidate.evidence
            )
            containers = ContainerModel.model_validate(containers)
            candidate.container_model = containers
            expected = {r.id: r.text for r in analysis.requirements}
            if (
                {r.id: r.text for r in containers.requirements} != expected
                or len(containers.requirements) != len(expected)
                or any(r.kind != "functional" for r in containers.requirements)
            ):
                raise ModelFailure(
                    "Decomposition changed or omitted original functional requirements."
                )
            await emit(letter, "decomposition", "complete")
            accumulated = ComponentDesign(components=[], relationships=[], fulfilments=[])
            for page_number in range(1, 11):
                messages = prompt_messages(
                    prompt("components"),
                    {
                        **common,
                        "container_model": containers.model_dump(),
                        "previous_design": accumulated.model_dump(),
                        "page": page_number,
                    },
                    compact_schema(ComponentPage.model_json_schema()),
                )
                await emit(letter, "components", "running", round=page_number)
                page = await client.call(
                    cfg,
                    letter,
                    "components" if page_number == 1 else f"components_page_{page_number}",
                    messages,
                    ComponentPage,
                    candidate.evidence,
                )
                page = ComponentPage.model_validate(page)
                additions = 0
                for field, identifier in [
                    ("components", "id"),
                    ("relationships", "id"),
                    ("fulfilments", "obligation_id"),
                ]:
                    target = getattr(accumulated, field)
                    existing = {getattr(item, identifier): item for item in target}
                    for item in getattr(page, field):
                        item_id = getattr(item, identifier)
                        if item_id in existing:
                            if item != existing[item_id]:
                                raise ModelFailure(
                                    "Conflicting identifiers in component pages: " + item_id
                                )
                        else:
                            target.append(item)
                            existing[item_id] = item
                            additions += 1
                if page.complete:
                    break
                if not additions:
                    raise ModelFailure("Component paging made no progress.")
            else:
                raise ModelFailure("Component design exceeded the ten-page budget.")
            candidate.model = combine(containers, accumulated)
            candidate.findings = model_findings(candidate.model, request, analysis)
            candidate.status = "complete"
            await emit(
                letter,
                "components",
                "complete",
                blocking_findings=len(blocking(candidate.findings)),
            )
        except Exception as exc:
            candidate.error = redact(str(exc))[:800]
            await emit(letter, "branch", "failed", detail=candidate.error)
        candidate.actual_models = list(
            dict.fromkeys(e.actual_model for e in candidate.evidence if e.actual_model)
        )
        return candidate

    async def aggregate(state: DesignState) -> dict[str, DesignResult]:
        candidates = sorted(state["candidates"], key=lambda c: c.branch)
        result = DesignResult(
            id="design-" + secrets.token_hex(8),
            created_at=datetime.now(UTC).isoformat(timespec="seconds"),
            status="incomplete",
            input=request,
            analysis=analysis,
            candidates=list(candidates),
        )
        if any(c.status != "complete" for c in candidates):
            result.error = (
                "Aggregation did not run because at least one design branch failed. "
                "Successful candidates and prompts are preserved."
            )
        else:
            try:
                await emit("aggregator", "aggregation", "running")
                messages = prompt_messages(
                    prompt("aggregation"),
                    {
                        **common,
                        "candidates": [
                            {
                                "branch": c.branch,
                                "model": c.model.model_dump(),
                                "validation_findings": [f.model_dump() for f in c.findings],
                            }
                            for c in candidates
                            if c.model
                        ],
                    },
                    compact_schema(Aggregation.model_json_schema()),
                )
                response = await client.call(
                    configs["A"],
                    "aggregator",
                    "aggregation",
                    messages,
                    Aggregation,
                    result.aggregator_evidence,
                )
                result.aggregation = Aggregation.model_validate(response)
                if result.aggregation.strategy == "select":
                    result.selected_model = next(
                        c.model
                        for c in candidates
                        if c.branch == result.aggregation.selected_branch
                    )
                else:
                    result.selected_model = result.aggregation.model
                assert result.selected_model is not None
                known = {r.id for r in analysis.requirements}
                if any(not set(d.requirement_ids) <= known for d in result.aggregation.decisions):
                    raise ModelFailure("Aggregator decisions reference unknown requirement IDs.")
                result.findings = model_findings(result.selected_model, request, analysis)
                await emit("aggregator", "aggregation", "complete")
                # Two bounded corrections; ATAM and a final judge are outside this module.
                for round_number in range(1, 3):
                    if not blocking(result.findings):
                        break
                    await emit("aggregator", "correction", "running", round=round_number)
                    correction = prompt_messages(
                        prompt("correction"),
                        {
                            **common,
                            "draft": result.selected_model.model_dump(),
                            "findings": [f.model_dump() for f in blocking(result.findings)],
                            "required_context_connections": [
                                {"source": match[1], "target": match[2]}
                                for finding in result.findings
                                if finding.rule == "context_relationship"
                                if (
                                    match := re.search(
                                        r"No System Context relationship (\S+) -> (\S+),",
                                        finding.message,
                                    )
                                )
                            ],
                        },
                        compact_schema(C4Model.model_json_schema()),
                    )
                    revised = await client.call(
                        configs["A"],
                        "aggregator",
                        f"correction_{round_number}",
                        correction,
                        C4Model,
                        result.aggregator_evidence,
                    )
                    result.correction_rounds = round_number
                    result.selected_model = C4Model.model_validate(revised)
                    result.findings = model_findings(result.selected_model, request, analysis)
                    await emit("aggregator", "correction", "complete", round=round_number)
                result.status = (
                    "needs_revision" if blocking(result.findings) else "ready_for_review"
                )
            except Exception as exc:
                result.error = redact(str(exc))[:800]
                result.status = "needs_revision" if result.selected_model else "incomplete"
                await emit("aggregator", "aggregation", "failed", detail=result.error)
        if result.selected_model is not None:
            for req in analysis.requirements:
                result.traceability.append(
                    TraceRow(
                        requirement_id=req.id,
                        text=req.text,
                        component_ids=[
                            c.id for c in result.selected_model.components if req.id in c.satisfies
                        ],
                        relationship_ids=[
                            r.id
                            for r in result.selected_model.relationships
                            if req.id in r.satisfies
                        ],
                    )
                )
            try:
                views = [
                    DiagramView(
                        id=v.id, kind=v.kind, title=v.title, scope_id=v.scope_id, puml=v.puml
                    )
                    for v in model_to_puml(result.selected_model)
                ]
                result.views = await asyncio.to_thread(render_views, views)
            except (KeyError, ValueError) as exc:
                result.findings.append(
                    ValidationError(
                        rule="diagram_generation",
                        severity="warning",
                        message="Diagram preview needs a structurally consistent draft: "
                        + redact(str(exc)),
                    )
                )
            await emit(
                "validation",
                "validation",
                result.status,
                blocking_findings=len(blocking(result.findings)),
            )
        result.elapsed_ms = int((time.monotonic() - started) * 1000)
        save(result)
        return {"result": result}

    def node_for(
        letter: str, cfg: ModelConfig
    ) -> Callable[[DesignState], Awaitable[dict[str, Any]]]:
        async def execute(_state: DesignState) -> dict[str, Any]:
            return {"candidates": [await branch(letter, cfg)]}

        return execute

    graph = StateGraph(DesignState)
    for letter, cfg in configs.items():
        graph.add_node(letter, node_for(letter, cfg))
        graph.add_edge(START, letter)
    graph.add_node("aggregate", aggregate)
    graph.add_edge(["A", "B", "C"], "aggregate")
    graph.add_edge("aggregate", END)
    output = await graph.compile().ainvoke({"candidates": [], "result": None})
    return DesignResult.model_validate(output["result"])


def run_dir() -> Path:
    path = config.DATA_DIR / "design_runs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def save(result: DesignResult) -> None:
    destination = run_dir() / (result.id + ".json")
    temp = destination.with_suffix(".tmp")
    temp.write_text(redact(result.model_dump_json(indent=2)))
    temp.replace(destination)


def load(run_id: str) -> DesignResult | None:
    if not re.fullmatch(r"design-[a-f0-9]{16}", run_id):
        return None
    path = run_dir() / (run_id + ".json")
    return DesignResult.model_validate_json(path.read_text()) if path.is_file() else None


def history() -> list[dict[str, Any]]:
    rows = []
    for path in run_dir().glob("design-*.json"):
        try:
            data = json.loads(path.read_text())
            rows.append(
                {
                    "id": data["id"],
                    "created_at": data["created_at"],
                    "status": data["status"],
                    "system_name": data["analysis"]["system_name"],
                }
            )
        except (ValueError, OSError, KeyError, TypeError):
            continue
    return sorted(rows, key=lambda r: r["created_at"], reverse=True)[:100]
