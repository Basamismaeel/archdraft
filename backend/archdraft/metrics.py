"""Numbers shown in the report strip and in the baseline-vs-ArchDraft comparison.

ArchDraft's numbers come from its structured C4 model. The baseline has no model, only the
PlantUML it wrote, so its numbers are read from that text. The C4 notation checklist is computed
from the PlantUML text for both, so the comparison measures the same thing in the same way.
"""

import re
from dataclasses import dataclass

from pydantic import BaseModel

from archdraft.schema import DATA_CONTAINER_TYPES, C4Model
from archdraft.validation.rules import (
    GENERIC_LABELS,
    REQUIREMENT_ID_PATTERN,
    normalise_requirement_id,
    requirement_ids_in_text,
)


class Coverage(BaseModel):
    covered: int
    total: int
    percent: float
    uncovered: list[str]
    basis: str


class DiagramStats(BaseModel):
    people: int
    external_systems: int
    containers: int
    components: int
    interfaces: int
    relationships: int
    elements: int
    traced_elements: int
    datastore_containers: int
    datastore_technologies: list[str]
    basis: str


class ChecklistItem(BaseModel):
    item: str
    passed: bool
    detail: str


class NotationScore(BaseModel):
    """The C4 diagram review checklist (c4model.com/diagrams/checklist), checked mechanically."""

    items: list[ChecklistItem]
    passed: int
    total: int
    percent: float


# Canonical name -> lowercase patterns. Used for both modes so the comparison is like for like.
DATASTORE_TECHNOLOGIES: dict[str, list[str]] = {
    "PostgreSQL": [r"postgre", r"\bpg\b", r"aurora postgres"],
    "MySQL": [r"mysql", r"mariadb", r"aurora mysql"],
    "SQL Server": [r"sql server", r"\bmssql\b", r"azure sql"],
    "Oracle": [r"oracle"],
    "SQLite": [r"sqlite"],
    "MongoDB": [r"mongo"],
    "DynamoDB": [r"dynamo"],
    "Cassandra": [r"cassandra", r"scylla"],
    "Couchbase/CouchDB": [r"couch"],
    "Firestore": [r"firestore", r"firebase"],
    "Cosmos DB": [r"cosmos"],
    "Redis": [r"redis", r"valkey", r"elasticache"],
    "Memcached": [r"memcache"],
    "Elasticsearch/OpenSearch": [r"elastic ?search", r"opensearch"],
    "Solr": [r"\bsolr\b"],
    "Algolia": [r"algolia"],
    "Meilisearch/Typesense": [r"meilisearch", r"typesense"],
    "Neo4j": [r"neo4j"],
    "Object storage": [
        r"\bs3\b",
        r"blob storage",
        r"cloud storage",
        r"\bgcs\b",
        r"minio",
        r"object stor",
    ],
    "ClickHouse": [r"clickhouse"],
    "BigQuery": [r"bigquery"],
    "Snowflake": [r"snowflake"],
    "Cloud Spanner": [r"spanner"],
    "Bigtable/HBase": [r"bigtable", r"hbase"],
    "Time-series DB": [r"influx", r"timescale"],
    "Kafka": [r"kafka"],
    "RabbitMQ": [r"rabbitmq"],
    "Amazon SQS/SNS": [r"\bsqs\b", r"\bsns\b"],
}
_COMPILED = {
    name: [re.compile(p) for p in patterns] for name, patterns in DATASTORE_TECHNOLOGIES.items()
}


def detect_technologies(text: str) -> list[str]:
    lowered = text.lower()
    return sorted(
        name for name, patterns in _COMPILED.items() if any(p.search(lowered) for p in patterns)
    )


# ---------------------------------------------------------------------------------------------
# From the structured model (ArchDraft)
# ---------------------------------------------------------------------------------------------


def _all_satisfies(model: C4Model) -> list[list[str]]:
    owners = [*model.people, *model.external_systems, *model.containers, *model.components]
    return [o.satisfies for o in owners] + [r.satisfies for r in model.relationships]


