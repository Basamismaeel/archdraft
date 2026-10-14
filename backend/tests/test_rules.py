from archdraft.schema import C4Model, Component, Container, Interface, Relationship, Unresolved
from archdraft.validation.rules import (
    blocking,
    normalise_requirement_id,
    requirement_ids_in_text,
    validate_model,
)
from tests.c4_fixtures import BANKING_REQUIREMENTS, relationship
from tests.conftest import banking_analysis


def rules_of(model: C4Model, severity: str | None = None) -> list[str]:
    return [
        e.rule
        for e in validate_model(model, BANKING_REQUIREMENTS, banking_analysis().obligations)
        if severity is None or e.severity == severity
    ]


def rel(
    rid: str,
    source: str,
    target: str,
    description: str = "Reads listings from",
    technology: str | None = "SQL",
    operation: str = "calls",
) -> Relationship:
    return Relationship(
        id=rid,
        source=source,
        target=target,
        description=description,
        technology=technology,
        operation=operation,
        satisfies=["FR-01"],
    )  # type: ignore[arg-type]


def container(cid: str, ctype: str) -> Container:
    return Container(
        id=cid,
        name=cid,
        type=ctype,
        technology="Tech",
        description="Does a thing.",  # type: ignore[arg-type]
        satisfies=["FR-01"],
    )


def test_the_banking_example_has_no_errors(model: C4Model) -> None:
    assert rules_of(model, "error") == []
    # Simon Brown's web app only serves static files: flagged, but only as a warning.
    assert rules_of(model, "warning").count("container_has_components") == 3


def test_ids_must_be_unique(model: C4Model) -> None:
    model.components[1].id = "signin"
    assert "unique_id" in rules_of(model, "error")


def test_relationship_endpoints_must_exist(model: C4Model) -> None:
    relationship(model, "r1").target = "ghost"
    assert "relationship_endpoint" in rules_of(model, "error")


def test_components_cannot_live_in_a_data_store(model: C4Model) -> None:
    model.components[0].container_id = "db"
    assert "component_container" in rules_of(model, "error")


def test_an_api_without_components_is_an_error(model: C4Model) -> None:
    model.containers.append(container("worker", "worker"))
    model.relationships.append(rel("w", "worker", "db", "Writes audit entries to", "SQL", "writes"))
    issues = validate_model(model)
    assert any(
        e.rule == "container_has_components" and e.element_id == "worker" and e.severity == "error"
        for e in issues
    )


def test_a_broker_drawn_as_one_container_is_flagged(model: C4Model) -> None:
    model.containers.append(container("bus", "queue"))
    model.containers[-1].name = "Event Bus"
    assert "queue_per_container" in rules_of(model, "warning")


def test_every_element_needs_a_description(model: C4Model) -> None:
    model.components[0].description = ""
    assert "description_present" in rules_of(model, "error")


def test_containers_and_components_need_a_technology(model: C4Model) -> None:
    model.containers[3].technology = " "
    model.components[2].technology = ""
    assert rules_of(model, "error").count("technology_present") == 2


def test_generic_labels_are_rejected(model: C4Model) -> None:
    relationship(model, "r6").description = "Uses"
    issues = [e for e in validate_model(model) if e.rule == "specific_label"]
    assert [e.element_id for e in issues] == ["r6"]


def test_cross_process_relationships_need_a_protocol(model: C4Model) -> None:
    relationship(model, "r13").technology = None  # security component -> database
    assert "relationship_technology" in rules_of(model, "error")


def test_in_process_and_person_relationships_need_no_protocol(model: C4Model) -> None:
    # r9 (signin -> security, same container) and r2 (customer -> spa) have no technology.
    assert "relationship_technology" not in rules_of(model)


def test_data_stores_must_be_written_and_queues_published_and_consumed(model: C4Model) -> None:
    relationship(model, "r13").operation = "reads"
    relationship(model, "c3").operation = "reads"
    model.containers.append(container("listing-events", "queue"))
    model.relationships += [
        rel(
            "pub", "security", "listing-events", "Publishes sign-in events to", "AMQP", "publishes"
        ),
        rel("pub2", "api", "listing-events", "Publishes sign-in events to", "AMQP", "publishes"),
    ]
    issues = [e for e in validate_model(model) if e.rule == "datastore_fed"]
    assert {e.element_id for e in issues} == {"db", "listing-events"}
    assert any("no consumer" in e.message for e in issues)


def test_interface_must_be_provided_by_the_target(model: C4Model) -> None:
    relationship(model, "r5").interface_id = "i-accounts"  # spa -> signin, wrong interface
    relationship(model, "r13").interface_id = "i-security"  # security -> db: no component
    issues = [e for e in validate_model(model) if e.rule == "interface_reference"]
    assert {e.element_id for e in issues} == {"r5", "r13"}


def test_component_calls_into_another_application_name_the_interface(model: C4Model) -> None:
    view = Component(
        id="spa-accounts-view",
        name="Accounts View",
        container_id="spa",
        technology="Angular component",
        description="Shows the customer's account summaries.",
        provides=[],
        satisfies=["FR-01"],
    )
    model.components.append(view)
    model.relationships.append(rel("v1", "spa-accounts-view", "api", "Requests summaries from"))
    issues = [e for e in validate_model(model) if e.rule == "cross_container_interface"]
    assert [e.element_id for e in issues] == ["v1"]

    fixed = relationship(model, "v1")
    fixed.target, fixed.interface_id = "accounts", model.components[1].provides[0].id
    assert not [e for e in validate_model(model) if e.rule == "cross_container_interface"]


