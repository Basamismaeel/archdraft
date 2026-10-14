import re

from archdraft.c4.views import all_views, component_view, container_view, context_view
from archdraft.render.plantuml import (
    aliases,
    c4_view_to_puml,
    model_to_puml,
    text,
    uml_container_puml,
    uml_system_puml,
)
from tests.c4_fixtures import banking_model, relationship


def test_the_diagram_set_covers_every_level() -> None:
    diagrams = model_to_puml(banking_model())
    assert [(d.id, d.kind, d.scope_id) for d in diagrams] == [
        ("context", "context", None),
        ("container", "container", None),
        ("component-api", "component", "api"),
        ("uml", "uml", None),
        ("uml-api", "uml", "api"),
    ]
    assert (
        diagrams[-1].title == "UML component diagram for Internet Banking System - API Application"
    )


def test_every_diagram_is_a_complete_plantuml_document_with_a_title() -> None:
    for diagram in model_to_puml(banking_model()):
        source = diagram.puml
        assert source.startswith("@startuml\n") and source.rstrip().endswith("@enduml")
        assert re.search(r"^title .+", source, re.MULTILINE)
        if diagram.kind != "uml":
            assert "SHOW_LEGEND()" in source  # C4 notation: every diagram has a key
        else:
            assert "legend right" in source


def test_c4_views_use_the_offline_c4_plantuml_library() -> None:
    model = banking_model()
    assert "!include <C4/C4_Context>" in c4_view_to_puml(context_view(model), model)
    assert "!include <C4/C4_Container>" in c4_view_to_puml(container_view(model), model)
    assert "!include <C4/C4_Component>" in c4_view_to_puml(component_view(model, "api"), model)


def test_element_types_map_to_c4_macros() -> None:
    model = banking_model()
    container = c4_view_to_puml(container_view(model), model)
    assert 'Person(e_customer, "Personal Banking Customer",' in container
    assert 'System_Ext(e_mainframe, "Mainframe Banking System",' in container
    assert 'Container(e_api, "API Application", "Container: Java and Spring MVC",' in container
    assert 'ContainerDb(e_db, "Database", "Container: Oracle Database Schema",' in container
    assert 'System_Boundary(boundary, "Internet Banking System") {' in container

    component = c4_view_to_puml(component_view(model, "api"), model)
    assert 'Container_Boundary(boundary, "API Application") {' in component
    assert 'Component(e_signin, "Sign In Controller", "Component: Spring MVC Rest Controller",' in (
        component
    )


def test_component_view_nests_the_container_inside_its_software_system() -> None:
    """As on c4model.com: sibling containers share the system boundary with the container in
    scope; people and external systems stay outside it."""
    model = banking_model()
    lines = c4_view_to_puml(component_view(model, "api"), model).splitlines()
    system = lines.index('System_Boundary(system_boundary, "Internet Banking System") {')
    container = lines.index('  Container_Boundary(boundary, "API Application") {')
    assert system < container
    assert any(line.startswith("  ContainerDb(e_db,") for line in lines[system:container])
    assert any(line.startswith("    Component(e_signin,") for line in lines[container:])
    assert any(line.startswith("System_Ext(e_mainframe,") for line in lines[:system])


def test_c4_views_use_the_c4model_notation_style() -> None:
    model = banking_model()
    component = c4_view_to_puml(component_view(model, "api"), model)
    assert 'UpdateElementStyle("component", $bgColor="#FFFFFF"' in component
    assert '$type="Software System"' in component and '$type="Container"' in component
    assert '$sprite="c4_component"' in component
    assert 'Container(e_spa, "Single-Page Application",' in component
    assert '$sprite="c4_browser"' in component and '$sprite="c4_mobile"' in component
    context = c4_view_to_puml(context_view(model), model)
    assert "UpdateContainerBoundaryStyle" not in context


def test_every_element_links_back_to_the_model() -> None:
    model = banking_model()
    for view in all_views(model):
        source = c4_view_to_puml(view, model)
        for element in view.elements:
            assert f'$link="#el-{element.id}"' in source
    system = uml_system_puml(model)
    for element in [*model.people, *model.external_systems, *model.containers]:
        assert f"[[#el-{element.id}]]" in system
    api = uml_container_puml(model, "api")
    for element in [c for c in model.components if c.container_id == "api"]:
        assert f"[[#el-{element.id}]]" in api


