"""C4 model -> PlantUML source.

The LLM never writes diagram syntax. This module turns the validated model into:

- C4 diagrams with the C4-PlantUML library that ships in PlantUML's standard library
  (System Context, Container, and one Component diagram per application container), each with
  a title stating type and scope and a generated legend (c4model.com/diagrams/notation);
- UML component diagrams in PlantUML's UML 2 notation: «component» elements nested in their
  «subsystem» (the application they run in, a C4 container), provided interfaces as lollipops,
  required interfaces as sockets, dependencies as dashed arrows, and ports with «delegate»
  connectors where an interface is offered across a subsystem boundary.

Every element carries a link "#el-<element id>" so the website can map clicks in the SVG back to
the model. Requirement IDs are deliberately not drawn; they live in the model and the inspector.
"""

import os
import re
from dataclasses import dataclass

from archdraft.c4.views import (
    SYSTEM_ID,
    View,
    ViewElement,
    all_views,
    application_containers,
    container_view,
)
from archdraft.schema import C4Model, Component, Container

# Raise whenever the generated PlantUML changes, so saved runs are redrawn from their model.
DIAGRAM_STYLE_VERSION = 3

ASYNC_LEGEND = "asynchronous (message)"
SYNC_LEGEND = "relationship"
C4_INCLUDES = {"context": "C4_Context", "container": "C4_Container", "component": "C4_Component"}
# The look of the diagrams on c4model.com: white boxes with a coloured outline and rounded
# corners, the software system and container boundaries drawn solid and labelled with their type,
# dashed relationship arrows, external systems in grey, a UML component icon on every component
# and browser / phone icons on client applications. Sprite paths avoid "z": PlantUML's SVG sprites
# do not draw the closing segment.
C4_BLUE = "#1168BD"
C4_GREY = "#7A7A7A"
C4_SPRITES = {
    "c4_component": (
        '<svg width="24" height="24" viewBox="0 0 24 24"><path fill="none" stroke="{c}" '
        'stroke-width="2" d="M6 2h16v20H6V2M2 6h8v4H2V6M2 14h8v4H2V14"/></svg>'
    ),
    "c4_browser": (
        '<svg width="28" height="22" viewBox="0 0 28 22"><path fill="none" stroke="{c}" '
        'stroke-width="2" d="M2 2h24v18H2V2M2 7h24M5 4.5h1M8 4.5h1M11 4.5h1"/></svg>'
    ),
    "c4_mobile": (
        '<svg width="18" height="26" viewBox="0 0 18 26"><path fill="none" stroke="{c}" '
        'stroke-width="2" d="M3 2h12v22H3V2M7 20h4"/></svg>'
    ),
}
CONTAINER_SPRITES = {"spa": "c4_browser", "mobile_app": "c4_mobile"}
_BOX = '$shape=RoundedBoxShape(), $borderThickness="2"'
_BOUNDARY = f"$borderStyle=SolidLine(), {_BOX}"
C4_STYLE = [
    *(f"sprite ${name} {svg.format(c=C4_BLUE)}" for name, svg in C4_SPRITES.items()),
    *(
        f'UpdateElementStyle("{element}", $bgColor="#FFFFFF", $fontColor="{C4_BLUE}", '
        f'$borderColor="{C4_BLUE}", {_BOX})'
        for element in ("person", "system", "container", "component")
    ),
    *(
        f'UpdateElementStyle("{element}", $bgColor="#FFFFFF", $fontColor="{C4_GREY}", '
        f'$borderColor="{C4_GREY}", {_BOX})'
        for element in ("external_person", "external_system")
    ),
    f'UpdateSystemBoundaryStyle($fontColor="{C4_BLUE}", $borderColor="{C4_BLUE}", '
    f'$type="Software System", {_BOUNDARY})',
    f'AddRelTag("sync", $lineStyle = DashedLine(), $legendText = "{SYNC_LEGEND}")',
    f'AddRelTag("async", $lineStyle = DottedLine(), $legendText = "{ASYNC_LEGEND}")',
]
# Defined by C4_Container, so not available on the System Context view.
C4_CONTAINER_BOUNDARY_STYLE = (
    f'UpdateContainerBoundaryStyle($fontColor="{C4_BLUE}", $borderColor="{C4_BLUE}", '
    f'$type="Container", {_BOUNDARY})'
)
CONTAINER_MACROS = {
    "database": "ContainerDb",
    "blob_store": "ContainerDb",
    "file_system": "ContainerDb",
    "queue": "ContainerQueue",
    "topic": "ContainerQueue",
}
UML_DATA_KEYWORDS = {
    "database": "database",
    "queue": "queue",
    "topic": "queue",
    "blob_store": "storage",
    "file_system": "folder",
}
UML_LEGEND = """legend right
  |= Notation |= Meaning |
  | <<subsystem>> | a deployable application of the system (a C4 container) |
  | <<data store>> | a database, queue or file store of the system (a C4 container) |
  | <<component>> | C4 component: functionality behind an interface, inside its container |
  | ○ (lollipop) | provided interface of the attached component, container or port |
  | ( (socket) | required interface: the source needs the interface it plugs into |
  | ▫ on a subsystem | port: where an interface is offered across the subsystem boundary |
  | solid arrow <<delegate>> | the port hands requests to the component inside |
  | dashed arrow | dependency: the source uses the target |
endlegend"""


