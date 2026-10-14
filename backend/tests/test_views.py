from archdraft.c4.views import (
    SYSTEM_ID,
    View,
    all_views,
    component_view,
    container_view,
    context_view,
)
from tests.c4_fixtures import banking_model, relationship


def pairs(view: View) -> set[tuple[str, str]]:
    return {(r.source, r.target) for r in view.relationships}


def test_one_context_one_container_and_a_component_view_per_application() -> None:
    views = all_views(banking_model())
    assert [v.kind for v in views] == ["context", "container", "component"]
    assert views[2].scope_id == "api"  # only the API container has components


def test_context_view_collapses_the_system_to_one_box() -> None:
    view = context_view(banking_model())
    assert {e.id for e in view.elements} == {"customer", "mainframe", "email", SYSTEM_ID}
    assert pairs(view) == {
        ("customer", SYSTEM_ID),
        (SYSTEM_ID, "mainframe"),
        (SYSTEM_ID, "email"),
        ("email", "customer"),
    }
    assert view.title == "System Context diagram for Internet Banking System"


def test_container_view_lifts_component_relationships_to_their_container() -> None:
    model = banking_model()
    model.relationships = [r for r in model.relationships if r.id not in {"c1", "c3"}]
    view = container_view(model)
    assert ("spa", "api") in pairs(view)  # from spa -> signin / accounts / reset components
    assert ("api", "db") in pairs(view)  # from the security component
    assert ("api", "api") not in pairs(view)  # component-to-component calls disappear
    merged = next(r for r in view.relationships if (r.source, r.target) == ("spa", "api"))
    assert merged.description.endswith("and 1 more")  # last resort without a written label
    assert merged.technology == "JSON/HTTPS"
    assert set(merged.relationship_ids) == {"r5", "r6", "r8"}


def test_an_explicit_relationship_at_the_view_level_wins() -> None:
    view = container_view(banking_model())
    arrow = next(r for r in view.relationships if (r.source, r.target) == ("spa", "api"))
    assert arrow.description == "Makes API calls to"
    assert set(arrow.relationship_ids) == {"c1", "r5", "r6", "r8"}


def test_system_relationships_name_the_context_arrows_and_vanish_below() -> None:
    model = banking_model()
    context = context_view(model)
    arrow = next(r for r in context.relationships if r.source == "customer")
    assert arrow.description == "Views account balances, and makes payments using"
    for view in all_views(model)[1:]:
        assert all(SYSTEM_ID not in (r.source, r.target) for r in view.relationships)


def test_merged_arrows_take_the_label_one_level_up() -> None:
    model = banking_model()
    model.components.append(
        model.components[1].model_copy(
            update={"id": "spa-client", "container_id": "spa", "name": "API Client"}
        )
    )
    for rid in ("r5", "r6", "r8"):
        relationship(model, rid).source = "spa-client"
    view = component_view(model, "spa")
    arrow = next(r for r in view.relationships if (r.source, r.target) == ("spa-client", "api"))
    assert arrow.description == "Makes API calls to"  # the SPA -> API container relationship
    assert arrow.technology == "JSON/HTTPS"


def test_component_view_shows_the_containers_components_and_their_neighbours() -> None:
    view = component_view(banking_model(), "api")
    inside = {e.id for e in view.elements if e.in_scope}
    outside = {e.id for e in view.elements if not e.in_scope}
    assert inside == {"signin", "accounts", "reset", "security", "facade", "mailer"}
    assert outside == {"spa", "mobile", "db", "mainframe", "email"}
    assert "web-app" not in outside and "customer" not in outside  # not directly connected
    assert ("security", "db") in pairs(view) and ("signin", "security") in pairs(view)
    assert view.title == "Component diagram for Internet Banking System - API Application"


def test_message_relationships_are_marked_async() -> None:
    model = banking_model()
    relationship(model, "c3").operation = "publishes"  # api -> db
    rel = next(
        r for r in container_view(model).relationships if (r.source, r.target) == ("api", "db")
    )
    assert rel.is_async
