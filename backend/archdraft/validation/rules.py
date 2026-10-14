"""Deterministic checks on a C4 model. No LLM calls in this module, ever.

The rules come from three places:

- the C4 abstractions (c4model.com/abstractions): components live inside application
  containers, data stores have no components, each queue/topic is its own container;
- the C4 notation rules and review checklist (c4model.com/diagrams/notation, /checklist): every
  element has a description, containers and components have a technology, every relationship has
  a specific label and a technology when it crosses a process boundary;
- ArchDraft's own traceability: every element cites the requirements behind it, every
  requirement is placed or explained, every design obligation is addressed by real parts.

Errors trigger a repair round; warnings are reported but never block.
"""

import re
from collections import Counter
from collections.abc import Callable

from pydantic import BaseModel

from archdraft.schema import (
    CLIENT_CONTAINER_TYPES,
    DATA_CONTAINER_TYPES,
    SERVER_CONTAINER_TYPES,
    SYSTEM_ID,
    C4Model,
    Obligation,
)

REQUIREMENT_ID_PATTERN = re.compile(r"\b(N?FR)-(\d+)\b", re.IGNORECASE)

# Labels the C4 notation guidance calls out as too vague ("avoid single words like 'Uses'").
GENERIC_LABELS = {
    "uses",
    "use",
    "calls",
    "call",
    "connects to",
    "connects",
    "talks to",
    "interacts with",
    "communicates with",
    "sends data",
    "sends data to",
    "data",
    "requests",
    "depends on",
    "accesses",
}
WRITE_OPERATIONS = {"writes", "reads_writes", "publishes"}
# APIs and workers always hold real logic, so they must be decomposed. A web app that only serves
# static files, a single serverless function or a client app may reasonably have none (C4: draw
# component diagrams only where they add value), so for those it is a warning.
MUST_DECOMPOSE = {"api", "worker"}
BROKER_NAME = re.compile(
    r"\b(bus|broker)\b|^(kafka|rabbitmq|sqs|pub/?sub|message queue|event queue|queue)$",
    re.IGNORECASE,
)
# "Spring Security / AOP Handler", "Redis or Memcached": a choice left open, not a technology.
TECHNOLOGY_ALTERNATIVES = re.compile(r"\s/\s|\bor\b", re.IGNORECASE)
BLANKET_SHARE = 0.5
BLANKET_MIN_COUNT = 6


class ValidationError(BaseModel):
    rule: str
    message: str
    element_id: str | None = None
    requirement_id: str | None = None
    severity: str = "error"  # "error" triggers repair; "warning" is reported only


def normalise_requirement_id(raw: str) -> str:
    """FR-1, fr-01 and FR-001 all become FR-01, so formatting differences are not errors."""
    match = REQUIREMENT_ID_PATTERN.fullmatch(raw.strip())
    if not match:
        return raw.strip()
    return f"{match.group(1).upper()}-{int(match.group(2)):02d}"


def requirement_ids_in_text(text: str) -> list[str]:
    """Requirement IDs that appear at the start of a line in free text, in order, deduplicated."""
    ids: list[str] = []
    for line in text.splitlines():
        match = re.match(r"\s*[-*]?\s*(N?FR-\d+)\b", line, re.IGNORECASE)
        if match:
            rid = normalise_requirement_id(match.group(1))
            if rid not in ids:
                ids.append(rid)
    return ids


# ---------------------------------------------------------------------------------------------
# Helpers over the model
# ---------------------------------------------------------------------------------------------


def _elements(model: C4Model) -> list[tuple[str, str, str, list[str]]]:
    """(id, kind, description, satisfies) for every element in the model."""
    out = [(p.id, "person", p.description, p.satisfies) for p in model.people]
    out += [(s.id, "external system", s.description, s.satisfies) for s in model.external_systems]
    out += [(c.id, "container", c.description, c.satisfies) for c in model.containers]
    out += [(c.id, "component", c.description, c.satisfies) for c in model.components]
    return out


def _element_ids(model: C4Model) -> set[str]:
    return {e[0] for e in _elements(model)}