def layout_pragma() -> str:
    """PlantUML's built-in pure-Java layout, so diagrams look the same on every machine.

    Set PLANTUML_LAYOUT=dot to use an installed Graphviz instead."""
    use_graphviz = os.environ.get("PLANTUML_LAYOUT", "").lower() == "dot"
    return "" if use_graphviz else "!pragma layout smetana"


def text(value: str | None) -> str:
    """Make free text safe inside a double-quoted PlantUML / C4 macro argument."""
    value = " ".join((value or "").split())
    return value.replace('"', "'").replace("$", "＄").replace("\\", "/")


def aliases(model: C4Model) -> dict[str, str]:
    """Element id -> PlantUML alias: stable, unique, letters/digits/underscore only."""
    mapping: dict[str, str] = {SYSTEM_ID: "system"}
    used = {"system"}
    ids = [p.id for p in model.people] + [s.id for s in model.external_systems]
    ids += [c.id for c in model.containers] + [c.id for c in model.components]
    for element_id in ids:
        if element_id in mapping:
            continue
        base = "e_" + re.sub(r"[^A-Za-z0-9_]", "_", element_id)
        candidate, n = base, 2
        while candidate in used:
            candidate, n = f"{base}_{n}", n + 1
        mapping[element_id] = candidate
        used.add(candidate)
    return mapping


def link(element_id: str) -> str:
    return f"#el-{element_id}"


# ---------------------------------------------------------------------------------------------
# C4 views
# ---------------------------------------------------------------------------------------------


def _c4_element(element: ViewElement, alias: str) -> str:
    name, descr = text(element.name), text(element.description)
    target = f'$link="{link(element.id)}"'
    if element.kind == "person":
        return f'Person({alias}, "{name}", "{descr}", {target})'
    if element.kind == "external":
        return f'System_Ext({alias}, "{name}", "{descr}", {target})'
    if element.kind == "system":
        return f'System({alias}, "{name}", "{descr}", {target})'
    if element.kind == "container":
        macro = CONTAINER_MACROS.get(element.container_type or "", "Container")
        techn = text(f"Container: {element.technology}")
        sprite = CONTAINER_SPRITES.get(element.container_type or "")
        icon = f', $sprite="{sprite}"' if sprite else ""
        return f'{macro}({alias}, "{name}", "{techn}", "{descr}"{icon}, {target})'
    techn = text(f"Component: {element.technology}")
    return f'Component({alias}, "{name}", "{techn}", "{descr}", $sprite="c4_component", {target})'