def test_isolated_elements_are_warned(model: C4Model) -> None:
    model.containers.append(container("cache", "database"))
    issues = validate_model(model)
    assert any(e.rule == "isolated_element" and e.element_id == "cache" for e in issues)


def test_traceability_rules(model: C4Model) -> None:
    model.components[0].satisfies = []
    relationship(model, "r1").satisfies = ["FR-99"]
    rules = rules_of(model, "error")
    assert {"element_traced", "known_requirement_id"} <= set(rules)


def test_every_requirement_is_cited_or_unresolved(model: C4Model) -> None:
    for owner in [
        *model.people,
        *model.external_systems,
        *model.containers,
        *model.components,
        *model.relationships,
    ]:
        owner.satisfies = [r for r in owner.satisfies if r != "FR-02"] or ["FR-01"]
    assert "requirement_accounted_for" in rules_of(model, "error")
    model.unresolved.append(Unresolved(requirement_id="FR-02", reason="No payment rail named."))
    assert "requirement_accounted_for" not in rules_of(model)


def test_dropped_input_requirements_are_caught(model: C4Model) -> None:
    model.requirements = model.requirements[:-1]
    assert "input_requirement_kept" in rules_of(model, "error")


def test_obligations_must_be_addressed_by_real_parts(model: C4Model) -> None:
    model.fulfilments[1].element_ids = ["ghost"]
    model.fulfilments[1].relationship_ids = []
    rules = rules_of(model, "error")
    assert "obligation_addressed" in rules and "fulfilment_reference" in rules


def test_warnings_never_block(model: C4Model) -> None:
    model.containers.append(container("cache", "database"))
    model.relationships += [
        rel("c", "security", "cache", "Caches sessions in", "RESP", "writes"),
        rel("c-api", "api", "cache", "Caches sessions in", "RESP", "writes"),
    ]
    issues = validate_model(model)
    assert issues and all(e.severity == "warning" for e in issues)
    assert blocking(issues) == []


def test_requirement_id_helpers() -> None:
    assert normalise_requirement_id("nfr-3") == "NFR-03"
    assert requirement_ids_in_text("intro FR-09\nFR-1: a\n - NFR-02 b\nFR-01 again") == [
        "FR-01",
        "NFR-02",
    ]


def test_new_component_with_interface_is_valid(model: C4Model) -> None:
    model.components.append(
        Component(
            id="audit",
            container_id="api",
            name="Audit Logger",
            technology="Spring Bean",
            description="Records security events.",
            satisfies=["FR-03"],
            provides=[Interface(id="i-audit", name="IAuditLog", operations=["record(e)"])],
        )
    )
    model.relationships.append(
        rel("a1", "security", "audit", "Records sign-in events with", None, "calls")
    )
    model.relationships[-1].interface_id = "i-audit"
    assert rules_of(model, "error") == []


def test_every_actor_interaction_has_a_system_context_relationship(model: C4Model) -> None:
    model.relationships = [r for r in model.relationships if r.id != "s2"]  # system -> mainframe
    issues = [e for e in validate_model(model) if e.rule == "context_relationship"]
    assert len(issues) == 1 and issues[0].severity == "error"
    assert "system -> mainframe" in issues[0].message


def test_a_system_context_relationship_must_be_backed_by_containers(model: C4Model) -> None:
    model.people.append(model.people[0].model_copy(update={"id": "auditor", "name": "Auditor"}))
    model.relationships.append(rel("s9", "auditor", "system", "Audits payments using", None))
    issues = [e for e in validate_model(model) if e.rule == "context_relationship"]
    assert [e.element_id for e in issues] == ["s9"]


def test_system_relationships_only_connect_actors(model: C4Model) -> None:
    model.relationships.append(rel("bad", "api", "system", "Reports health to", "HTTPS"))
    issues = [e for e in validate_model(model) if e.rule == "relationship_endpoint"]
    assert [e.element_id for e in issues] == ["bad"]


def test_the_system_id_is_reserved(model: C4Model) -> None:
    model.containers[0].id = "system"
    assert any("reserved" in e.message for e in validate_model(model) if e.rule == "unique_id")


def test_component_relationships_imply_container_relationships(model: C4Model) -> None:
    model.relationships = [r for r in model.relationships if r.id != "c4"]  # api -> mainframe
    issues = [e for e in validate_model(model) if e.rule == "container_relationship"]
    assert len(issues) == 1 and "api -> mainframe" in issues[0].message


def test_container_relationships_into_a_decomposed_container_are_realised(model: C4Model) -> None:
    model.relationships.append(
        rel("c9", "web-app", "api", "Checks service health of", "JSON/HTTPS")
    )
    issues = [e for e in validate_model(model) if e.rule == "container_relationship"]
    assert [e.element_id for e in issues] == ["c9"]  # no API component receives it


def test_technology_alternatives_are_warned(model: C4Model) -> None:
    model.components[3].technology = "Spring Security / AOP Handler"
    model.containers[4].technology = "PostgreSQL or MySQL"
    issues = [e for e in validate_model(model) if e.rule == "technology_choice"]
    assert {e.element_id for e in issues} == {"security", "db"}
    assert all(e.severity == "warning" for e in issues)
