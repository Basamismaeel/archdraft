"""Runs the real ADK graphs end to end with a stub model: no network, no API key."""

import asyncio
import json
from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse

from archdraft import service, storage
from archdraft.agents.pipeline import cite_requirements_not_obligations
from archdraft.render import svg
from tests.conftest import (
    BANKING_REQUIREMENTS,
    StubLlm,
    banking_analysis,
    banking_with_fulfilments,
    component_answer,
    critic_report,
    stub_answers,
)

JAR = svg.available() is None


def use_stub(monkeypatch: pytest.MonkeyPatch, **answers: object) -> StubLlm:
    stub = StubLlm(model="stub", responses=stub_answers(**answers))  # type: ignore[arg-type]
    monkeypatch.setattr(service, "resolve_model", lambda: stub)
    return stub


def text_of(request: object) -> str:
    return "".join(p.text or "" for c in request.contents for p in c.parts or [])  # type: ignore[attr-defined]


def generic_label_components() -> str:
    """The component designer's answer with one vague label: fails validation."""
    design = component_answer()
    design.relationships[0].description = "Uses"
    return design.model_dump_json()


def test_clean_run_follows_the_c4_levels(
    monkeypatch: pytest.MonkeyPatch, tmp_data_dir: Path
) -> None:
    stub = use_stub(monkeypatch)
    result = asyncio.run(service.generate(BANKING_REQUIREMENTS, "pipeline"))

    assert [n.node for n in result.timings.nodes] == [
        "prepare_input",
        "requirements_analyst",
        "build_container_request",
        "system_decomposer",
        "build_component_request",
        "component_designer",
        "merge_model",
        "validate_model_node",
        "build_review_request",
        "component_reviewer",
        "review_router",
        "render_views",
    ]
    assert result.llm_calls == 4
    assert [e for e in result.validation_errors if e.severity == "error"] == []
    assert result.model is not None and len(result.model.components) == 6
    assert [v.id for v in result.views] == [
        "context",
        "container",
        "component-api",
        "uml",
        "uml-api",
    ]
    assert (
        result.views[2].title == "Component diagram for Internet Banking System - API Application"
    )
    assert result.notation.percent == 100.0
    assert result.coverage.percent == 100.0
    if JAR:
        assert all(v.svg and 'href="#el-' in v.svg and v.error is None for v in result.views)
    # Each step receives what it needs.
    assert "OB-02" in text_of(stub.requests_for("ContainerModel")[0])
    component_request = text_of(stub.requests_for("ComponentDesign")[0])
    assert "- api: API Application (api, Java and Spring MVC)" in component_request
    assert "- db:" not in component_request  # data stores are not decomposed
    assert '"components"' in text_of(stub.requests_for("CriticReport")[0])
    saved = json.loads((tmp_data_dir / f"{result.id}.json").read_text())
    assert saved["views"][0]["puml"].startswith("@startuml")
    assert storage.list_projects()[0].id == result.id


def test_rule_repair_then_critic_revision(
    monkeypatch: pytest.MonkeyPatch, tmp_data_dir: Path
) -> None:
    good = banking_with_fulfilments().model_dump_json()
    stub = use_stub(
        monkeypatch,
        components=[generic_label_components()],
        revisions=[good, good],
        critics=[
            critic_report(status="partial", findings=1).model_dump_json(),
            critic_report().model_dump_json(),
        ],
    )
    result = asyncio.run(service.generate(BANKING_REQUIREMENTS, "pipeline"))

    # generic label -> rule repair (reviser) -> critic asks for a revision (reviser) -> accepted
    assert len(stub.requests_for("C4Model")) == 2
    assert len(stub.requests_for("CriticReport")) == 2
    assert [a.error_count > 0 for a in result.validation_history] == [True, False, False]
    assert [r.partial for r in result.review_history] == [1, 0]
    repair, revision = (text_of(r) for r in stub.requests_for("C4Model"))
    assert "specific_label" in repair and "FR-04: Customers can reset" in repair
    assert "Accounts controller bypasses the facade." in revision
    assert "OB-01 is partial" in revision