def c4_view_to_puml(view: View, model: C4Model) -> str:
    ids = aliases(model)
    out = [
        "@startuml",
        layout_pragma(),
        f"!include <C4/{C4_INCLUDES[view.kind]}>",
        *C4_STYLE,
        C4_CONTAINER_BOUNDARY_STYLE if view.kind != "context" else None,
        f"title {text(view.title)}",
        "",
    ]
    outside = [e for e in view.elements if not e.in_scope]
    inside = [e for e in view.elements if e.in_scope]
    if view.kind == "context":
        out += [_c4_element(e, ids[e.id]) for e in outside + inside]
    elif view.kind == "container":
        out += [_c4_element(e, ids[e.id]) for e in outside]
        out.append(f'System_Boundary(boundary, "{text(view.boundary_name)}") {{')
        out += ["  " + _c4_element(e, ids[e.id]) for e in inside]
        out.append("}")
    else:
        # As on c4model.com: the container's boundary sits inside the software system's, next to
        # the system's other containers; people and external systems stay outside both.
        siblings = [e for e in outside if e.kind == "container"]
        out += [_c4_element(e, ids[e.id]) for e in outside if e.kind != "container"]
        out.append(f'System_Boundary(system_boundary, "{text(model.system_name)}") {{')
        out += ["  " + _c4_element(e, ids[e.id]) for e in siblings]
        out.append(f'  Container_Boundary(boundary, "{text(view.boundary_name)}") {{')
        out += ["    " + _c4_element(e, ids[e.id]) for e in inside]
        out += ["  }", "}"]
    out.append("")
    for rel in view.relationships:
        args = [ids[rel.source], ids[rel.target], f'"{text(rel.description)}"']
        if rel.technology:
            args.append(f'"{text(rel.technology)}"')
        args.append('$tags="async"' if rel.is_async else '$tags="sync"')
        out.append(f"Rel({', '.join(args)})")
    out += ["", "SHOW_LEGEND()", "@enduml", ""]
    return "\n".join(line for line in out if line is not None)


# ---------------------------------------------------------------------------------------------
# UML component views
# ---------------------------------------------------------------------------------------------


def _interface_owner(model: C4Model) -> dict[str, Component]:
    return {i.id: c for c in model.components for i in c.provides}


def _label(description: str, technology: str | None = None, operation: str | None = None) -> str:
    label = text(description)
    if operation in {"publishes", "consumes"}:
        label = f"<<{operation[:-1]}>> {label}"
    if technology:
        label += f"\\n[{text(technology)}]"
    return label


# Connectors are written so the layout ranks run left to right: consumer, socket, ball, provider.
# Length-2 links ("--") put the two ends in different ranks; with length 1 the layout stacks the
# balls beside their components and routes the socket lines around them.
SOCKET = "--("  # required interface: the source plugs into the ball
BALL = "--"  # provided interface: the ball, then the component or port offering it


def _uml_header(title: str) -> list[str]:
    return [
        "@startuml",
        layout_pragma(),
        "skinparam componentStyle uml2",
        # Left to right: consumers, then the containers with their interfaces, then data stores
        # and external systems. Top-down stacks the lollipops and their labels overlap.
        "left to right direction",
        f"title {text(title)}",
        "",
    ]


def _uml_black_box(container: Container, alias: str, indent: str = "") -> str:
    name, target = text(container.name), link(container.id)
    keyword = UML_DATA_KEYWORDS.get(container.type, "component")
    stereotype = "data store" if container.type in UML_DATA_KEYWORDS else "subsystem"
    return f'{indent}{keyword} "{name}" <<{stereotype}>> as {alias} [[{target}]]'


def _uml_actors(model: C4Model, ids: dict[str, str], keep: set[str] | None = None) -> list[str]:
    lines = [
        f'actor "{text(p.name)}" as {ids[p.id]} [[{link(p.id)}]]'
        for p in model.people
        if keep is None or p.id in keep
    ]
    lines += [
        f'component "{text(s.name)}" <<external system>> as {ids[s.id]} [[{link(s.id)}]]'
        for s in model.external_systems
        if keep is None or s.id in keep
    ]
    return lines