def _runtime_unit(model: C4Model) -> dict[str, str | None]:
    """element id -> the container it runs in (None for people and external systems)."""
    unit: dict[str, str | None] = {p.id: None for p in model.people}
    unit |= {s.id: None for s in model.external_systems}
    unit |= {c.id: c.id for c in model.containers}
    unit |= {c.id: c.container_id for c in model.components}
    unit[SYSTEM_ID] = None
    return unit


def _known_ids(model: C4Model) -> set[str]:
    return {normalise_requirement_id(r.id) for r in model.requirements}


def _err(
    rule: str, message: str, element_id: str | None = None, **kw: str | None
) -> ValidationError:
    return ValidationError(rule=rule, message=message, element_id=element_id, **kw)


def _warn(
    rule: str, message: str, element_id: str | None = None, **kw: str | None
) -> ValidationError:
    return ValidationError(
        rule=rule, message=message, element_id=element_id, severity="warning", **kw
    )


# ---------------------------------------------------------------------------------------------
# Structure (C4 abstractions)
# ---------------------------------------------------------------------------------------------


def check_unique_ids(model: C4Model) -> list[ValidationError]:
    ids = [e[0] for e in _elements(model)]
    ids += [i.id for c in model.components for i in c.provides]
    errors = [
        _err("unique_id", f"ID '{eid}' is used {n} times; IDs must be unique.", eid)
        for eid, n in Counter(ids).items()
        if n > 1
    ]
    if SYSTEM_ID in ids:
        errors.append(
            _err(
                "unique_id",
                f"ID '{SYSTEM_ID}' is reserved for the software system as a whole.",
                SYSTEM_ID,
            )
        )
    errors += [
        _err("unique_id", f"Relationship ID '{rid}' is used {n} times.", rid)
        for rid, n in Counter(r.id for r in model.relationships).items()
        if n > 1
    ]
    return errors


def check_relationship_endpoints(model: C4Model) -> list[ValidationError]:
    ids = _element_ids(model)
    actors = {p.id for p in model.people} | {s.id for s in model.external_systems}
    errors: list[ValidationError] = []
    for r in model.relationships:
        for end, value, other in (("source", r.source, r.target), ("target", r.target, r.source)):
            if value == SYSTEM_ID:
                if other not in actors:
                    errors.append(
                        _err(
                            "relationship_endpoint",
                            f"Relationship '{r.id}' connects '{SYSTEM_ID}' (the whole system) "
                            f"with '{other}'. System-level relationships connect the system "
                            "with a person or an external system only.",
                            r.id,
                        )
                    )
            elif value not in ids:
                errors.append(
                    _err(
                        "relationship_endpoint",
                        f"Relationship '{r.id}' has {end} '{value}', which is not an element.",
                        r.id,
                    )
                )
    return errors


def _level_consistency(
    model: C4Model,
    rule: str,
    level_name: str,
    up: Callable[[str], str],
    is_detailed: Callable[[str, str], bool],
    is_explicit: Callable[[str, str], bool],
    needs_backing: Callable[[str, str], bool],
    example_label: str,
) -> list[ValidationError]:
    """One level of the model agrees with the level below it.

    Every arrow the detailed relationships imply at this level has an explicit relationship
    (which names the arrow), and every explicit relationship that the level below can show is
    backed by at least one detailed relationship."""
    implied: dict[tuple[str, str], str] = {}
    for r in model.relationships:
        pair = (up(r.source), up(r.target))
        if pair[0] != pair[1] and is_detailed(r.source, r.target):
            implied.setdefault(pair, r.id)
    explicit = [r for r in model.relationships if is_explicit(r.source, r.target)]
    declared = {(r.source, r.target) for r in explicit}
    errors = [
        _err(
            rule,
            f"No {level_name} relationship {source} -> {target}, although '{example}' implies "
            f"one. Add a relationship {source} -> {target} whose label summarises the whole "
            f"interaction, e.g. '{example_label}'.",
            source,
        )
        for (source, target), example in implied.items()
        if (source, target) not in declared
    ]
    errors += [
        _err(
            rule,
            f"{level_name} relationship '{r.id}' ({r.source} -> {r.target}) is not backed by any "
            "relationship one level down, so the more detailed diagram cannot show it. Add the "
            "detailed relationships, or remove it.",
            r.id,
        )
        for r in explicit
        if needs_backing(r.source, r.target) and (r.source, r.target) not in implied
    ]
    return errors


