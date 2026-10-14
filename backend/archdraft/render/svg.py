"""PlantUML source -> SVG, rendered locally with the PlantUML jar (no server, nothing sent out).

All diagrams of one run are rendered by a single Java process. PlantUML runs with the SANDBOX
security profile, which blocks `!include` of local files and URLs: the baseline's PlantUML is
written by the LLM and must not be able to read the machine. The C4 library still loads from
PlantUML's built-in standard library.
"""

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from archdraft import config

TIMEOUT_SECONDS = 90
SETUP_HINT = "Run `python scripts/setup_plantuml.py` in the backend folder (needs Java 11+)."


class RenderError(RuntimeError):
    """PlantUML could not run at all (missing Java or jar, timeout)."""


def available() -> str | None:
    """None if rendering can work, otherwise a message saying what is missing."""
    if not shutil.which("java"):
        return f"Java is not installed, so diagrams cannot be drawn. {SETUP_HINT}"
    if not config.plantuml_jar().is_file():
        return f"PlantUML is not installed. {SETUP_HINT}"
    return None


def render_svgs(sources: dict[str, str]) -> dict[str, str]:
    """Render each PlantUML source to SVG. Returns {name: svg}; raises RenderError if PlantUML
    cannot run. A diagram with a syntax error still yields PlantUML's own error SVG, and
    `syntax_error(svg)` tells you so."""
    problem = available()
    if problem:
        raise RenderError(problem)
    if not sources:
        return {}
    with tempfile.TemporaryDirectory(prefix="archdraft-puml-") as tmp:
        folder = Path(tmp)
        names = {name: f"d{i:02d}" for i, name in enumerate(sources)}
        for name, stem in names.items():
            (folder / f"{stem}.puml").write_text(sources[name], encoding="utf-8")
        env = {**os.environ, "PLANTUML_SECURITY_PROFILE": "SANDBOX", "JAVA_TOOL_OPTIONS": ""}
        command = [
            "java",
            "-Djava.awt.headless=true",
            "-jar",
            str(config.plantuml_jar()),
            "-tsvg",
            "-charset",
            "UTF-8",
            "-nometadata",
            *(str(folder / f"{stem}.puml") for stem in names.values()),
        ]
        try:
            subprocess.run(command, env=env, capture_output=True, timeout=TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired as exc:
            raise RenderError(f"PlantUML took longer than {TIMEOUT_SECONDS} s.") from exc
        result: dict[str, str] = {}
        for name, stem in names.items():
            svg = folder / f"{stem}.svg"
            if svg.is_file():
                result[name] = svg.read_text(encoding="utf-8")
        return result


def syntax_error(svg: str) -> str | None:
    """PlantUML draws syntax errors as an image; detect that and return the message."""
    if "Syntax Error?" in svg or "Error line" in svg or "cannot include" in svg.lower():
        texts = [t.strip() for t in re.findall(r">([^<>]+)</text>", svg) if t.strip()]
        return " ".join(texts[:8]) or "PlantUML reported a syntax error."
    return None
