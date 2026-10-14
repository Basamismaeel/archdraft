"""Renders with the real PlantUML jar. Skipped when Java or the jar is not installed."""

import pytest

from archdraft.render import svg
from archdraft.render.plantuml import model_to_puml
from tests.c4_fixtures import banking_model

pytestmark = pytest.mark.skipif(
    svg.available() is not None, reason="PlantUML not installed (scripts/setup_plantuml.py)"
)


def test_all_banking_diagrams_render_with_clickable_elements() -> None:
    sources = {diagram.id: diagram.puml for diagram in model_to_puml(banking_model())}
    rendered = svg.render_svgs(sources)
    assert rendered.keys() == sources.keys()
    for name, image in rendered.items():
        assert image.lstrip().startswith("<svg"), name
        assert svg.syntax_error(image) is None, name
        assert 'href="#el-' in image, name


def test_sandbox_blocks_reading_local_files() -> None:
    evil = "@startuml\n!include /etc/passwd\n[a]\n@enduml\n"
    rendered = svg.render_svgs({"evil": evil})["evil"]
    assert svg.syntax_error(rendered) is not None
    assert "root:" not in rendered


def test_a_syntax_error_is_reported_not_raised() -> None:
    rendered = svg.render_svgs({"bad": "@startuml\n[a] -->>>> \n@enduml\n"})["bad"]
    assert svg.syntax_error(rendered)