class _Edges:
    """Connectors keyed by (source node, target node); the first relationship names each."""

    def __init__(self) -> None:
        self.lines: dict[tuple[str, str, str], str] = {}

    def add(self, source: str, arrow: str, target: str, label: str) -> None:
        self.lines.setdefault((source, arrow, target), label)

    def has(self, source: str, arrow: str, target: str) -> bool:
        return (source, arrow, target) in self.lines

    def render(self) -> list[str]:
        return [
            f"{source} {arrow} {target}" + (f" : {label}" if label else "")
            for (source, arrow, target), label in self.lines.items()
        ]


def uml_system_puml(model: C4Model) -> str:
    """The system as a UML component diagram at container level: each container is a black box
    showing the interfaces it provides (lollipops) and the interfaces it requires (sockets)."""
    ids = aliases(model)
    owners = _interface_owner(model)
    parent = {c.id: c.container_id for c in model.components}
    people = {p.id for p in model.people}

    def up(element_id: str) -> str:
        return parent.get(element_id, element_id)

    # Interfaces another container or an external system uses: drawn on the providing container.
    offered: dict[str, str] = {}
    for r in model.relationships:
        iface = owners.get(r.interface_id or "")
        if iface and r.source not in people and up(r.source) != iface.container_id:
            offered[r.interface_id or ""] = iface.container_id

    edges = _Edges()
    for r in model.relationships:
        if SYSTEM_ID in (r.source, r.target):
            continue
        source, target = up(r.source), up(r.target)
        if source == target or source not in ids or target not in ids:
            continue
        if r.interface_id in offered and r.source not in people:
            label = _label(r.description, r.technology, r.operation)
            edges.add(ids[source], SOCKET, f"if_{_slug(r.interface_id or '')}", label)
    container_level = {(v.source, v.target): v for v in container_view(model).relationships}
    for (source, target), rel in container_level.items():
        through_interface = any(
            edges.has(ids[source], SOCKET, f"if_{_slug(i)}")
            for i, owner in offered.items()
            if owner == target
        )
        if not through_interface:
            edges.add(ids[source], "..>", ids[target], _label(rel.description, rel.technology))

    out = _uml_header(f"UML component diagram for {model.system_name}")
    out += _uml_actors(model, ids)
    out.append(f'rectangle "{text(model.system_name)}" <<system>> {{')
    out += [_uml_black_box(c, ids[c.id], "  ") for c in model.containers]
    names = {i.id: i.name for c in model.components for i in c.provides}
    out += [f'  () "{text(names[i])}" as if_{_slug(i)}' for i in sorted(offered)]
    out.append("}")
    out += [f"if_{_slug(i)} {BALL} {ids[owner]}" for i, owner in sorted(offered.items())]
    out += ["", *edges.render(), "", UML_LEGEND, "@enduml", ""]
    return "\n".join(line for line in out if line is not None)


