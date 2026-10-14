"""The data contracts between the agents, the validator, the diagram views and the UI.

The architecture is one hierarchical C4 model (c4model.com/abstractions):

    software system  ─contains→  containers (applications and data stores)
    container        ─contains→  components (functionality behind an interface, same process)
    people and external software systems sit around the system

Relationships are stored at each level the architect describes: system level (a person or
external system and the software system as a whole, whose id is "system"), container level and
component level. The diagram views derive implied relationships from the detailed ones, and the
validator checks that the levels agree, so the System Context, Container and Component diagrams
are consistent with each other.

Field descriptions are sent to the model as part of each response schema, so they double as
instructions.
"""

from typing import Literal

from pydantic import BaseModel, Field

# The software system as a whole, as a relationship endpoint at the System Context level.
SYSTEM_ID = "system"

SATISFIES = Field(
    description='IDs of the requirements that make this necessary, e.g. ["FR-03", "NFR-01"].'
)


class Requirement(BaseModel):
    id: str = Field(description="FR-nn for functional, NFR-nn for non-functional.")
    text: str = Field(description="The requirement text, verbatim from the input.")
    kind: Literal["functional", "non_functional"]


class Unresolved(BaseModel):
    requirement_id: str
    reason: str = Field(description="Why no element could be justified for this requirement.")


# ---------------------------------------------------------------------------------------------
# C4 elements
# ---------------------------------------------------------------------------------------------


class Person(BaseModel):
    id: str = Field(description='Lowercase slug, unique in the whole model, e.g. "buyer".')
    name: str = Field(description='A user role, e.g. "Buyer", "Dealer", "Moderator".')
    description: str = Field(description="One sentence: who they are and what they want.")
    satisfies: list[str] = SATISFIES


class ExternalSystem(BaseModel):
    id: str = Field(description='Lowercase slug, unique in the whole model, e.g. "stripe".')
    name: str = Field(description='e.g. "Stripe", "Vehicle History Provider".')
    description: str = Field(description="One sentence: what it does for this system.")
    satisfies: list[str] = SATISFIES


ContainerType = Literal[
    "web_app",  # server-side web application
    "spa",  # single-page application running in the browser
    "mobile_app",
    "desktop_app",
    "api",  # server-side API application
    "worker",  # background / batch / console application
    "function",  # a serverless function
    "database",  # a database schema
    "queue",  # one message queue
    "topic",  # one pub/sub topic
    "blob_store",  # object storage or CDN content store, e.g. an S3 bucket
    "file_system",
]
DATA_CONTAINER_TYPES = {"database", "queue", "topic", "blob_store", "file_system"}
SERVER_CONTAINER_TYPES = {"web_app", "api", "worker", "function"}
CLIENT_CONTAINER_TYPES = {"spa", "mobile_app", "desktop_app"}


class Container(BaseModel):
    id: str = Field(description='Lowercase slug, unique in the whole model, e.g. "listing-api".')
    name: str = Field(description='e.g. "Marketplace API", "Listings Database", "listing-events".')
    type: ContainerType = Field(
        description=(
            "What kind of C4 container: an application (web_app, spa, mobile_app, desktop_app, "
            "api, worker, function) or a data store (database, queue, topic, blob_store, "
            "file_system). Each queue or topic is its own container; a message broker is not."
        )
    )
    technology: str = Field(
        description='One concrete technology, e.g. "PostgreSQL 16"; never alternatives.'
    )
    description: str = Field(description="One sentence: its key responsibility.")
    satisfies: list[str] = SATISFIES


class Interface(BaseModel):
    id: str = Field(
        description='Lowercase slug, unique in the whole model, e.g. "i-listing-search".'
    )
    name: str = Field(description='e.g. "Listing Search API", "IPaymentGateway".')
    operations: list[str] = Field(
        description='The operations it offers, e.g. ["search(filters)", "getListing(id)"].'
    )


class Component(BaseModel):
    id: str = Field(
        description='Lowercase slug, unique in the whole model, e.g. "search-controller".'
    )
    container_id: str = Field(description="The id of the application container it runs in.")
    name: str = Field(description='e.g. "Listing Search Controller", "Payment Gateway Facade".')
    technology: str = Field(
        description=(
            'One implementation construct, e.g. "Spring REST Controller", "NestJS service"; '
            "never alternatives."
        )
    )
    description: str = Field(description="One sentence: the responsibility it encapsulates.")
    provides: list[Interface] = Field(
        description="Interfaces this component offers to others (UML provided interfaces)."
    )
    satisfies: list[str] = SATISFIES


class Relationship(BaseModel):
    id: str = Field(description='Lowercase slug, unique, e.g. "search-controller-to-index".')
    source: str = Field(
        description=(
            'id of the element that depends on, calls or sends to the target; "system" means '
            "the software system as a whole (System Context level only)."
        )
    )
    target: str = Field(
        description='id of the element being used or receiving; "system" as for source.'
    )
    description: str = Field(
        description=(
            'A specific verb phrase that reads correctly from source to target, e.g. "Searches '
            'listings in", "Publishes listing-created events to". Never just "Uses" or "Calls".'
        )
    )
    technology: str | None = Field(
        default=None,  # ADK drops null fields from model output, so absent must mean None
        description=(
            'Protocol or mechanism, e.g. "JSON/HTTPS", "SQL/TCP", "AMQP". Required between '
            "containers and to external systems; null only for in-process calls between "
            "components of the same container."
        ),
    )
    operation: Literal["calls", "reads", "writes", "reads_writes", "publishes", "consumes"] = Field(
        description=(
            "reads / writes / reads_writes for data stores; publishes / consumes for queues and "
            "topics; calls for applications, components and external systems."
        )
    )
    interface_id: str | None = Field(
        default=None,
        description="If the target is a component: the id of the interface of it that is used.",
    )
    satisfies: list[str] = SATISFIES