def check_context_relationships(model: C4Model) -> list[ValidationError]:
    """System Context level: the software system and the people / external systems around it.

    The System Context diagram draws one arrow per direction between an actor and the system;
    its label must be written for that level, not stitched together from container labels."""
    actors = {p.id for p in model.people} | {s.id for s in model.external_systems}
    inside = {c.id for c in model.containers} | {c.id for c in model.components}

    def up(element_id: str) -> str:
        return SYSTEM_ID if element_id in inside else element_id

    def crosses(source: str, target: str) -> bool:
        return (source in actors and target in inside) or (source in inside and target in actors)

    def system_level(source: str, target: str) -> bool:
        return SYSTEM_ID in (source, target) and source != target

    return _level_consistency(
        model,
        "context_relationship",
        "System Context",
        up,
        crosses,
        system_level,
        lambda source, target: source in actors or target in actors,
        "Views account balances, and makes payments using",
    )


def check_container_relationships(model: C4Model) -> list[ValidationError]:
    """Container level: every arrow between containers (or a container and an actor) that
    component relationships imply is modelled explicitly, and container relationships into or
    out of a decomposed container are refined by its components."""
    parent = {c.id: c.container_id for c in model.components}
    decomposed = set(parent.values())

    def up(element_id: str) -> str:
        return parent.get(element_id, element_id)

    def has_component_end(source: str, target: str) -> bool:
        return SYSTEM_ID not in (source, target) and (source in parent or target in parent)

    def container_level(source: str, target: str) -> bool:
        return SYSTEM_ID not in (source, target) and source not in parent and target not in parent

    return _level_consistency(
        model,
        "container_relationship",
        "Container-level",
        up,
        has_component_end,
        container_level,
        lambda source, target: source in decomposed or target in decomposed,
        "Makes API calls to' or 'Reads from and writes to",
    )


def check_components_in_application_containers(model: C4Model) -> list[ValidationError]:
    """A C4 component runs inside an application; data stores have no components."""
    containers = {c.id: c for c in model.containers}
    errors: list[ValidationError] = []
    for component in model.components:
        container = containers.get(component.container_id)
        if container is None:
            errors.append(
                _err(
                    "component_container",
                    f"Component '{component.id}' is in "
                    f"container '{component.container_id}', which does not exist.",
                    component.id,
                )
            )
        elif container.type in DATA_CONTAINER_TYPES:
            errors.append(
                _err(
                    "component_container",
                    f"Component '{component.id}' is inside "
                    f"'{container.id}', a {container.type}. Data stores have no "
                    "components; components live in applications.",
                    component.id,
                )
            )
    return errors


def check_applications_have_components(model: C4Model) -> list[ValidationError]:
    """Every server-side application gets a component diagram; clients are recommended to."""
    with_components = {c.container_id for c in model.components}
    issues: list[ValidationError] = []
    for container in model.containers:
        if container.id in with_components:
            continue
        if container.type in MUST_DECOMPOSE:
            issues.append(
                _err(
                    "container_has_components",
                    f"Application container "
                    f"'{container.id}' ({container.type}) has no components; "
                    "decompose it into its controllers, services, repositories, etc.",
                    container.id,
                )
            )
        elif container.type in SERVER_CONTAINER_TYPES | CLIENT_CONTAINER_TYPES:
            issues.append(
                _warn(
                    "container_has_components",
                    f"Application container '{container.id}' ({container.type}) has no "
                    "components, so it gets no component diagram.",
                    container.id,
                )
            )
    return issues


