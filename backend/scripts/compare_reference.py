"""Compare a generated run with a published reference component diagram.

Draws the reference model (archdraft.references) with the same renderer as the runs, and lists
the reference's components next to the run's, paired by name. The pairing is a reading aid, not a
grade: a component can do the same job under a different name, so read the table with the
diagrams side by side (the independent judge in the app grades the design itself).

    python scripts/compare_reference.py internet_banking data/<run id>.json [--out folder]
    python scripts/compare_reference.py online_store data/<run id>.json
"""

import argparse
import json
import re
import sys
from pathlib import Path

from archdraft.references import banking_model, online_store_model
from archdraft.render.plantuml import model_to_puml
from archdraft.render.svg import render_svgs
from archdraft.schema import SERVER_CONTAINER_TYPES, C4Model, Component

REFERENCES = {
    "internet_banking": ("c4model.com, Internet Banking System", banking_model),
    "online_store": ("GeeksforGeeks, Online Store", online_store_model),
}
# Words that name a component's kind rather than its job.
KIND_WORDS = {
    "component", "controller", "service", "repository", "gateway", "facade", "adapter", "api",
    "manager", "handler", "module", "view", "the", "and", "of", "system",
}  # fmt: skip
# Different words for the same job, mapped to one.
SYNONYMS = {
    "sign": "auth", "signin": "auth", "login": "auth", "authentication": "auth",
    "security": "auth", "credential": "auth", "password": "auth",
    "mail": "email", "e": "email", "notification": "email",
    "summary": "account", "dashboard": "account", "balance": "account",
    "catalog": "product", "catalogue": "product", "profile": "customer",
}  # fmt: skip
MIN_OVERLAP = 0.5


def words(text: str) -> set[str]:
    tokens = {w.rstrip("s") for w in re.findall(r"[a-z]+", text.lower())}
    tokens = {SYNONYMS.get(w, w) for w in tokens}
    return (tokens - KIND_WORDS) or tokens


def jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def overlap(a: Component, b: Component) -> float:
    """Name similarity, with the descriptions as a small tie-breaker."""
    return jaccard(words(a.name), words(b.name)) + 0.1 * jaccard(
        words(a.description), words(b.description)
    )


def pair(
    reference: list[Component], generated: list[Component]
) -> list[tuple[Component | None, Component | None]]:
    """Greedy best-first pairing by word overlap; unpaired components stay on their own row."""
    scored = sorted(
        ((overlap(r, g), r, g) for r in reference for g in generated),
        key=lambda t: t[0],
        reverse=True,
    )
    used_r: set[str] = set()
    used_g: set[str] = set()
    rows: list[tuple[Component | None, Component | None]] = []
    for score, r, g in scored:
        if score < MIN_OVERLAP or r.id in used_r or g.id in used_g:
            continue
        used_r.add(r.id)
        used_g.add(g.id)
        rows.append((r, g))
    rows += [(r, None) for r in reference if r.id not in used_r]
    rows += [(None, g) for g in generated if g.id not in used_g]
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("reference", choices=sorted(REFERENCES))
    parser.add_argument("run", type=Path, help="A saved run JSON from data/")
    parser.add_argument("--out", type=Path, help="Folder for the reference diagrams as SVG")
    args = parser.parse_args()

    source, build = REFERENCES[args.reference]
    reference = build()
    run = json.loads(args.run.read_text(encoding="utf-8"))
    if not run.get("model"):
        print(
            "This run has no model (a baseline run); compare its diagram by eye.", file=sys.stderr
        )
        return 1
    generated = C4Model.model_validate(run["model"])

    print(f"## {reference.system_name}: reference ({source}) vs run {args.run.stem}\n")
    # Both references decompose a server-side application, so only server-side components are
    # paired; browser and mobile views are listed separately.
    apps = {c.id: c for c in generated.containers}
    server = [
        c for c in generated.components if apps[c.container_id].type in SERVER_CONTAINER_TYPES
    ]
    clients = [c for c in generated.components if c not in server]
    print("| Reference component | Generated server-side component (application) |")
    print("|---|---|")
    rows = pair(reference.components, server)
    for r, g in rows:
        right = f"{g.name} ({apps[g.container_id].name})" if g else "—"
        print(f"| {r.name if r else '—'} | {right} |")
    paired = sum(1 for r, g in rows if r and g)
    print(
        f"\n{paired} of {len(reference.components)} reference components have a counterpart with "
        f"a similar name; the run has {len(server)} server-side components."
    )
    if clients:
        by_app: dict[str, list[str]] = {}
        for c in clients:
            by_app.setdefault(apps[c.container_id].name, []).append(c.name)
        listed = "; ".join(f"{app}: {', '.join(names)}" for app, names in by_app.items())
        print(f"Client-side components, not part of the reference diagram: {listed}.")

    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        diagrams = {f"reference-{d.id}": d.puml for d in model_to_puml(reference)}
        for name, svg in render_svgs(diagrams).items():
            (args.out / f"{name}.svg").write_text(svg, encoding="utf-8")
        print(f"\nReference diagrams written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