class Fulfilment(BaseModel):
    obligation_id: str = Field(description="OB-nn from the requirements analysis.")
    element_ids: list[str] = Field(description="Elements that together fulfil the obligation.")
    relationship_ids: list[str] = Field(description="Relationships that carry the data or calls.")
    explanation: str = Field(description="One or two sentences: how the design meets it.")


class ContainerModel(BaseModel):
    """Output of the container architect: C4 levels 1 and 2."""

    system_name: str
    system_description: str = Field(description="One sentence: what the software system does.")
    requirements: list[Requirement]
    people: list[Person]
    external_systems: list[ExternalSystem]
    containers: list[Container]
    relationships: list[Relationship] = Field(
        description=(
            'System Context level (each person -> "system", "system" -> each external system it '
            'uses, each external system that calls in -> "system"), then Container level '
            "(between people, external systems and containers)."
        )
    )
    unresolved: list[Unresolved]


class ComponentDesign(BaseModel):
    """Output of the component designer: C4 level 3 for every application container."""

    components: list[Component]
    relationships: list[Relationship] = Field(
        description=(
            "Relationships with at least one component end: between components, from "
            "components to data stores, other containers or external systems, and from people "
            "or other containers into components."
        )
    )
    fulfilments: list[Fulfilment] = Field(
        description="One entry per design obligation, naming the elements that meet it."
    )


class C4Model(BaseModel):
    """The complete model: every view is derived from this."""

    system_name: str
    system_description: str
    requirements: list[Requirement]
    people: list[Person]
    external_systems: list[ExternalSystem]
    containers: list[Container]
    components: list[Component]
    relationships: list[Relationship]
    unresolved: list[Unresolved]
    fulfilments: list[Fulfilment] = Field(default_factory=list)


# ---------------------------------------------------------------------------------------------
# Requirements analysis (output of the requirements_analyst agent).
# ---------------------------------------------------------------------------------------------


class DataClass(BaseModel):
    name: str = Field(description='A kind of data the system keeps, e.g. "deposit payments".')
    requirement_ids: list[str]
    characteristics: str = Field(
        description="Volume, access pattern, consistency, retention: what decides its store."
    )
    personal_data: bool = Field(description="True if it holds data about identifiable people.")


class Obligation(BaseModel):
    id: str = Field(description="OB-01, OB-02, ...")
    requirement_ids: list[str]
    category: Literal[
        "data_store",
        "data_flow",
        "integration",
        "security",
        "performance",
        "availability",
        "compliance",
        "functional_path",
    ]
    statement: str = Field(
        description=(
            "A concrete design obligation a reviewer can check on the C4 diagrams, e.g. "
            '"Every container holding personal data is reached by a component that erases it '
            'on account deletion."'
        )
    )


class Ambiguity(BaseModel):
    requirement_id: str
    issue: str = Field(description="What is unclear or missing.")
    assumption: str = Field(description="The assumption the design makes until it is resolved.")


class RequirementsAnalysis(BaseModel):
    system_name: str
    system_description: str
    requirements: list[Requirement]
    actors: list[str] = Field(description="User roles named or implied by the requirements.")
    external_systems: list[str] = Field(
        description="Third-party systems the requirements name or clearly imply."
    )
    data_classes: list[DataClass]
    obligations: list[Obligation]
    ambiguities: list[Ambiguity]


# ---------------------------------------------------------------------------------------------
# Review (output of the component_reviewer agent and of the independent judge).
# ---------------------------------------------------------------------------------------------


class ObligationCheck(BaseModel):
    obligation_id: str
    status: Literal["met", "partial", "missing"]
    reason: str = Field(description="One sentence naming the elements or flows that decide it.")


class Finding(BaseModel):
    severity: Literal["blocking", "major", "minor"]
    requirement_ids: list[str]
    element_ids: list[str]
    problem: str
    fix: str = Field(description="A concrete change to the model.")


class CriticReport(BaseModel):
    obligation_checks: list[ObligationCheck]
    findings: list[Finding]


class NotationCheck(BaseModel):
    item: str = Field(description="The checklist question, e.g. 'Does every arrow have a label?'")
    passed: bool
    note: str = Field(description="One sentence: what decided it.")


class JudgeReport(BaseModel):
    obligation_checks: list[ObligationCheck]
    notation_checks: list[NotationCheck] = Field(
        description="One entry per item of the C4 diagram review checklist given in the prompt."
    )
    unjustified_elements: list[str] = Field(
        description="Names of elements that no requirement needs."
    )
    illogical_connections: list[str] = Field(
        description=(
            'Connections that no requirement needs or that point the wrong way, as "A -> B".'
        )
    )
