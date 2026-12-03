"""Public contracts for the independent architecture-design module."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from archdraft.schema import (
    C4Model,
    Component,
    ComponentDesign,
    ContainerModel,
    Relationship,
    RequirementsAnalysis,
)
from archdraft.service import DiagramView
from archdraft.validation.rules import ValidationError

Style = Literal["Modular Monolith", "Microservices", "Event-Driven", "Serverless"]


class DesignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requirements_text: str = Field(min_length=1, max_length=60_000)
    system_name: str = Field(default="My system", min_length=1, max_length=160)
    architecture_style: Style = "Modular Monolith"
    merged_analysis: RequirementsAnalysis | None = None


class PromptEvidence(BaseModel):
    branch: str
    stage: str
    requested_model: str
    actual_model: str | None = None
    attempt: int
    prompt_hash: str
    messages: list[dict[str, str]]
    response_schema: dict[str, Any]
    request_body: dict[str, Any]
    response: str = ""
    usage: dict[str, Any] = Field(default_factory=dict)
    elapsed_ms: int = 0
    error: str | None = None


class Candidate(BaseModel):
    branch: str
    provider: str
    requested_model: str
    actual_models: list[str] = Field(default_factory=list)
    status: Literal["complete", "failed"] = "failed"
    container_model: ContainerModel | None = None
    model: C4Model | None = None
    findings: list[ValidationError] = Field(default_factory=list)
    error: str | None = None
    evidence: list[PromptEvidence] = Field(default_factory=list)


class ComponentPage(ComponentDesign):
    components: list[Component] = Field(max_length=1)
    relationships: list[Relationship] = Field(max_length=3)
    complete: bool = Field(description="True only when the accumulated pages complete Level 3.")


class Decision(BaseModel):
    description: str
    requirement_ids: list[str]
    source_branches: list[Literal["A", "B", "C"]]


class Aggregation(BaseModel):
    strategy: Literal["select", "reconcile"]
    selected_branch: Literal["A", "B", "C"] | None = None
    rationale: str
    decisions: list[Decision]
    model: C4Model | None = None

    @model_validator(mode="after")
    def coherent_strategy(self) -> "Aggregation":
        if self.strategy == "select" and (self.selected_branch is None or self.model is not None):
            raise ValueError(
                "Select requires a branch and model=null; its candidate is reused intact."
            )
        if self.strategy == "reconcile" and (
            self.model is None or self.selected_branch is not None
        ):
            raise ValueError("Reconcile requires a full model and selected_branch=null.")
        return self


class TraceRow(BaseModel):
    requirement_id: str
    text: str
    component_ids: list[str]
    relationship_ids: list[str]


class DesignResult(BaseModel):
    id: str
    created_at: str
    status: Literal["ready_for_review", "needs_revision", "incomplete"]
    input: DesignRequest
    analysis: RequirementsAnalysis
    candidates: list[Candidate]
    aggregation: Aggregation | None = None
    aggregator_evidence: list[PromptEvidence] = Field(default_factory=list)
    selected_model: C4Model | None = None
    findings: list[ValidationError] = Field(default_factory=list)
    traceability: list[TraceRow] = Field(default_factory=list)
    views: list[DiagramView] = Field(default_factory=list)
    correction_rounds: int = 0
    error: str | None = None
    elapsed_ms: int = 0