def model_coverage(model: C4Model, source_text: str | None = None) -> Coverage:
    """Covered = cited by at least one element or relationship. Total includes IDs the input
    labelled even if the model dropped them, so dropping a requirement cannot raise the score."""
    all_ids: list[str] = []
    for rid in [r.id for r in model.requirements] + requirement_ids_in_text(source_text or ""):
        norm = normalise_requirement_id(rid)
        if norm not in all_ids:
            all_ids.append(norm)
    cited = {normalise_requirement_id(r) for s in _all_satisfies(model) for r in s}
    covered = [rid for rid in all_ids if rid in cited]
    total = len(all_ids)
    return Coverage(
        covered=len(covered),
        total=total,
        percent=round(100 * len(covered) / total, 1) if total else 0.0,
        uncovered=[rid for rid in all_ids if rid not in cited],
        basis="requirements cited by at least one element or relationship",
    )


def model_stats(model: C4Model) -> DiagramStats:
    known = {normalise_requirement_id(r.id) for r in model.requirements}
    owners = [*model.people, *model.external_systems, *model.containers, *model.components]
    stores = [c for c in model.containers if c.type in DATA_CONTAINER_TYPES]
    techs = detect_technologies(" | ".join(c.technology for c in stores))
    for c in stores:  # a technology the keyword list does not know still counts
        if not detect_technologies(c.technology):
            techs.append(c.technology)
    return DiagramStats(
        people=len(model.people),
        external_systems=len(model.external_systems),
        containers=len(model.containers),
        components=len(model.components),
        interfaces=sum(len(c.provides) for c in model.components),
        relationships=len(model.relationships),
        elements=len(owners),
        traced_elements=sum(
            1 for o in owners if any(normalise_requirement_id(r) in known for r in o.satisfies)
        ),
        datastore_containers=len(stores),
        datastore_technologies=sorted(set(techs)),
        basis="structured C4 model",
    )


# ---------------------------------------------------------------------------------------------
# From PlantUML text (the baseline, and the checklist for both)
# ---------------------------------------------------------------------------------------------

C4_ELEMENT_MACROS = {
    "Person",
    "Person_Ext",
    "System",
    "System_Ext",
    "SystemDb",
    "SystemDb_Ext",
    "SystemQueue",
    "SystemQueue_Ext",
    "Container",
    "ContainerDb",
    "ContainerQueue",
    "Container_Ext",
    "ContainerDb_Ext",
    "ContainerQueue_Ext",
    "Component",
    "ComponentDb",
    "ComponentQueue",
    "Component_Ext",
    "ComponentDb_Ext",
    "ComponentQueue_Ext",
}
C4_TECH_MACROS = {m for m in C4_ELEMENT_MACROS if m.startswith(("Container", "Component"))}
C4_REL = re.compile(r"^\s*(Bi)?Rel(_[A-Za-z]+)?\s*\(")
UML_ELEMENT = re.compile(
    r"^\s*(component|database|queue|actor|node|storage|folder|cloud|frame|rectangle|"
    r"interface|artifact|agent|boundary|collections|entity|control)\b|^\s*\[[^\]]+\]",
    re.IGNORECASE,
)
UML_ARROW = re.compile(r"(-+|\.+)(>|\(|\|>)|<(-+|\.+)|\)(-+|\.+)|\s--?\s")
FENCE = re.compile(r"```(?:plantuml|puml|uml)?\s*\n(.*?)```", re.DOTALL)
BRACKETED = re.compile(r"(?<!\[)\[([^\[\]]+)\](?!\])")


@dataclass
class _Call:
    name: str
    args: list[str]


def _macro_calls(source: str) -> list[_Call]:
    """C4-PlantUML macro calls with their positional arguments (quote-aware)."""
    calls: list[_Call] = []
    for match in re.finditer(r"\b([A-Za-z_]+)\s*\(", source):
        name, i, depth, quoted, args, current = match.group(1), match.end(), 1, False, [], ""
        while i < len(source) and depth:
            ch = source[i]
            if ch == '"':
                quoted = not quoted
            elif not quoted and ch == "(":
                depth += 1
            elif not quoted and ch == ")":
                depth -= 1
                if not depth:
                    break
            elif not quoted and ch == "," and depth == 1:
                args.append(current.strip())
                current = ""
                i += 1
                continue
            current += ch
            i += 1
        args.append(current.strip())
        positional = [a.strip('"') for a in args if not a.startswith("$")]
        calls.append(_Call(name, positional))
    return calls