def uml_container_puml(model: C4Model, container_id: str) -> str:
    """One application container opened up as a UML component diagram: its components with
    their provided interfaces, ports with «delegate» connectors where an interface is offered
    across the container boundary, and the neighbours it connects to as black boxes."""
    ids = aliases(model)
    owners = _interface_owner(model)
    parent = {c.id: c.container_id for c in model.components}
    people = {p.id for p in model.people}
    containers = {c.id: c for c in model.containers}
    scope = containers[container_id]
    own = [c for c in model.components if c.container_id == container_id]
    own_ids = {c.id for c in own}

    def node(element_id: str) -> str:
        """Own components stay; everything else becomes its container (or itself)."""
        return element_id if element_id in own_ids else parent.get(element_id, element_id)

    relevant = [
        r
        for r in model.relationships
        if SYSTEM_ID not in (r.source, r.target)
        and (r.source in own_ids or r.target in own_ids)
        and node(r.source) != node(r.target)
    ]
    exposed: set[str] = set()  # own interfaces used from outside: lollipop on a port
    internal: set[str] = set()  # own interfaces used inside: lollipop on the component
    foreign: dict[str, str] = {}  # other containers' interfaces we use: on that black box
    for r in relevant:
        owner = owners.get(r.interface_id or "")
        if not owner:
            continue
        if owner.container_id == container_id:
            (internal if r.source in own_ids else exposed).add(r.interface_id or "")
        elif r.source in own_ids:
            foreign[r.interface_id or ""] = owner.container_id

    edges = _Edges()
    neighbours: set[str] = set()
    for r in relevant:
        source, target = node(r.source), node(r.target)
        neighbours |= {source, target} - own_ids
        iface = r.interface_id if r.interface_id in owners else None
        label = _label(r.description, r.technology, r.operation)
        if iface in exposed and r.source not in own_ids:
            arrow = "..>" if r.source in people else SOCKET
            edges.add(ids[source], arrow, f"if_{_slug(iface or '')}", label)
        elif iface in internal and r.source in own_ids:
            edges.add(ids[source], SOCKET, f"ifin_{_slug(iface or '')}", label)
        elif iface in foreign:
            edges.add(ids[source], SOCKET, f"ifx_{_slug(iface or '')}", label)
        else:
            edges.add(ids[source], "..>", ids[target], label)

    names = {i.id: i.name for c in model.components for i in c.provides}
    out = _uml_header(f"UML component diagram for {model.system_name} - {scope.name}")
    out += _uml_actors(model, ids, neighbours)
    for cid in sorted(neighbours & set(containers)):
        out.append(_uml_black_box(containers[cid], ids[cid]))
    for iface, owner in sorted(foreign.items()):
        out.append(f'() "{text(names[iface])}" as ifx_{_slug(iface)}')
        out.append(f"ifx_{_slug(iface)} {BALL} {ids[owner]}")

    out.append(
        f'component "{text(scope.name)}" <<subsystem>> as {ids[scope.id]} [[{link(scope.id)}]] {{'
    )
    for component in own:
        for i in component.provides:
            if i.id in exposed:
                out.append(f'  portin " " as port_{_slug(i.id)}')
    for component in own:
        out.append(
            f'  component "{text(component.name)}" <<component>> as {ids[component.id]} '
            f"[[{link(component.id)}]]"
        )
        for i in component.provides:
            # Interfaces used inside the container, or not used at all, sit on the component.
            if i.id in internal or i.id not in exposed:
                out.append(f'  () "{text(i.name)}" as ifin_{_slug(i.id)}')
                out.append(f"  ifin_{_slug(i.id)} {BALL} {ids[component.id]}")
    out.append("}")
    for component in own:
        for i in component.provides:
            if i.id in exposed:
                out.append(f'() "{text(i.name)}" as if_{_slug(i.id)}')
                out.append(f"if_{_slug(i.id)} {BALL} port_{_slug(i.id)}")
                out.append(f"port_{_slug(i.id)} --> {ids[component.id]} : <<delegate>>")
    out += ["", *edges.render(), "", UML_LEGEND, "@enduml", ""]
    return "\n".join(line for line in out if line is not None)


def _slug(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", value)


# ---------------------------------------------------------------------------------------------


@dataclass
class Diagram:
    id: str
    kind: str  # context | container | component | uml
    title: str
    scope_id: str | None  # the container a component or per-container UML diagram shows
    puml: str


def model_to_puml(model: C4Model) -> list[Diagram]:
    """Every diagram for a model: the C4 views, then the UML component diagrams (the system at
    container level, then each decomposed application container opened up)."""
    diagrams = [
        Diagram(view.id, view.kind, view.title, view.scope_id, c4_view_to_puml(view, model))
        for view in all_views(model)
    ]
    diagrams.append(
        Diagram(
            "uml",
            "uml",
            f"UML component diagram for {model.system_name}",
            None,
            uml_system_puml(model),
        )
    )
    with_components = {c.container_id for c in model.components}
    for container in application_containers(model):
        if container.id in with_components:
            diagrams.append(
                Diagram(
                    f"uml-{container.id}",
                    "uml",
                    f"UML component diagram for {model.system_name} - {container.name}",
                    container.id,
                    uml_container_puml(model, container.id),
                )
            )
    return diagrams