def test_relationships_carry_label_and_technology() -> None:
    model = banking_model()
    component = c4_view_to_puml(component_view(model, "api"), model)
    assert 'Rel(e_security, e_db, "Reads from and writes to", "JDBC", $tags="sync")' in (component)
    assert 'Rel(e_signin, e_security, "Validates credentials with", $tags="sync")' in component
    context = c4_view_to_puml(context_view(model), model)
    assert 'Rel(e_customer, system, "Views account balances, and makes payments using"' in context


def test_async_relationships_are_tagged_and_explained_in_the_legend() -> None:
    model = banking_model()
    relationship(model, "c3").operation = "publishes"
    source = c4_view_to_puml(container_view(model), model)
    assert 'AddRelTag("sync", $lineStyle = DashedLine()' in source
    assert 'AddRelTag("async", $lineStyle = DottedLine()' in source
    assert '$tags="async"' in source


def test_requirement_ids_are_not_drawn() -> None:
    for diagram in model_to_puml(banking_model()):
        assert not re.search(r"\bN?FR-\d+", diagram.puml)


def test_uml_system_view_shows_containers_as_black_boxes_with_interfaces() -> None:
    source = uml_system_puml(banking_model())
    assert "skinparam componentStyle uml2" in source
    assert 'rectangle "Internet Banking System" <<system>> {' in source
    assert '  component "API Application" <<subsystem>> as e_api [[#el-api]]' in source
    assert '  database "Database" <<data store>> as e_db [[#el-db]]' in source
    assert 'actor "Personal Banking Customer" as e_customer' in source
    assert "<<component>> as" not in source  # components only on the per-container diagrams
    # The API offers Sign In API to the SPA: a ball on the API, a socket on the SPA.
    assert "if_i_signin -- e_api" in source
    assert "e_spa --( if_i_signin : Submits sign-in requests to\\n[JSON/HTTPS]" in source
    # ISecurity is only used inside the API: not shown at this level.
    assert "i_security" not in source
    # Relationships without an interface stay labelled dependencies.
    assert "e_api ..> e_db : Reads from and writes to\\n[JDBC]" in source
    # The SPA -> API container relationship is drawn through the interfaces, not twice.
    assert "e_spa ..> e_api" not in source


def test_uml_container_view_opens_one_container_with_ports_and_delegation() -> None:
    source = uml_container_puml(banking_model(), "api")
    assert 'component "API Application" <<subsystem>> as e_api [[#el-api]] {' in source
    assert '  component "Sign In Controller" <<component>> as e_signin' in source
    # Sign In API is used from the SPA (another container): offered on a port with delegation.
    assert '  portin " " as port_i_signin' in source
    assert "if_i_signin -- port_i_signin" in source
    assert "port_i_signin --> e_signin : <<delegate>>" in source
    assert "e_spa --( if_i_signin : Submits sign-in requests to\\n[JSON/HTTPS]" in source
    # ISecurity is only used inside the API container: lollipop on the component itself.
    assert "  ifin_i_security -- e_security" in source
    assert "e_signin --( ifin_i_security : Validates credentials with" in source
    # Neighbours appear as black boxes; unrelated elements do not appear.
    assert 'database "Database" <<data store>> as e_db' in source
    assert "e_security ..> e_db : Reads from and writes to\\n[JDBC]" in source
    assert "e_customer" not in source and "e_web_app" not in source


def test_uml_container_view_shows_interfaces_it_requires_from_other_containers() -> None:
    model = banking_model()
    client = model.components[1].model_copy(
        update={"id": "spa-client", "container_id": "spa", "name": "API Client", "provides": []}
    )
    model.components.append(client)
    next(r for r in model.relationships if r.id == "r6").source = "spa-client"
    source = uml_container_puml(model, "spa")
    # The API is a black box here, showing only the interface the SPA plugs into.
    assert 'component "API Application" <<subsystem>> as e_api [[#el-api]]' in source
    assert '() "Accounts API" as ifx_i_accounts' in source
    assert "ifx_i_accounts -- e_api" in source
    assert "e_spa_client --( ifx_i_accounts : Requests account summaries from" in source
    assert "e_signin" not in source  # the API's components stay hidden


def test_text_and_aliases_are_safe() -> None:
    assert text('Say "hi" for $5\nnow') == "Say 'hi' for ＄5 now"
    model = banking_model()
    model.containers[0].id = "web app!"
    ids = aliases(model)
    assert ids["web app!"] == "e_web_app_"
    assert len(set(ids.values())) == len(ids)