def check_queue_modelling(model: C4Model) -> list[ValidationError]:
    """C4: model each queue/topic as a container, not the message bus or broker."""
    return [
        _warn(
            "queue_per_container",
            f"'{c.name}' looks like a whole message broker. In C4, "
            "each queue or topic is its own container (e.g. 'listing-events').",
            c.id,
        )
        for c in model.containers
        if c.type in {"queue", "topic"} and BROKER_NAME.search(c.name.strip())
    ]


# ---------------------------------------------------------------------------------------------
# Notation (C4 notation rules and review checklist)
# ---------------------------------------------------------------------------------------------


def check_descriptions(model: C4Model) -> list[ValidationError]:
    errors = [
        _err("description_present", f"The {kind} '{eid}' has no description.", eid)
        for eid, kind, description, _ in _elements(model)
        if len(description.strip()) < 3
    ]
    errors += [
        _err("description_present", f"Relationship '{r.id}' has no label.", r.id)
        for r in model.relationships
        if len(r.description.strip()) < 3
    ]
    return errors


def check_technologies(model: C4Model) -> list[ValidationError]:
    errors = [
        _err("technology_present", f"Container '{c.id}' has no technology.", c.id)
        for c in model.containers
        if not c.technology.strip()
    ]
    errors += [
        _err("technology_present", f"Component '{c.id}' has no technology.", c.id)
        for c in model.components
        if not c.technology.strip()
    ]
    return errors


def check_technology_choices(model: C4Model) -> list[ValidationError]:
    """C4 notation: state the technology, not a menu of options."""
    owners = [("container", c.id, c.technology) for c in model.containers]
    owners += [("component", c.id, c.technology) for c in model.components]
    return [
        _warn(
            "technology_choice",
            f"The {kind} '{eid}' lists alternatives as its technology ('{technology}'); "
            "choose one.",
            eid,
        )
        for kind, eid, technology in owners
        if TECHNOLOGY_ALTERNATIVES.search(technology)
    ]


def check_specific_labels(model: C4Model) -> list[ValidationError]:
    """C4 notation: avoid single-word labels like "Uses"; say what the relationship does."""
    return [
        _err(
            "specific_label",
            f"Relationship '{r.id}' is labelled '{r.description}'. Use a "
            "specific verb phrase, e.g. 'Reads listings from' or 'Publishes orders to'.",
            r.id,
        )
        for r in model.relationships
        if r.description.strip().rstrip(".").lower() in GENERIC_LABELS
    ]


def check_relationship_technology(model: C4Model) -> list[ValidationError]:
    """Relationships that cross a process boundary state their protocol (people excepted)."""
    unit = _runtime_unit(model)
    people = {p.id for p in model.people}
    errors: list[ValidationError] = []
    for r in model.relationships:
        if r.technology and r.technology.strip():
            continue
        if r.source in people or r.target in people:
            continue
        if r.source not in unit or r.target not in unit:
            continue  # reported by check_relationship_endpoints
        same_process = unit[r.source] is not None and unit[r.source] == unit[r.target]
        if not same_process:
            errors.append(
                _err(
                    "relationship_technology",
                    f"Relationship '{r.id}' "
                    f"({r.source} -> {r.target}) crosses a process boundary but has "
                    "no technology/protocol.",
                    r.id,
                )
            )
    return errors


# ---------------------------------------------------------------------------------------------
# Data flows
# ---------------------------------------------------------------------------------------------


def check_data_stores_fed(model: C4Model) -> list[ValidationError]:
    """Every data store is written to; every queue/topic has a publisher and a consumer."""
    errors: list[ValidationError] = []
    for c in model.containers:
        touching = [r for r in model.relationships if c.id in (r.source, r.target)]
        if c.type in {"queue", "topic"}:
            if not any(r.operation == "publishes" for r in touching):
                errors.append(
                    _err("datastore_fed", f"Queue/topic '{c.id}' has no publisher.", c.id)
                )
            if not any(r.operation == "consumes" for r in touching):
                errors.append(_err("datastore_fed", f"Queue/topic '{c.id}' has no consumer.", c.id))
        elif c.type in DATA_CONTAINER_TYPES and not any(
            r.target == c.id and r.operation in WRITE_OPERATIONS for r in touching
        ):
            errors.append(
                _err(
                    "datastore_fed",
                    f"Data store '{c.id}' is never written to: no relationship writes into it.",
                    c.id,
                )
            )
    return errors


