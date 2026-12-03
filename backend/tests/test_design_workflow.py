"""Contract/concurrency checks for the functional-only design workflow; no live APIs."""

import asyncio
import json
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from typing import Any
from unittest.mock import patch
from urllib.error import HTTPError

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from archdraft import config
from archdraft.api import app
from archdraft.design import engine
from archdraft.design.contracts import Aggregation, ComponentPage, DesignRequest, PromptEvidence
from archdraft.design.providers import ModelConfig, ModelFailure, ProviderClient, fingerprint
from archdraft.schema import C4Model, ContainerModel

SOURCE = "FR-01: Users can search records.\nFR-02: Users can update records."


def fixture_model() -> C4Model:
    refs = ["FR-01", "FR-02"]

    def rel(rid: str, source: str, target: str, interface: str | None = None) -> dict[str, Any]:
        return {
            "id": rid,
            "source": source,
            "target": target,
            "description": "Reads from and writes records using"
            if target == "db"
            else "Searches and updates records using",
            "technology": "SQL/TCP" if target == "db" else "JSON/HTTPS",
            "satisfies": refs,
            "operation": "reads_writes" if target == "db" else "calls",
            "interface_id": interface,
        }

    return C4Model.model_validate(
        {
            "system_name": "Records",
            "system_description": "Searches and updates records.",
            "requirements": [
                {"id": "FR-01", "text": "Users can search records.", "kind": "functional"},
                {"id": "FR-02", "text": "Users can update records.", "kind": "functional"},
            ],
            "people": [
                {
                    "id": "user",
                    "name": "User",
                    "description": "Searches and updates records.",
                    "satisfies": refs,
                }
            ],
            "external_systems": [],
            "containers": [
                {
                    "id": "web",
                    "name": "Records Browser",
                    "type": "spa",
                    "technology": "React",
                    "description": "Displays record search and edit forms.",
                    "satisfies": refs,
                },
                {
                    "id": "api",
                    "name": "Records API",
                    "type": "api",
                    "technology": "Python FastAPI",
                    "description": "Handles record queries and updates.",
                    "satisfies": refs,
                },
                {
                    "id": "db",
                    "name": "Records Database",
                    "type": "database",
                    "technology": "PostgreSQL",
                    "description": "Persists records.",
                    "satisfies": refs,
                },
            ],
            "components": [
                {
                    "id": "records",
                    "container_id": "api",
                    "name": "Records Service",
                    "technology": "Python service",
                    "description": "Searches and updates records.",
                    "satisfies": refs,
                    "provides": [
                        {
                            "id": "records-interface",
                            "name": "Records API",
                            "operations": ["search(query)", "update(id, value)"],
                        }
                    ],
                }
            ],
            "relationships": [
                rel("r1", "user", "system"),
                rel("r2", "user", "web"),
                rel("r3", "web", "api"),
                rel("r4", "api", "db"),
                rel("r5", "web", "records", "records-interface"),
                rel("r6", "records", "db"),
            ],
            "unresolved": [],
            "fulfilments": [],
        }
    )


