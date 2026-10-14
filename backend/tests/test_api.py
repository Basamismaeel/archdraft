from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from archdraft import service
from archdraft.api import app
from archdraft.config import ConfigError
from tests.conftest import BANKING_REQUIREMENTS, StubLlm, stub_answers

client = TestClient(app)


def test_samples_ship_both_requirement_sets() -> None:
    samples = {s["id"]: s for s in client.get("/api/samples").json()}
    assert {"library", "car_sales"} <= samples.keys()
    assert samples["car_sales"]["title"] == "Car Sales Marketplace"
    assert "FR-20:" in samples["car_sales"]["text"]


def test_generate_then_list_and_reload(monkeypatch: pytest.MonkeyPatch, tmp_data_dir: Path) -> None:
    stub = StubLlm(model="stub", responses=stub_answers())
    monkeypatch.setattr(service, "resolve_model", lambda: stub)

    response = client.post(
        "/api/generate", json={"requirements_text": BANKING_REQUIREMENTS, "mode": "pipeline"}
    )
    assert response.status_code == 200
    body = response.json()
    for key in ("model", "views", "validation_errors", "coverage", "notation", "timings"):
        assert key in body
    assert body["coverage"] == {
        "covered": 5,
        "total": 5,
        "percent": 100.0,
        "uncovered": [],
        "basis": "requirements cited by at least one element or relationship",
    }

    listed = client.get("/api/projects").json()
    assert [p["id"] for p in listed] == [body["id"]]
    reloaded = client.get(f"/api/projects/{body['id']}").json()
    assert [v["puml"] for v in reloaded["views"]] == [v["puml"] for v in body["views"]]


def test_saved_runs_are_redrawn_in_the_current_style_when_opened(
    monkeypatch: pytest.MonkeyPatch, tmp_data_dir: Path
) -> None:
    import json

    from archdraft.render.plantuml import DIAGRAM_STYLE_VERSION

    stub = StubLlm(model="stub", responses=stub_answers())
    monkeypatch.setattr(service, "resolve_model", lambda: stub)
    body = client.post(
        "/api/generate", json={"requirements_text": BANKING_REQUIREMENTS, "mode": "pipeline"}
    ).json()
    assert body["diagram_style"] == DIAGRAM_STYLE_VERSION

    # Pretend the run was saved by an earlier version, with the diagrams drawn differently.
    path = tmp_data_dir / f"{body['id']}.json"
    saved = json.loads(path.read_text())
    del saved["diagram_style"]
    for view in saved["views"]:
        view["puml"], view["svg"] = "@startuml\nold\n@enduml\n", "<svg>old</svg>"
    path.write_text(json.dumps(saved))

    reloaded = client.get(f"/api/projects/{body['id']}").json()
    assert [v["puml"] for v in reloaded["views"]] == [v["puml"] for v in body["views"]]
    assert reloaded["diagram_style"] == DIAGRAM_STYLE_VERSION
    assert reloaded["model"] == body["model"]
    assert json.loads(path.read_text())["diagram_style"] == DIAGRAM_STYLE_VERSION  # saved back


def test_runs_from_older_versions_are_listed_but_refused(tmp_data_dir: Path) -> None:
    import json

    (tmp_data_dir / "old-run.json").write_text(
        json.dumps({"created_at": "2026-10-06T05:00:00+00:00", "mode": "pipeline", "mermaid": "x"})
    )
    listed = client.get("/api/projects").json()
    assert listed[0]["legacy"] is True
    response = client.get("/api/projects/old-run")
    assert response.status_code == 410 and "older ArchDraft" in response.json()["detail"]


def test_missing_configuration_is_a_readable_503(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_key() -> str:
        raise ConfigError("GOOGLE_API_KEY is not set.")

    monkeypatch.setattr(service, "resolve_model", no_key)
    response = client.post("/api/generate", json={"requirements_text": "FR-01: x"})
    assert response.status_code == 503
    assert "GOOGLE_API_KEY" in response.json()["detail"]


def test_unknown_or_unsafe_project_id_is_404(tmp_data_dir: Path) -> None:
    assert client.get("/api/projects/does-not-exist").status_code == 404
    assert client.get("/api/projects/..%2F..%2Fetc%2Fpasswd").status_code == 404


def test_stream_reports_each_node_then_the_result(
    monkeypatch: pytest.MonkeyPatch, tmp_data_dir: Path
) -> None:
    import json

    stub = StubLlm(model="stub", responses=stub_answers())
    monkeypatch.setattr(service, "resolve_model", lambda: stub)
    with client.stream(
        "POST", "/api/generate/stream", json={"requirements_text": BANKING_REQUIREMENTS}
    ) as response:
        lines = [json.loads(line) for line in response.iter_lines() if line]
    steps = [line["node"] for line in lines if line["type"] == "step"]
    assert steps[:2] == ["prepare_input", "requirements_analyst"]
    assert steps[-1] == "render_views"
    assert lines[-1]["type"] == "result"
    assert lines[-1]["result"]["review"]["obligation_checks"]


def test_stream_reports_errors_as_a_line(monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    def no_key() -> str:
        raise ConfigError("GOOGLE_API_KEY is not set.")

    monkeypatch.setattr(service, "resolve_model", no_key)
    with client.stream("POST", "/api/generate/stream", json={"requirements_text": "FR-01: x"}) as r:
        lines = [json.loads(line) for line in r.iter_lines() if line]
    assert lines == [{"type": "error", "status": 503, "detail": "GOOGLE_API_KEY is not set."}]