def check_interface_references(model: C4Model) -> list[ValidationError]:
    provided = {c.id: {i.id for i in c.provides} for c in model.components}
    errors: list[ValidationError] = []
    for r in model.relationships:
        if not r.interface_id:
            continue
        if r.target not in provided:
            errors.append(
                _err(
                    "interface_reference",
                    f"Relationship '{r.id}' names interface "
                    f"'{r.interface_id}' but its target '{r.target}' is not a "
                    "component.",
                    r.id,
                )
            )
        elif r.interface_id not in provided[r.target]:
            errors.append(
                _err(
                    "interface_reference",
                    f"Relationship '{r.id}' uses interface "
                    f"'{r.interface_id}', which '{r.target}' does not provide.",
                    r.id,
                )
            )
    return errors


def check_cross_container_interfaces(model: C4Model) -> list[ValidationError]:
    """A component calling another decomposed application must name the interface it uses.

    UML draws this as the caller's required interface (socket) plugged into the provider's
    provided interface (lollipop); a call to the container as a whole loses that information."""
    parent = {c.id: c.container_id for c in model.components}
    offering = {c.container_id for c in model.components if c.provides}
    errors: list[ValidationError] = []
    for r in model.relationships:
        source_container = parent.get(r.source)
        if source_container is None or r.target not in offering or r.target == source_container:
            continue
        errors.append(
            _err(
                "cross_container_interface",
                f"Relationship '{r.id}' goes from component '{r.source}' to the whole container "
                f"'{r.target}'. Target the component of '{r.target}' that handles the call and set "
                "interface_id to the interface it provides.",
                r.id,
            )
        )
    return errors


def check_isolated_elements(model: C4Model) -> list[ValidationError]:
    unit = _runtime_unit(model)
    touched: set[str] = set()
    for r in model.relationships:
        for end in (r.source, r.target):
            touched.add(end)
            if unit.get(end):
                touched.add(unit[end] or "")
    return [
        _warn("isolated_element", f"The {kind} '{eid}' has no relationships.", eid)
        for eid, kind, _, _ in _elements(model)
        if eid not in touched
    ]


# ---------------------------------------------------------------------------------------------
# Traceability
# ---------------------------------------------------------------------------------------------


def check_traced(model: C4Model) -> list[ValidationError]:
    errors = [
        _err("element_traced", f"The {kind} '{eid}' does not cite any requirement.", eid)
        for eid, kind, _, satisfies in _elements(model)
        if not satisfies
    ]
    errors += [
        _err(
            "relationship_traced",
            f"Relationship '{r.id}' ({r.source} -> {r.target}) does not cite any requirement.",
            r.id,
        )
        for r in model.relationships
        if not r.satisfies
    ]
    return errors


def check_known_requirement_ids(model: C4Model) -> list[ValidationError]:
    known = _known_ids(model)
    owners = [(e[0], e[3]) for e in _elements(model)]
    owners += [(r.id, r.satisfies) for r in model.relationships]
    errors = [
        _err(
            "known_requirement_id",
            f"'{owner}' cites '{rid}', which is not a known requirement.",
            owner,
            requirement_id=rid,
        )
        for owner, satisfies in owners
        for rid in satisfies
        if normalise_requirement_id(rid) not in known
    ]
    errors += [
        _err(
            "known_requirement_id",
            f"Unresolved entry '{u.requirement_id}' is not a requirement.",
            requirement_id=u.requirement_id,
        )
        for u in model.unresolved
        if normalise_requirement_id(u.requirement_id) not in known
    ]
    return errors