def extract_plantuml(text: str) -> str:
    """Pull the diagram out of a free-text LLM answer (fenced block or @startuml…@enduml)."""
    fenced = FENCE.search(text)
    body = fenced.group(1) if fenced else text
    start, end = body.find("@startuml"), body.rfind("@enduml")
    if start != -1 and end != -1:
        body = body[start : end + len("@enduml")]
    elif "@startuml" not in body:
        body = "@startuml\n" + body.strip() + "\n@enduml"
    return body.strip() + "\n"


def _code_lines(source: str) -> list[str]:
    skip = ("'", "title", "skinparam", "!", "@", "|", "legend", "endlegend", "note", "end note")
    return [ln for ln in source.splitlines() if ln.strip() and not ln.strip().startswith(skip)]


def _uml_relationship(line: str) -> bool:
    return bool(UML_ARROW.search(line)) and not C4_REL.match(line)


def _uml_declaration(line: str) -> bool:
    return bool(UML_ELEMENT.match(line)) and not _uml_relationship(line)


def _uml_elements(lines: list[str]) -> list[str]:
    """Declared UML elements plus components written only as [Name] inside relationships."""
    declared = [ln for ln in lines if _uml_declaration(ln)]
    named = {m.group(1) for ln in declared for m in BRACKETED.finditer(ln)}
    inline = {m.group(1) for ln in lines if _uml_relationship(ln) for m in BRACKETED.finditer(ln)}
    return declared + [f"[{name}]" for name in sorted(inline - named)]


def puml_stats(source: str) -> DiagramStats:
    calls = _macro_calls(source)
    c4_elements = [c for c in calls if c.name in C4_ELEMENT_MACROS]
    lines = _code_lines(source)
    uml_elements = [] if c4_elements else _uml_elements(lines)
    relationships = [ln for ln in lines if C4_REL.match(ln)] or [
        ln for ln in lines if _uml_relationship(ln)
    ]
    stores = [c for c in c4_elements if c.name.endswith(("Db", "Queue", "Db_Ext", "Queue_Ext"))]
    stores_uml = [ln for ln in uml_elements if re.match(r"\s*(database|queue|storage)\b", ln)]
    traced = sum(
        1
        for ln in lines
        if REQUIREMENT_ID_PATTERN.search(ln)
        and (
            _uml_declaration(ln) or any(ln.lstrip().startswith(m + "(") for m in C4_ELEMENT_MACROS)
        )
    )
    return DiagramStats(
        people=sum(1 for c in c4_elements if c.name.startswith("Person"))
        + sum(1 for ln in uml_elements if ln.strip().lower().startswith("actor")),
        external_systems=sum(1 for c in c4_elements if c.name.endswith("_Ext")),
        containers=sum(1 for c in c4_elements if c.name.startswith("Container")),
        components=sum(1 for c in c4_elements if c.name.startswith("Component"))
        + sum(1 for ln in uml_elements if re.match(r"\s*(component\b|\[)", ln, re.IGNORECASE)),
        interfaces=len(re.findall(r"^\s*(\(\)|interface\b)", source, re.MULTILINE)),
        relationships=len(relationships),
        elements=len(c4_elements) or len(uml_elements),
        traced_elements=traced,
        datastore_containers=len(stores) or len(stores_uml),
        datastore_technologies=detect_technologies(source),
        basis="parsed from PlantUML text (keyword match)",
    )


