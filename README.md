# ArchDraft

ArchDraft turns software requirements into a **component diagram** of the system and draws it with **PlantUML**, in two notations:

- the **C4 Component diagram** ([c4model.com](https://c4model.com/diagrams/component)) for each application: its controllers, services, repositories and gateways, the neighbouring applications and data stores, and the people and external systems that use them;
- the **UML 2 component diagram** for each application («subsystem»): its «component» parts with the interfaces they provide (lollipops) and require (sockets), ports and «delegate» connectors where an interface is offered across the subsystem boundary, plus one diagram of all subsystems as black boxes.

To get there it follows the C4 method, so the same model also gives the two supporting views: the **System Context** (the system, its users and the external systems around it) and the **Containers** (the applications and data stores the components live in, with technologies and protocols).

All diagrams are views of **one model**, so names and relationships agree across levels: the validator checks that every arrow on the System Context and Container diagrams is backed by the level below, and that each has its own label. Every element and relationship in the model records which requirements make it necessary. The diagrams themselves stay textbook-clean; click any element to see its requirements.

It is built on **Google's Agent Development Kit (ADK) 2.11** with Gemini. Five agents work towards the component diagram in turn, and deterministic rules check the result against the C4 abstractions, the C4 notation rules and the requirements. An independent judge grades ArchDraft and a naive one-prompt baseline against the same design obligations, so each improvement can be measured.

**Live demo:** <https://basamismaeel.github.io/archdraft/> replays real Gemini runs saved from ArchDraft. It has no backend and no API key, so it cannot generate from new requirements: run it locally for that (below).


## Parallel functional architecture design

The default **local** frontend now opens the independent design module. It accepts functional requirements (FR identifiers), a system name and architecture style. An optional `merged_analysis.json` from the upstream requirements stage must preserve the same IDs and text. This module does not run requirements-analysis agents or non-functional/ATAM evaluation.

A LangGraph controller launches Gemini, Qwen and Nemotron branches concurrently. Each receives the exact same initial instructions, source requirements and JSON schema. Each branch then uses the same component-design template with its own decomposition. Component output is paged (one component and up to three relationships per page, ten pages maximum) to accommodate restrictive free API limits. The aggregator starts only after **all three complete candidates** arrive; any branch failure produces an incomplete run with preserved evidence rather than an apparent consensus from fewer models.

The Gemini aggregator selects a complete candidate or reconciles compatible decisions. Existing deterministic C4 checks, verbatim source checks and Level-3 component traceability validate the selected draft. Up to two correction rounds are allowed. Remaining errors produce **Revision needed**, never automatic acceptance. Citation coverage does not establish functional correctness; all drafts require human review.

Copy `.env.example` to `.env` and set backend-only `GOOGLE_API_KEY`, `GROQ_API_KEY` and `OPENROUTER_API_KEY`. Default models are `gemini-3.8-flash`, `qwen/qwen3.8-27b` and `nvidia/nemotron-3-ultra-550b-a55b:free`. Set `GEMINI_FALLBACK_MODEL=gemini-3.5-flash-lite` for the lighter backup during Gemini overload. Exact prompts, schemas, provider request bodies (without authentication headers), responses, token usage and actual answering model names are shown in **Prompts & run evidence** and can be downloaded. Initial prompt SHA-256 hashes verify equality across branches.

Start the API and frontend using the commands below. The earlier sequential comparison remains available at `/?workflow=legacy`; the public GitHub Pages build still replays its existing saved examples. New endpoints live under `/api/design/`; private run artifacts are stored in gitignored `data/design_runs/`. Provider quota failures remain visible and retries are bounded; free endpoints are capacity-limited. No credentials or private runs belong in commits.


---

## Run it

You need:
- **Python 3.11+**
- **Node.js 20+**
- **Java 11+** (it draws the diagrams)
- a **Gemini API key** (free from <https://aistudio.google.com/apikey>)

No Google Cloud project is needed.

### One-time setup

```bash
cp .env.example .env          # then open .env and paste your key after GOOGLE_API_KEY=
```

```bash
cd backend
python3 -m venv .venv         # python3 must be 3.11 or newer: check with python3 --version
.venv/bin/pip install -e ".[dev]"
.venv/bin/python scripts/setup_plantuml.py     # downloads PlantUML 1.2026.8 and checks its SHA-256
```

```bash
cd frontend
npm install
```

On Windows use `.venv\Scripts\...` instead of `.venv/bin/...`. Graphviz is not needed: ArchDraft uses PlantUML's built-in layout engine, so diagrams look the same on every machine. Set `PLANTUML_LAYOUT=dot` to use an installed Graphviz instead.

### Run (two terminals)

```bash
cd backend && .venv/bin/uvicorn archdraft.api:app --reload --port 8000
```

```bash
cd frontend && npm run dev
```

Open <http://localhost:5173>.

### Use it

1. Pick a sample (**Car Sales Marketplace**, **Library Management System**), or paste your own requirements. Number them `FR-01`, `NFR-01` … to keep your IDs.
2. Click **Generate**. The panel shows each agent as it finishes; a run takes 2–5 minutes.
3. Choose the notation with **C4 model** / **UML 2**, then the diagram with the tabs: **System Context**, **Container**, **Component: \<container\>** (one per application) in C4; **Whole system** and one tab per application container in UML. Switching notation keeps the scope (Container ↔ UML whole system, Component: API ↔ UML: API). Use **.puml** and **.svg** to download the PlantUML source or the drawing.
4. Click any element. The inspector shows:
   - its C4 type
   - its technology and responsibility
   - the full text of every requirement it satisfies
   - its provided interfaces (for components) or its components (for containers)
   - its relationships, and any problems found
5. With nothing selected, the inspector has four tabs:
   - **Requirements**: click one to highlight its elements. On the Container view, its components light up their container.
   - **Obligations**: each one with the critic's verdict.
   - **Review**: the critic's findings.
   - **Questions**: ambiguities to raise with the client.
6. The report strip shows:
   - requirement coverage
   - obligations met
   - the C4 notation checklist
   - validation errors and warnings
   - each pipeline step and how long it took
7. **Side by side** runs the same requirements through a naive one-prompt baseline ("create a UML component diagram in PlantUML"). **Grade both with an independent judge** scores the two against the same design obligations and the C4 checklist.

Every run is saved to `data/` and can be reopened from **Previous runs**. Runs from older ArchDraft versions are listed as "older version" and cannot be opened.

---

## How it works

```
requirements
  -> requirements_analyst   (Gemini)  actors, external systems, data classes, design obligations, open questions
  -> system_decomposer    (Gemini)  C4 levels 1-2: people, external systems, containers, their relationships
  -> component_designer     (Gemini)  C4 level 3: components + provided interfaces inside every application
                                      container, their relationships, one fulfilment per obligation
  -> merge_model            (code)    one hierarchical C4 model
  -> validate_model         (code)    C4 abstraction, notation and traceability rules
       REPAIR (once per round) -> component_reviser (Gemini) -> validate again
       REVIEW -> component_reviewer (Gemini): obligations + C4 review checklist
                   REVISE (once) -> component_reviser -> validate -> critic again
                   ACCEPT -> render_views (code): C4-PlantUML + UML PlantUML -> SVG with local PlantUML
```

It's an ADK graph `Workflow`: LLM agents for judgement, deterministic nodes for everything code can check or draw. The LLM never writes diagram syntax.

The model holds relationships at three levels: **System Context** (a person or external system and the software system as a whole, id `system`), **Container**, and **Component**. `backend/archdraft/c4/views.py` derives each view from the model with **implied relationships**: a component's call to the database becomes "API → Database" on the Container diagram, labelled by the explicit API → Database relationship. `backend/archdraft/render/plantuml.py` writes the PlantUML.

**C4 rules the model must satisfy** (`backend/archdraft/validation/rules.py`; errors trigger a repair round):

- **Abstractions:**
  - IDs are unique, and relationship endpoints exist (`system` only next to a person or external system).
  - Components live only inside application containers, never inside data stores.
  - Every API and worker container is decomposed into components.
  - Each queue or topic is its own container: a container named like a whole broker or bus gets a warning.
- **Consistent levels** (c4model.com: model first, then views):
  - Every way a person or external system interacts with the system has a System Context relationship in that direction, and every System Context relationship is backed by container-level ones.
  - Every arrow that component relationships imply between containers has an explicit container-level relationship, and every container-level relationship into or out of a decomposed container is carried by one of its components.
- **Notation** (from c4model.com's notation rules and review checklist):
  - Every element has a description.
  - Every container and component has one concrete technology.
  - Every relationship has a specific label: "Uses", "Calls" and similar are rejected.
  - Every relationship that crosses a process boundary states its protocol.
- **Data flows:**
  - Every data store is written to.
  - Every queue or topic has a publisher and a consumer.
  - Interfaces referenced by a relationship are provided by its target.
- **Traceability:**
  - Every element and relationship cites a requirement, and cited IDs exist.
  - Every requirement is cited or explained as unresolved, and none is dropped from the input.
  - Every design obligation is addressed by real elements, and fulfilments name only parts that exist.
- **Warnings** (never block): isolated elements, applications without components that may reasonably have none (a static web app, a client app), a technology given as alternatives ("X / Y"), blanket citations.

| Agent Garden role (from the project brief) | In ArchDraft |
|---|---|
| Requirements Analyst | `requirements_analyst` |
| Component Decomposition & Synthesizer | `system_decomposer` (C4 levels 1–2) and `component_designer` (level 3) |
| Constraint & Compliance Validator | deterministic `validate_model` **and** the `component_reviewer` agent |
| Diagram Code Generation | deterministic `render_views` → `render/plantuml.py` → local PlantUML |

**Modes** for comparison:
- `single_agent` is v1: one architect call produces the whole C4 model, then validation and repair.
- `baseline` is one naive prompt that writes PlantUML directly, rendered with the same local PlantUML.

---

## What this proves

- **Correct C4 abstractions, not boxes and lines.** The model has the C4 hierarchy (system, containers, components), the prompts teach the C4 definitions, and the rules enforce them. For example, a component in a database or a message broker drawn as one container is caught by code, not left to the model.
- **Notation that passes the C4 review checklist.** Every diagram has:
  - a title stating its type and scope
  - a generated legend
  - typed elements, each with a description and a technology
  - specific relationship labels, with protocols between processes

  `metrics.notation_checklist` scores this mechanically for ArchDraft and the baseline alike.
- **Real UML component notation.** PlantUML draws «component» icons, provided interfaces (lollipops) and required interfaces (sockets) joined ball-and-socket, dependencies, ports and delegation, as in UML 2 and the GeeksforGeeks reference. One diagram per container keeps each one readable.
- **Traceability that the design must honour.** Citations alone are not trusted. The analyst writes checkable obligations, the rules check that each is fulfilled by real parts, and the critic judges the design rather than its claims.
- **Measured, not asserted.** `backend/scripts/evaluate.py` runs the baseline, v1 (single agent) and v2 (full pipeline) several times on the same requirements. An independent judge grades all three against the same obligations and the C4 checklist, and the averages go to `docs/evaluation.md`.

---

## Why ADK

- **Version:** `google-adk==2.11.0`, pinned in `backend/pyproject.toml`, running locally against the Gemini API with an API key.
- **Pipeline root:** `archdraft_pipeline`, an ADK 2.x **graph `Workflow`**, defined in `backend/archdraft/agents/pipeline.py` and exposed as `root_agent` in `backend/archdraft/agents/agent.py`.
  - Graph workflows let plain Python functions (validation, merging, rendering) run as nodes next to LLM agents.
  - They support the conditional routing that the repair and revision loops need.
- **Reliability:**
  - An overloaded primary model (503/429) hands the call straight to the models listed in `GEMINI_FALLBACK_MODEL`, each with one quick retry.
  - If every model is still overloaded, ADK re-runs the whole agent node once (`RetryConfig`).
- **Speed (a run aims for 2–3 minutes):**
  - Agents think at `GEMINI_THINKING_LEVEL` (default `low`).
  - The critic always reviews the model. A repair or revision round rewrites the whole model, so it only runs when it should still finish inside `ARCHDRAFT_TIME_BUDGET_S` (default 150 s, estimated from how long the component designer took). A skipped round is listed in the run's review tab.
  - In side-by-side view the baseline starts after ArchDraft finishes, so the two runs don't compete for quota.
- **How agents attach:** each agent is a node in the `edges` list of `build_pipeline()`. Planned next:
  - `deployment_designer`: a C4 deployment diagram per environment.
  - `dynamic_view_designer`: C4 dynamic diagrams for the key use cases.
  - `adr_writer`: one architecture decision record per significant choice, citing its requirements.
- **Moving to Agent Engine is one configuration change:**
  - In `.env`, set `GOOGLE_GENAI_USE_ENTERPRISE=TRUE` plus `GOOGLE_CLOUD_PROJECT` and `GOOGLE_CLOUD_LOCATION`, instead of `GOOGLE_API_KEY`.
  - Then deploy with `adk deploy agent_engine --project=$PROJECT_ID --region=$LOCATION_ID --extra_packages=archdraft archdraft/agents`, run from `backend/`.
  - This has not been tried; it needs a Google Cloud project with billing.

### Debugging the agent on its own

```bash
cd backend && .venv/bin/adk web archdraft/agents
```

This opens ADK's dev UI on port 8000, so stop the API first.

---

## Project layout

```
.env.example                    copy to .env; GOOGLE_API_KEY, GEMINI_MODEL, GEMINI_FALLBACK_MODEL
samples/                        library.txt (10 FR + 4 NFR), car_sales.txt (20 FR + 13 NFR)
data/                           saved runs (gitignored)
backend/
  archdraft/
    schema.py                   the C4 model (people, systems, containers, components, interfaces,
                                relationships) and the analysis / review / judge schemas
    c4/views.py                 System Context, Container and Component views; implied relationships
    render/plantuml.py          views -> C4-PlantUML; model -> UML component diagrams
    render/svg.py               PlantUML -> SVG with the local jar, sandboxed
    agents/pipeline.py          the ADK graphs: full pipeline, single agent, baseline, judge
    agents/prompts/             one Markdown file per agent; edit these, no code change needed
    validation/rules.py         the C4 and traceability rules
    metrics.py                  coverage, model stats, C4 notation checklist, baseline parsing
    service.py, api.py, storage.py
  scripts/setup_plantuml.py     installs the pinned PlantUML jar into backend/tools/ (gitignored)
  scripts/generate.py           run any mode from the command line
  scripts/evaluate.py           baseline vs v1 vs v2, judged and averaged -> docs/evaluation.md
  tests/                        pytest; no test calls a live API (c4_fixtures.py: the C4 "Internet
                                Banking System" example as a model)
frontend/                       React + TypeScript + Vite; SVG viewer with C4 view tabs
```

### Editing the prompts

`backend/archdraft/agents/prompts/` holds one file per agent:
- `requirements_analyst.md`
- `system_decomposer.md`
- `component_designer.md`
- `component_reviser.md`
- `component_reviewer.md`
- `judge.md`
- `baseline.md`

The single-agent mode uses the container and component prompts together. The files are read on every model call, so edits take effect without a restart.

### Command line

```bash
cd backend
.venv/bin/python scripts/generate.py ../samples/car_sales.txt
.venv/bin/python scripts/generate.py ../samples/car_sales.txt --mode baseline
.venv/bin/python scripts/evaluate.py --runs 3          # many Gemini calls; see Known limits
```

### Tests and lint

```bash
cd backend && .venv/bin/pytest && .venv/bin/ruff check . && .venv/bin/ruff format --check .
```

```bash
cd frontend && npm run build
```

What the tests cover:
- Every validation rule.
- The views and implied relationships.
- The PlantUML generation, against the C4 "Internet Banking System" example.
- The full ADK graph end to end, with a stub model answering as each agent: repair and revision rounds, single-agent mode, baseline, judge, retry recovery, rendering without Java.
- Rendering with the real PlantUML jar, including that the sandbox blocks file includes. These tests are skipped when the jar isn't installed.

### API

| Method | Path | Returns |
|---|---|---|
| `POST` | `/api/generate` | body `{requirements_text, mode: "pipeline" \| "single_agent" \| "baseline"}` → `{model, views[{id, kind, title, scope_id, puml, svg, error}], validation_errors, coverage, notation, analysis, review, timings, …}` |
| `POST` | `/api/generate/stream` | same body; streams one JSON line per finished node, then the result |
| `POST` | `/api/judge` | body `{project_ids: [...]}` → independent judge grades for saved runs of the same requirements |
| `GET` | `/api/samples`, `/api/projects`, `/api/projects/{id}`, `/api/health` | samples, saved runs, one run, status |

---

## Public demo build

`.github/workflows/pages.yml` builds the frontend with `VITE_DEMO=true` and publishes it to GitHub Pages on every push to `main`.
- **No backend:** the API client reads `frontend/public/demo/runs.json` instead. These are real saved runs, with their SVGs already rendered.
- **Replay only:** **Generate** replays the saved run that matches the chosen sample.
- **Refreshing:** copy wanted files from `data/` into the list in `runs.json`.
- **After a diagram style change:** run `python scripts/redraw.py` in `backend/`. It redraws every saved run in `data/` and in `runs.json` from its stored C4 model, with no LLM calls. Locally, a saved run is also redrawn automatically when it is opened.
- **Never put an API key in the frontend:** GitHub Pages is public.

## Known limits

- **AI checking AI:**
  - The critic and the judge are LLMs grading LLM output; `evaluate.py` averages repetitions and reports the spread for that reason.
  - The mechanical C4 checklist is exact for ArchDraft's own diagrams but heuristic for free-form baseline PlantUML.
- **Free-tier quota:** the free Gemini tier allows about 20 requests per model per day, and a full run uses 4–8. A full `evaluate.py` run needs a paid tier, or several days.
- **No deployment or dynamic diagrams yet,** and no code-level (C4 level 4) diagrams. The C4 model recommends against code-level diagrams for long-lived documentation anyway.
- **Out of scope by design:** authentication, a database, Docker, CI and diagram editing.