def check_requirements_accounted_for(model: C4Model) -> list[ValidationError]:
    cited = {normalise_requirement_id(r) for e in _elements(model) for r in e[3]}
    cited |= {normalise_requirement_id(r) for rel in model.relationships for r in rel.satisfies}
    unresolved = {normalise_requirement_id(u.requirement_id) for u in model.unresolved}
    return [
        _err(
            "requirement_accounted_for",
            f"Requirement '{req.id}' is not satisfied by any "
            "element or relationship and is not listed as unresolved.",
            requirement_id=req.id,
        )
        for req in model.requirements
        if normalise_requirement_id(req.id) not in cited | unresolved
    ]


def check_input_requirements_kept(model: C4Model, source_text: str) -> list[ValidationError]:
    known = _known_ids(model)
    return [
        _err(
            "input_requirement_kept",
            f"Requirement '{rid}' is in the input but missing from the model.",
            requirement_id=rid,
        )
        for rid in requirement_ids_in_text(source_text)
        if rid not in known
    ]


def check_obligations_addressed(
    model: C4Model, obligations: list[Obligation]
) -> list[ValidationError]:
    ids = _element_ids(model)
    rel_ids = {r.id for r in model.relationships}
    by_id = {f.obligation_id.strip().upper(): f for f in model.fulfilments}
    errors: list[ValidationError] = []
    for ob in obligations:
        f = by_id.get(ob.id.strip().upper())
        real = (
            [e for e in f.element_ids if e in ids] + [r for r in f.relationship_ids if r in rel_ids]
            if f
            else []
        )
        if not real:
            errors.append(
                _err(
                    "obligation_addressed",
                    f"Obligation {ob.id} is not addressed by the design: {ob.statement}",
                    requirement_id=ob.requirement_ids[0] if ob.requirement_ids else None,
                )
            )
    return errors


def check_fulfilment_references(model: C4Model) -> list[ValidationError]:
    ids = _element_ids(model)
    rel_ids = {r.id for r in model.relationships}
    return [
        _err(
            "fulfilment_reference",
            f"Fulfilment of {f.obligation_id} names '{ref}', which does not exist.",
            ref,
        )
        for f in model.fulfilments
        for ref in [e for e in f.element_ids if e not in ids]
        + [r for r in f.relationship_ids if r not in rel_ids]
    ]


def check_blanket_citations(model: C4Model) -> list[ValidationError]:
    elements = _elements(model)
    n = len(elements)
    counts = Counter(normalise_requirement_id(r) for e in elements for r in set(e[3]))
    return [
        _warn(
            "blanket_citation",
            f"{rid} is cited by {count} of {n} elements. Cite it only "
            "where an element actually does something for it.",
            requirement_id=rid,
        )
        for rid, count in sorted(counts.items())
        if n and count / n > BLANKET_SHARE and count >= BLANKET_MIN_COUNT
    ]


MODEL_RULES: list[Callable[[C4Model], list[ValidationError]]] = [
    check_unique_ids,
    check_relationship_endpoints,
    check_context_relationships,
    check_container_relationships,
    check_components_in_application_containers,
    check_applications_have_components,
    check_queue_modelling,
    check_descriptions,
    check_technologies,
    check_technology_choices,
    check_specific_labels,
    check_relationship_technology,
    check_data_stores_fed,
    check_interface_references,
    check_cross_container_interfaces,
    check_isolated_elements,
    check_traced,
    check_known_requirement_ids,
    check_requirements_accounted_for,
    check_fulfilment_references,
    check_blanket_citations,
]


def validate_model(
    model: C4Model,
    source_text: str | None = None,
    obligations: list[Obligation] | None = None,
) -> list[ValidationError]:
    """Run every rule. Pass the original text to check no requirement was dropped, and the
    analyst's obligations to check each one is addressed."""
    errors: list[ValidationError] = []
    for rule in MODEL_RULES:
        errors.extend(rule(model))
    if source_text:
        errors.extend(check_input_requirements_kept(model, source_text))
    if obligations:
        errors.extend(check_obligations_addressed(model, obligations))
    return errors


def blocking(errors: list[ValidationError]) -> list[ValidationError]:
    return [e for e in errors if e.severity == "error"]