def notation_checklist(sources: list[str]) -> NotationScore:
    """Mechanical version of the C4 review checklist, over one or more PlantUML diagrams."""
    joined = "\n".join(sources)
    calls = _macro_calls(joined)
    c4_elements = [c for c in calls if c.name in C4_ELEMENT_MACROS]
    rels = [c for c in calls if re.fullmatch(r"(Bi)?Rel(_[A-Za-z]+)?", c.name)]
    lines = _code_lines(joined)
    uml_rels = [ln for ln in lines if _uml_relationship(ln)]

    def ratio(good: int, total: int) -> tuple[bool, str]:
        return (total > 0 and good == total), f"{good} of {total}"

    titled = sum(1 for s in sources if re.search(r"^\s*title\s+\S", s, re.MULTILINE))
    legend = sum(
        1
        for s in sources
        if re.search(r"SHOW_LEGEND|LAYOUT_WITH_LEGEND|^\s*legend\b", s, re.MULTILINE)
    )
    if c4_elements:
        typed = (True, f"{len(c4_elements)} C4-typed elements")
        described = ratio(
            sum(1 for c in c4_elements if len(c.args) >= 3 and c.args[-1]), len(c4_elements)
        )
        tech_elements = [c for c in c4_elements if c.name in C4_TECH_MACROS]
        tech = ratio(
            sum(1 for c in tech_elements if len(c.args) >= 3 and c.args[2]), len(tech_elements)
        )
    else:
        uml = _uml_elements(lines)
        typed = ratio(
            sum(
                1
                for ln in uml
                if "<<" in ln
                or ln.strip().lower().startswith(("actor", "database", "queue", "interface"))
            ),
            len(uml),
        )
        described = (False, "UML elements carry no descriptions")
        tech = (False, "no technology stated on elements")
    if rels:
        labelled = ratio(
            sum(
                1
                for r in rels
                if len(r.args) >= 3
                and r.args[2].strip().lower() not in GENERIC_LABELS
                and len(r.args[2]) > 2
            ),
            len(rels),
        )
        # Only where applicable: between processes. A person using an application, and calls
        # between components (all inside one container on a component diagram), need none.
        macro = {c.args[0]: c.name for c in c4_elements if c.args}
        needing = [
            r
            for r in rels
            if len(r.args) >= 2
            and not any(macro.get(a, "").startswith("Person") for a in r.args[:2])
            and not all(macro.get(a, "").startswith("Component") for a in r.args[:2])
        ]
        protocols = ratio(sum(1 for r in needing if len(r.args) >= 4 and r.args[3]), len(needing))
    else:
        labelled = ratio(
            sum(
                1
                for ln in uml_rels
                if re.search(r":\s*\S{3,}", ln)
                and ln.split(":", 1)[1].strip().lower() not in GENERIC_LABELS
            ),
            len(uml_rels),
        )
        protocols = ratio(
            sum(
                1
                for ln in uml_rels
                if ":" in ln
                and re.search(
                    r"\[[^\]]+\]|https?|sql|jdbc|grpc|amqp|smtp|tcp", ln.split(":", 1)[1], re.I
                )
            ),
            len(uml_rels),
        )
    items = [
        ChecklistItem(
            item="Every diagram has a title",
            passed=titled == len(sources),
            detail=f"{titled} of {len(sources)}",
        ),
        ChecklistItem(
            item="Every diagram has a key/legend",
            passed=legend == len(sources),
            detail=f"{legend} of {len(sources)}",
        ),
        ChecklistItem(
            item="The type of every element is explicit", passed=typed[0], detail=typed[1]
        ),
        ChecklistItem(
            item="Every element has a description", passed=described[0], detail=described[1]
        ),
        ChecklistItem(
            item="Containers and components state their technology", passed=tech[0], detail=tech[1]
        ),
        ChecklistItem(
            item="Every relationship has a specific label", passed=labelled[0], detail=labelled[1]
        ),
        ChecklistItem(
            item="Relationships between processes state their protocol",
            passed=protocols[0],
            detail=protocols[1],
        ),
    ]
    passed = sum(1 for i in items if i.passed)
    return NotationScore(
        items=items, passed=passed, total=len(items), percent=round(100 * passed / len(items), 1)
    )


_ID_SHORTHAND = re.compile(r"\b(N?FR)-(\d+)((?:\s*/\s*\d+)+)", re.IGNORECASE)


def mentioned_requirement_ids(text: str) -> set[str]:
    """IDs written anywhere in free text, including shorthand such as "FR-08/09"."""
    found = {normalise_requirement_id(m.group(0)) for m in REQUIREMENT_ID_PATTERN.finditer(text)}
    for m in _ID_SHORTHAND.finditer(text):
        for number in re.findall(r"\d+", m.group(3)):
            found.add(normalise_requirement_id(f"{m.group(1)}-{number}"))
    return found


def text_coverage(diagram: str, source_text: str) -> Coverage:
    """Baseline coverage: requirement IDs from the input that appear anywhere in the diagram."""
    ids = requirement_ids_in_text(source_text)
    mentioned = mentioned_requirement_ids(diagram)
    covered = [rid for rid in ids if rid in mentioned]
    return Coverage(
        covered=len(covered),
        total=len(ids),
        percent=round(100 * len(covered) / len(ids), 1) if ids else 0.0,
        uncovered=[rid for rid in ids if rid not in mentioned],
        basis="requirement IDs mentioned anywhere in the diagram",
    )
