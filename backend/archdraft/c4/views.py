"""C4 views derived from one model (c4model.com/diagrams).

Each view is a subset of the model at one level of abstraction:

- System Context: the software system as one box, its people and external systems.
- Container: the containers inside the system boundary, plus people and external systems.
- Component (one per application container): that container's components inside the container
  boundary, plus the people, other containers and external systems directly connected to them.

Relationships are stored at every level the architect described: system level (a person or
external system and the software system as a whole, using the id SYSTEM_ID), container level
and component level. A view maps each relationship's endpoints to their ancestor at the view's
level ("implied relationships"), drops relationships that become internal to one box, and
merges duplicates. An explicit relationship at the view's own level wins over implied ones, so
a written label is never replaced by a generated one. When several detailed relationships imply
one arrow and none is explicit, the label comes from the explicit relationship one level up
(for example the SPA -> API container relationship on the SPA's component diagram).
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from archdraft.schema import DATA_CONTAINER_TYPES, SYSTEM_ID, C4Model, Container, ContainerType

ASYNC_OPERATIONS = {"publishes", "consumes"}
MAX_MERGED_LABELS = 2

Level = Callable[[str], str | None]

ElementKind = Literal["person", "external", "system", "container", "component"]
ViewKind = Literal["context", "container", "component"]


@dataclass
class ViewElement:
    id: str
    kind: ElementKind
    name: str
    description: str
    technology: str | None = None
    container_type: ContainerType | None = None
    in_scope: bool = False  # drawn inside the view's boundary


@dataclass
class ViewRelationship:
    source: str
    target: str
    description: str
    technology: str | None
    is_async: bool
    relationship_ids: list[str] = field(default_factory=list)


@dataclass
class View:
    id: str
    kind: ViewKind
    title: str
    scope_id: str | None  # the container a component view zooms into
    boundary_name: str | None
    elements: list[ViewElement]
    relationships: list[ViewRelationship]


def application_containers(model: C4Model) -> list[Container]:
    """Containers that hold code, i.e. can have components."""
    return [c for c in model.containers if c.type not in DATA_CONTAINER_TYPES]


def _parents(model: C4Model) -> dict[str, str]:
    """component id -> container id."""
    return {c.id: c.container_id for c in model.components}


def _project(
    model: C4Model, level: Level, parent_level: Level | None = None
) -> list[ViewRelationship]:
    """Map every relationship's endpoints through `level`, drop internal ones, merge the rest.

    `parent_level` maps to the next level up; its explicit relationship names a merged arrow."""
    grouped: dict[tuple[str, str], list] = {}
    for rel in model.relationships:
        source, target = level(rel.source), level(rel.target)
        if source is None or target is None or source == target:
            continue
        grouped.setdefault((source, target), []).append(rel)

    result: list[ViewRelationship] = []
    for (source, target), rels in grouped.items():
        explicit = [r for r in rels if r.source == source and r.target == target]
        chosen = explicit or rels
        if not explicit and len({r.description for r in rels}) > 1 and parent_level:
            up = (parent_level(source), parent_level(target))
            chosen = [r for r in model.relationships if (r.source, r.target) == up] or rels
        descriptions: list[str] = []
        for r in chosen:
            if r.description not in descriptions:
                descriptions.append(r.description)
        description = "; ".join(descriptions[:MAX_MERGED_LABELS])
        if len(descriptions) > MAX_MERGED_LABELS:
            description += f"; and {len(descriptions) - MAX_MERGED_LABELS} more"
        technologies: list[str] = []
        for r in chosen:
            if r.technology and r.technology not in technologies:
                technologies.append(r.technology)
        result.append(
            ViewRelationship(
                source=source,
                target=target,
                description=description,
                technology=", ".join(technologies) or None,
                is_async=all(r.operation in ASYNC_OPERATIONS for r in chosen),
                relationship_ids=[r.id for r in rels],
            )
        )
    return result


def _people_and_externals(model: C4Model) -> list[ViewElement]:
    elements = [
        ViewElement(id=p.id, kind="person", name=p.name, description=p.description)
        for p in model.people
    ]
    elements += [
        ViewElement(id=s.id, kind="external", name=s.name, description=s.description)
        for s in model.external_systems
    ]
    return elements


def _container_element(container: Container, in_scope: bool) -> ViewElement:
    return ViewElement(
        id=container.id,
        kind="container",
        name=container.name,
        description=container.description,
        technology=container.technology,
        container_type=container.type,
        in_scope=in_scope,
    )


def _context_level(model: C4Model) -> Level:
    inside = {c.id for c in model.containers} | {c.id for c in model.components}
    return lambda element_id: SYSTEM_ID if element_id in inside else element_id


def _container_level(model: C4Model) -> Level:
    parents = _parents(model)

    def level(element_id: str) -> str | None:
        if element_id == SYSTEM_ID:
            return None  # the system is opened up: its containers carry the detail
        return parents.get(element_id, element_id)

    return level


def context_view(model: C4Model) -> View:
    system = ViewElement(
        id=SYSTEM_ID,
        kind="system",
        name=model.system_name,
        description=model.system_description,
        in_scope=True,
    )
    return View(
        id="context",
        kind="context",
        title=f"System Context diagram for {model.system_name}",
        scope_id=None,
        boundary_name=None,
        elements=[*_people_and_externals(model), system],
        relationships=_project(model, _context_level(model)),
    )


def container_view(model: C4Model) -> View:
    return View(
        id="container",
        kind="container",
        title=f"Container diagram for {model.system_name}",
        scope_id=None,
        boundary_name=model.system_name,
        elements=[
            *_people_and_externals(model),
            *(_container_element(c, in_scope=True) for c in model.containers),
        ],
        relationships=_project(model, _container_level(model), _context_level(model)),
    )


def component_view(model: C4Model, container_id: str) -> View:
    """Component diagram for one container: its components plus what they connect to."""
    scope = next(c for c in model.containers if c.id == container_id)
    own = {c.id for c in model.components if c.container_id == container_id}
    container_level = _container_level(model)

    def level(element_id: str) -> str | None:
        return element_id if element_id in own else container_level(element_id)

    projected = _project(model, level, container_level)
    relationships = [r for r in projected if r.source in own or r.target in own]
    connected = {r.source for r in relationships} | {r.target for r in relationships}

    elements = [e for e in _people_and_externals(model) if e.id in connected]
    elements += [
        _container_element(c, in_scope=False)
        for c in model.containers
        if c.id in connected and c.id != container_id
    ]
    elements += [
        ViewElement(
            id=c.id,
            kind="component",
            name=c.name,
            description=c.description,
            technology=c.technology,
            in_scope=True,
        )
        for c in model.components
        if c.id in own
    ]
    return View(
        id=f"component-{container_id}",
        kind="component",
        title=f"Component diagram for {model.system_name} - {scope.name}",
        scope_id=container_id,
        boundary_name=scope.name,
        elements=elements,
        relationships=relationships,
    )


def all_views(model: C4Model) -> list[View]:
    """Context, Container, then one Component view per application container with components."""
    views = [context_view(model), container_view(model)]
    with_components = {c.container_id for c in model.components}
    views += [
        component_view(model, c.id)
        for c in application_containers(model)
        if c.id in with_components
    ]
    return views
