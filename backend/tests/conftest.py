"""Shared fixtures: the banking C4 model split into each agent's answer, and an offline stub LLM.
No test calls a live API."""

from collections.abc import AsyncGenerator, Iterator
from pathlib import Path

import pytest
from google.adk.models import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types

from archdraft import config
from archdraft.schema import (
    C4Model,
    ComponentDesign,
    ContainerModel,
    CriticReport,
    Fulfilment,
    JudgeReport,
    NotationCheck,
    ObligationCheck,
    RequirementsAnalysis,
)
from tests.c4_fixtures import BANKING_REQUIREMENTS, banking_model

__all__ = ["BANKING_REQUIREMENTS"]

BASELINE_PUML = """Here is the diagram:
```plantuml
@startuml
[Web App] --> [API]
[API] --> [Database]
@enduml
```
"""


def banking_analysis() -> RequirementsAnalysis:
    model = banking_model()
    return RequirementsAnalysis.model_validate(
        {
            "system_name": model.system_name,
            "system_description": model.system_description,
            "requirements": [r.model_dump() for r in model.requirements],
            "actors": ["Personal Banking Customer"],
            "external_systems": ["Mainframe Banking System", "E-mail System"],
            "data_classes": [
                {
                    "name": "credentials and access logs",
                    "requirement_ids": ["FR-03"],
                    "characteristics": "small, relational, transactional",
                    "personal_data": True,
                }
            ],
            "obligations": [
                {
                    "id": "OB-01",
                    "requirement_ids": ["NFR-01"],
                    "category": "integration",
                    "statement": "Account data is read from the mainframe through one facade.",
                },
                {
                    "id": "OB-02",
                    "requirement_ids": ["FR-04"],
                    "category": "integration",
                    "statement": "Password reset e-mails are sent through the e-mail system.",
                },
            ],
            "ambiguities": [
                {
                    "requirement_id": "FR-04",
                    "issue": "How long is a reset link valid?",
                    "assumption": "24 hours.",
                }
            ],
        }
    )


def banking_with_fulfilments() -> C4Model:
    model = banking_model()
    model.fulfilments = [
        Fulfilment(
            obligation_id="OB-01",
            element_ids=["facade", "mainframe"],
            relationship_ids=["r14"],
            explanation="The facade is the only component that calls the mainframe.",
        ),
        Fulfilment(
            obligation_id="OB-02",
            element_ids=["mailer", "email"],
            relationship_ids=["r15"],
            explanation="The e-mail component sends resets via SMTP.",
        ),
    ]
    return model


def container_answer() -> ContainerModel:
    """The container architect's half of the banking model (levels 1 and 2)."""
    model = banking_model()
    component_ids = {c.id for c in model.components}
    return ContainerModel(
        system_name=model.system_name,
        system_description=model.system_description,
        requirements=model.requirements,
        people=model.people,
        external_systems=model.external_systems,
        containers=model.containers,
        relationships=[
            r
            for r in model.relationships
            if r.source not in component_ids and r.target not in component_ids
        ],
        unresolved=[],
    )


def component_answer() -> ComponentDesign:
    """The component designer's half of the banking model (level 3)."""
    model = banking_with_fulfilments()
    component_ids = {c.id for c in model.components}
    return ComponentDesign(
        components=model.components,
        relationships=[
            r for r in model.relationships if r.source in component_ids or r.target in component_ids
        ],
        fulfilments=model.fulfilments,
    )


def critic_report(status: str = "met", findings: int = 0) -> CriticReport:
    return CriticReport.model_validate(
        {
            "obligation_checks": [
                {"obligation_id": "OB-01", "status": status, "reason": "facade -> mainframe"},
                {"obligation_id": "OB-02", "status": "met", "reason": "mailer -> email"},
            ],
            "findings": [
                {
                    "severity": "major",
                    "requirement_ids": ["NFR-01"],
                    "element_ids": ["accounts"],
                    "problem": "Accounts controller bypasses the facade.",
                    "fix": "Route all mainframe calls through the facade.",
                }
            ]
            * findings,
        }
    )


def judge_report() -> JudgeReport:
    return JudgeReport(
        obligation_checks=[
            ObligationCheck(obligation_id="OB-01", status="met", reason="facade"),
            ObligationCheck(obligation_id="OB-02", status="partial", reason="mailer"),
        ],
        notation_checks=[
            NotationCheck(item="Does the diagram have a title?", passed=True, note="yes"),
            NotationCheck(item="Does every arrow have a label?", passed=False, note="no"),
        ],
        unjustified_elements=[],
        illogical_connections=[],
    )


class StubLlm(BaseLlm):
    """Answers as whichever agent is asking, chosen by the requested output schema.

    `responses` maps a schema class name (or "text" for agents without a schema) to the answers
    to give in order; the last answer repeats. Every request is recorded."""

    responses: dict[str, list[str]] = {}
    requests: list[LlmRequest] = []

    def requests_for(self, schema: str) -> list[LlmRequest]:
        return [r for r in self.requests if _schema_name(r) == schema]

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        self.requests.append(llm_request)
        name = _schema_name(llm_request)
        answers = self.responses[name]
        text = answers[min(len(self.requests_for(name)), len(answers)) - 1]
        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text=text)]))


def _schema_name(request: LlmRequest) -> str:
    schema = request.config.response_schema
    return schema.__name__ if isinstance(schema, type) else "text"


def stub_answers(
    containers: list[str] | None = None,
    components: list[str] | None = None,
    revisions: list[str] | None = None,
    critics: list[str] | None = None,
    baseline: str = BASELINE_PUML,
) -> dict[str, list[str]]:
    return {
        "RequirementsAnalysis": [banking_analysis().model_dump_json()],
        "ContainerModel": containers or [container_answer().model_dump_json()],
        "ComponentDesign": components or [component_answer().model_dump_json()],
        "C4Model": revisions or [banking_with_fulfilments().model_dump_json()],
        "CriticReport": critics or [critic_report().model_dump_json()],
        "JudgeReport": [judge_report().model_dump_json()],
        "text": [baseline],
    }


@pytest.fixture
def model() -> C4Model:
    return banking_with_fulfilments()


@pytest.fixture
def tmp_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    yield tmp_path