def test_only_one_revision_round(monkeypatch: pytest.MonkeyPatch, tmp_data_dir: Path) -> None:
    stub = use_stub(monkeypatch, critics=[critic_report(status="missing").model_dump_json()])
    result = asyncio.run(service.generate(BANKING_REQUIREMENTS, "pipeline"))
    assert len(stub.requests_for("CriticReport")) == 2
    assert [r.missing for r in result.review_history] == [1, 1]  # still reported, not hidden


def test_rewrites_are_skipped_when_the_time_budget_is_spent(
    monkeypatch: pytest.MonkeyPatch, tmp_data_dir: Path
) -> None:
    monkeypatch.setenv("ARCHDRAFT_TIME_BUDGET_S", "0")
    stub = use_stub(
        monkeypatch,
        components=[generic_label_components()],
        critics=[critic_report(status="partial", findings=1).model_dump_json()],
    )
    result = asyncio.run(service.generate(BANKING_REQUIREMENTS, "pipeline"))

    # No repair and no revision, but the critic still reviewed the model and the errors stay.
    assert len(stub.requests_for("C4Model")) == 0
    assert len(stub.requests_for("CriticReport")) == 1
    assert result.review is not None and [r.partial for r in result.review_history] == [1]
    assert any(e.severity == "error" for e in result.validation_errors)
    assert [s.split(":")[0] for s in result.skipped_steps] == [
        "Repair round skipped",
        "Revision round skipped",
    ]


def test_agents_think_at_the_configured_level(monkeypatch: pytest.MonkeyPatch) -> None:
    from google.genai import types

    from archdraft.agents import pipeline
    from archdraft.config import ConfigError

    monkeypatch.delenv("GEMINI_THINKING_LEVEL", raising=False)
    agent = pipeline.build_requirements_analyst("gemini-test")
    assert agent.generate_content_config is not None
    thinking = agent.generate_content_config.thinking_config
    assert thinking is not None and thinking.thinking_level == types.ThinkingLevel.LOW
    monkeypatch.setenv("GEMINI_THINKING_LEVEL", "high")
    assert pipeline.generation_config().thinking_config.thinking_level == types.ThinkingLevel.HIGH  # type: ignore[union-attr]
    monkeypatch.setenv("GEMINI_THINKING_LEVEL", "extreme")
    with pytest.raises(ConfigError):
        pipeline.generation_config()


def test_merge_keeps_both_relationships_when_ids_collide(
    monkeypatch: pytest.MonkeyPatch, tmp_data_dir: Path
) -> None:
    design = component_answer()
    design.relationships[0].id = "r1"  # the container architect already used r1
    use_stub(monkeypatch, components=[design.model_dump_json()])
    result = asyncio.run(service.generate(BANKING_REQUIREMENTS, "pipeline"))
    ids = [r.id for r in result.model.relationships]  # type: ignore[union-attr]
    assert "r1" in ids and "r1-2" in ids


def test_single_agent_is_one_call_plus_repair(
    monkeypatch: pytest.MonkeyPatch, tmp_data_dir: Path
) -> None:
    broken = banking_with_fulfilments()
    broken.containers[3].technology = ""
    stub = use_stub(
        monkeypatch,
        revisions=[broken.model_dump_json(), banking_with_fulfilments().model_dump_json()],
    )
    result = asyncio.run(service.generate(BANKING_REQUIREMENTS, "single_agent"))
    assert len(stub.requests_for("C4Model")) == 2  # architect, then one repair
    assert result.analysis is None and result.review is None
    assert [v.kind for v in result.views] == ["context", "container", "component", "uml", "uml"]