@pytest.fixture(autouse=True)
def local_setup(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    for key in ["GOOGLE_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY"]:
        monkeypatch.setenv(key, "test-secret-" + key)
    monkeypatch.setattr(engine, "render_views", lambda views: views)


class FakeClient:
    def __init__(self, fail: str | None = None, invalid: bool = False) -> None:
        self.started: set[str] = set()
        self.completed: set[str] = set()
        self.inputs: list[list[dict[str, str]]] = []
        self.fail = fail
        self.invalid = invalid
        self.aggregations = 0

    async def call(
        self,
        cfg: ModelConfig,
        branch: str,
        stage: str,
        messages: list[dict[str, str]],
        output: type[BaseModel],
        evidence: list[PromptEvidence],
    ) -> BaseModel:
        evidence.append(
            PromptEvidence(
                branch=branch,
                stage=stage,
                requested_model=cfg.model,
                actual_model=cfg.model,
                attempt=1,
                prompt_hash=fingerprint(messages),
                messages=messages,
                response_schema=output.model_json_schema(),
                request_body={},
            )
        )
        model = fixture_model()
        if stage == "decomposition":
            self.started.add(branch)
            self.inputs.append(deepcopy(messages))
            # No branch may continue until all three initial calls have started.
            for _ in range(20):
                if len(self.started) == 3:
                    break
                await asyncio.sleep(0)
            assert len(self.started) == 3
            if self.fail == branch:
                raise ModelFailure("Simulated provider failure")
            raw = model.model_dump()
            raw["relationships"] = raw["relationships"][:4]
            return ContainerModel.model_validate(raw)
        if stage == "components":
            self.completed.add(branch)
            return ComponentPage(
                components=model.components,
                relationships=model.relationships[4:],
                fulfilments=[],
                complete=True,
            )
        assert self.completed == {"A", "B", "C"}, "Aggregator started before the barrier"
        if stage == "aggregation":
            self.aggregations += 1
            if self.invalid:
                model.relationships[-1].target = "missing-store"
                return Aggregation(
                    strategy="reconcile", rationale="Merge", decisions=[], model=model
                )
            return Aggregation(
                strategy="select",
                selected_branch="B",
                rationale="Coherent functional paths.",
                decisions=[],
            )
        model.relationships[-1].target = "missing-store"
        return model


def test_parallel_prompts_barrier_validation_and_persistence() -> None:
    client = FakeClient()
    result = asyncio.run(engine.generate(DesignRequest(requirements_text=SOURCE), client=client))
    assert len(client.inputs) == 3 and client.inputs[0] == client.inputs[1] == client.inputs[2]
    assert result.status == "ready_for_review"
    assert result.selected_model == fixture_model()
    assert result.aggregation.selected_branch == "B"
    assert all(row.component_ids == ["records"] for row in result.traceability)
    assert engine.load(result.id).model_dump() == result.model_dump()
    assert len(engine.history()) == 1


def test_failed_branch_preserves_other_candidates_without_aggregation() -> None:
    client = FakeClient(fail="B")
    result = asyncio.run(engine.generate(DesignRequest(requirements_text=SOURCE), client=client))
    assert result.status == "incomplete" and result.aggregation is None
    assert client.aggregations == 0
    assert [c.status for c in result.candidates] == ["complete", "failed", "complete"]
    assert result.candidates[1].evidence and engine.load(result.id)


def test_invalid_aggregation_has_bounded_corrections_and_remains_a_draft() -> None:
    result = asyncio.run(
        engine.generate(DesignRequest(requirements_text=SOURCE), client=FakeClient(invalid=True))
    )
    assert result.correction_rounds == 2
    assert result.status == "needs_revision"
    assert any(f.severity == "error" for f in result.findings)
    assert len(result.aggregator_evidence) == 3


def test_functional_input_contract_rejects_nfr_duplicates_and_mismatched_analysis() -> None:
    for text in ["NFR-01: Search must be fast.", "Users can search.", "FR-01: One\nFR-01: Two"]:
        with pytest.raises(ValueError):
            engine.prepare(DesignRequest(requirements_text=text))
    request = DesignRequest(requirements_text=SOURCE)
    analysis = engine.prepare(request)
    analysis.requirements[0].text = "Changed source"
    with pytest.raises(ValueError, match="match the source"):
        engine.prepare(request.model_copy(update={"merged_analysis": analysis}))


def test_stream_api_progress_and_saved_run(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeClient()
    monkeypatch.setattr(engine, "ProviderClient", lambda: fake)
    client = TestClient(app)
    response = client.post("/api/design/generate/stream", json={"requirements_text": SOURCE})
    assert response.status_code == 200
    events = [json.loads(line) for line in response.text.splitlines()]
    assert any(e.get("branch") == "A" and e.get("status") == "running" for e in events)
    data = events[-1]["result"]
    assert client.get("/api/design/runs/" + data["id"]).json()["status"] == "ready_for_review"
    assert client.get("/api/design/runs/not-an-id").status_code == 404
    assert "test-secret" not in client.get("/api/design/health").text
    assert (
        client.post(
            "/api/design/generate/stream", json={"requirements_text": "NFR-01: Fast."}
        ).status_code
        == 422
    )


def test_gemini_fallback_keeps_same_prompt_and_records_actual_model() -> None:
    calls = []

    def post(url: str, headers: dict[str, str], body: dict[str, Any]) -> dict[str, Any]:
        calls.append((url, body))
        if "/gemini-3.8-flash:" in url:
            raise HTTPError(url, 503, "Busy", {}, BytesIO())
        return {
            "modelVersion": "gemini-3.5-flash-lite",
            "candidates": [
                {
                    "finishReason": "STOP",
                    "content": {"parts": [{"text": fixture_model().model_dump_json()}]},
                }
            ],
        }

    evidence = []
    messages = [{"role": "system", "content": "shared"}, {"role": "user", "content": SOURCE}]
    cfg = ModelConfig("gemini", "gemini-3.8-flash", "GOOGLE_API_KEY", ("gemini-3.5-flash-lite",))
    with patch("archdraft.design.providers._post", post):
        result = asyncio.run(ProviderClient().call(cfg, "A", "design", messages, C4Model, evidence))
    assert result == fixture_model() and len(calls) == 2
    assert evidence[0].prompt_hash == evidence[1].prompt_hash
    assert evidence[1].actual_model == "gemini-3.5-flash-lite"
    assert evidence[0].error == "gemini returned HTTP 503"
    assert "test-secret" not in json.dumps([e.model_dump() for e in evidence])


def test_truncated_provider_outputs_are_rejected() -> None:
    response = {
        "model": "qwen/test",
        "choices": [
            {"finish_reason": "length", "message": {"content": fixture_model().model_dump_json()}}
        ],
    }
    cfg = ModelConfig("groq", "qwen/test", "GROQ_API_KEY")
    evidence = []
    with (
        patch("archdraft.design.providers._post", return_value=response),
        pytest.raises(ModelFailure),
    ):
        asyncio.run(
            ProviderClient().call(
                cfg,
                "B",
                "design",
                [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}],
                C4Model,
                evidence,
            )
        )
    assert len(evidence) == 2 and all(e.error for e in evidence)


def test_compact_schema_preserves_required_fields_named_description() -> None:
    from archdraft.design.providers import compact_schema, retry_delay

    schema = compact_schema(ContainerModel.model_json_schema())
    for definition in schema.get("$defs", {}).values():
        assert set(definition.get("required", [])) <= set(definition.get("properties", {}))
    assert "description" in schema["$defs"]["Container"]["properties"]
    assert retry_delay({}, "Please try again in 18.5s.") == 19.0
    assert retry_delay({"Retry-After": "24"}, "") == 24.5
    assert retry_delay({"Retry-After": "600"}, "") == 60.0


def test_component_pages_are_assembled_before_aggregation() -> None:
    class PagedClient(FakeClient):
        async def call(
            self,
            cfg: ModelConfig,
            branch: str,
            stage: str,
            messages: list[dict[str, str]],
            output: type[BaseModel],
            evidence: list[PromptEvidence],
        ) -> BaseModel:
            if stage == "components":
                first = await super().call(cfg, branch, stage, messages, output, evidence)
                self.completed.discard(branch)
                return ComponentPage(
                    components=first.components, relationships=[], fulfilments=[], complete=False
                )
            if stage == "components_page_2":
                self.completed.add(branch)
                return ComponentPage(
                    components=[],
                    relationships=fixture_model().relationships[4:],
                    fulfilments=[],
                    complete=True,
                )
            return await super().call(cfg, branch, stage, messages, output, evidence)

    result = asyncio.run(
        engine.generate(DesignRequest(requirements_text=SOURCE), client=PagedClient())
    )
    assert result.status == "ready_for_review"
    assert result.selected_model == fixture_model()


def test_cancellation_stops_parallel_branches_without_saving_a_result() -> None:
    class WaitingClient(FakeClient):
        async def call(
            self,
            cfg: ModelConfig,
            branch: str,
            stage: str,
            messages: list[dict[str, str]],
            output: type[BaseModel],
            evidence: list[PromptEvidence],
        ) -> BaseModel:
            self.started.add(branch)
            await asyncio.Event().wait()
            raise AssertionError("Unreachable")

    async def cancel() -> None:
        fake = WaitingClient()
        task = asyncio.create_task(
            engine.generate(DesignRequest(requirements_text=SOURCE), client=fake)
        )
        for _ in range(100):
            if len(fake.started) == 3:
                break
            await asyncio.sleep(0.001)
        assert len(fake.started) == 3
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancel())
    assert engine.history() == []


def test_repeated_token_bucket_limits_wait_before_retrying() -> None:
    from unittest.mock import AsyncMock

    response = {
        "model": "qwen/test",
        "choices": [
            {"finish_reason": "stop", "message": {"content": fixture_model().model_dump_json()}}
        ],
    }

    def limited() -> HTTPError:
        return HTTPError(
            "https://api.groq.com",
            429,
            "limited",
            {},
            BytesIO(b'{"error":{"message":"Please try again in 20s."}}'),
        )

    evidence = []
    with (
        patch("archdraft.design.providers._post", side_effect=[limited(), limited(), response]),
        patch("archdraft.design.providers.asyncio.sleep", new_callable=AsyncMock) as sleep,
    ):
        result = asyncio.run(
            ProviderClient().call(
                ModelConfig("groq", "qwen/test", "GROQ_API_KEY"),
                "B",
                "components",
                [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}],
                C4Model,
                evidence,
            )
        )
    assert result == fixture_model()
    assert len(evidence) == 3 and sleep.await_count == 2
    assert evidence[-1].actual_model == "qwen/test"