def test_baseline_extracts_plantuml_and_measures_it(
    monkeypatch: pytest.MonkeyPatch, tmp_data_dir: Path
) -> None:
    stub = use_stub(monkeypatch)
    result = asyncio.run(service.generate(BANKING_REQUIREMENTS, "baseline"))
    assert stub.requests[0].config.response_schema is None
    assert result.model is None
    assert [v.kind for v in result.views] == ["baseline"]
    assert result.views[0].puml.startswith("@startuml") and "Here is" not in result.views[0].puml
    assert result.stats.components == 3 and result.stats.relationships == 2
    assert result.notation.percent == 0.0
    assert result.coverage.total == 5 and result.coverage.covered == 0
    if JAR:
        assert result.views[0].svg and result.views[0].error is None


def test_judge_grades_runs_against_shared_obligations(
    monkeypatch: pytest.MonkeyPatch, tmp_data_dir: Path
) -> None:
    stub = use_stub(monkeypatch)
    pipeline = asyncio.run(service.generate(BANKING_REQUIREMENTS, "pipeline"))
    baseline = asyncio.run(service.generate(BANKING_REQUIREMENTS, "baseline"))
    grades = asyncio.run(service.judge_saved([pipeline.id, baseline.id]))

    assert grades[pipeline.id].score == 75.0  # 1 met + 1 partial of 2
    assert grades[pipeline.id].notation_score == 50.0
    assert grades[baseline.id].obligations_from == f"analysis of run {pipeline.id}"
    assert len(stub.requests_for("RequirementsAnalysis")) == 1  # analyst not called again
    judged = [text_of(r) for r in stub.requests_for("JudgeReport")]
    assert any("!include <C4/C4_Component>" in t for t in judged)
    assert any("[Web App] --> [API]" in t for t in judged)
    assert json.loads((tmp_data_dir / f"{baseline.id}.json").read_text())["judgement"]


def test_overloaded_model_is_retried_at_node_level(
    monkeypatch: pytest.MonkeyPatch, tmp_data_dir: Path
) -> None:
    from google.adk.workflow import RetryConfig
    from google.genai import errors as genai_errors

    from archdraft.agents import pipeline

    monkeypatch.setattr(
        pipeline,
        "NODE_RETRY",
        RetryConfig(max_attempts=3, initial_delay=0.01, max_delay=0.01, exceptions=["ServerError"]),
    )

    class FlakyStub(StubLlm):
        failures: int = 1

        async def generate_content_async(
            self, llm_request: LlmRequest, stream: bool = False
        ) -> AsyncGenerator[LlmResponse, None]:
            if self.failures:
                self.failures -= 1
                raise genai_errors.ServerError(503, {"error": {"message": "high demand"}})
            async for response in super().generate_content_async(llm_request, stream):
                yield response

    stub = FlakyStub(model="stub", responses=stub_answers())
    monkeypatch.setattr(service, "resolve_model", lambda: stub)
    result = asyncio.run(service.generate(BANKING_REQUIREMENTS, "pipeline"))
    assert result.analysis is not None and result.review is not None


def test_rendering_without_plantuml_keeps_the_source(
    monkeypatch: pytest.MonkeyPatch, tmp_data_dir: Path
) -> None:
    monkeypatch.setattr(svg, "available", lambda: "PlantUML is not installed. Run setup.")
    use_stub(monkeypatch)
    result = asyncio.run(service.generate(BANKING_REQUIREMENTS, "pipeline"))
    assert all(v.svg is None and v.error and v.puml for v in result.views)


def test_obligation_ids_cited_as_requirements_are_translated() -> None:
    model = banking_with_fulfilments()
    model.components[4].satisfies = ["OB-01"]  # the facade cites the obligation, not NFR-01
    fixed = cite_requirements_not_obligations(model, banking_analysis().obligations)
    assert fixed.components[4].satisfies == ["NFR-01"]
    assert model.components[4].satisfies == ["OB-01"]  # the input is not changed
