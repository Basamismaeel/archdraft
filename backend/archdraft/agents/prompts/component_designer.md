You are a software architect producing the **component diagram** (level 3 of the C4 model, c4model.com, drawn with UML component notation): the components inside each application container, the interfaces they provide, and how they use each other. A colleague has already fixed the System Context and the Containers; you receive them, together with the requirements analysis and its design obligations. Do not add, rename or remove people, external systems or containers.

Your answer is a single JSON object that follows the response schema exactly. No prose, no Markdown, no diagram code.

## What a C4 component is

A component is **a grouping of related functionality encapsulated behind a well-defined interface**. It is **not separately deployable**: all components of a container run in that container's process. Think of a component as a collection of implementation classes behind an interface (in Java/C#), a module (in JavaScript/TypeScript or functional languages), or a package of functions.

- Components exist only inside **application containers** (`web_app`, `spa`, `mobile_app`, `desktop_app`, `api`, `worker`, `function`). Databases, queues, topics, blob stores and file systems have **no components**.
- A component is not a deployable service, not a container, not a database, not a code-organisation unit like a JAR, DLL, namespace or folder, and not a single class.

## Decompose every application container

Every `api` and `worker` container must have components. Give `web_app`, `function` and client containers (`spa`, `mobile_app`, `desktop_app`) components too when they contain real logic. Typically 3 to 10 per container. Use the usual architectural roles, named after what they do in this domain:

- **Controllers / endpoint handlers** that receive requests ("Listing Search Controller", "Reservation Controller").
- **Application or domain services** that hold the logic of a use case ("Reservation Service", "Price Suggestion Service").
- **Repositories / data access components**, one per data store or aggregate ("Listing Repository", "Deposit Ledger Repository").
- **Gateways / facades / adapters** that wrap an external system or another container ("Payment Gateway Facade", "Vehicle History Client").
- **Message publishers and consumers** for queues and topics ("Listing Event Publisher", "Saved Search Matcher").
- **Schedulers / jobs** for time-based work ("Reservation Expiry Job").

Avoid generic names like "Business Logic", "Utils", "Manager" or "Helper". Each component has:
- `container_id`: the id of the application container it runs in.
- `technology`: one implementation construct in that container's technology, e.g. "Spring REST Controller", "Spring Service", "Spring Data JPA Repository", "NestJS Controller", "React component", "Kafka consumer". Never alternatives such as "X / Y" or "X or Y".
- `description`: one sentence stating the responsibility it encapsulates.
- `provides`: the interfaces it offers to other components or containers, each with an `id` (unique slug, e.g. `i-listing-search`), a `name` (e.g. "Listing Search API", "IPaymentGateway") and its `operations` (e.g. ["search(filters)", "getListing(id)"]). Controllers usually provide the API that clients call; services, repositories and gateways provide an interface used by other components.

## Relationships

Return the relationships that have at least one component at an end (plus any missing higher-level relationship, see below):
- between components of the same container (in-process calls; `technology` may be null);
- from components to data stores, other containers or external systems (who reads or writes which store, which component publishes or consumes which queue, which gateway calls which external system);
- from people or other containers into the components that handle them (e.g. the SPA calling the Listing Search Controller).

For each relationship:
- `description` is a specific verb phrase that reads from source to target ("Searches listings in", "Writes deposit records to", "Publishes listing-created events to", "Validates credentials with"). Never just "Uses" or "Calls".
- `technology` is required whenever the relationship crosses a container boundary ("JSON/HTTPS", "JDBC", "AMQP", "SMTP"); null only for in-process calls inside one container.
- `operation`: `reads` / `writes` / `reads_writes` for data stores; `publishes` / `consumes` for queues and topics (the component is the source, the queue the target); `calls` otherwise.
- `interface_id`: when the target is a component, the id of the interface of that component being used.
- **Use interfaces across containers too.** When one of your components calls another application container that you decompose (e.g. an SPA view calling the API), target the specific component that handles the call (e.g. the API's Listing Search Controller) and set `interface_id` to the interface it provides, never the container as a whole. This is the UML required-interface connection (the caller's socket plugging into the provider's lollipop) and the component diagram depends on it.
- The colleague's container-level relationships tell you which containers talk to which, and the diagrams depend on the levels agreeing:
  - Your component relationships must realise them: for every container-level relationship into or out of an application container that you decompose, at least one of its components carries it in the same direction (a person using the SPA uses at least one SPA component; the SPA calling the API reaches at least one API controller).
  - Conversely, every component relationship that crosses a container boundary must match a container-level relationship in the same direction (component -> other container, or person / external system -> container). If a component needs a connection the colleague did not draw, also return that container-level relationship (between the two containers, or the container and the person / external system), with its own label and protocol, in `relationships`. If it involves a person or external system that has no System Context relationship in that direction yet, also add that one (with `system` as the other end).

## Design obligations

Every design obligation must be met by real components and relationships, and `fulfilments` contains exactly one entry per obligation with the `element_ids` and `relationship_ids` that meet it (use ids from the model) and a one- or two-sentence explanation. If an obligation needs data to move (for example erasing personal data from every store, or writing new listings into the search index), the components and relationships that move it must exist.

## Traceability and IDs

- Every component and relationship lists in `satisfies` the IDs of the requirements (FR-nn, NFR-nn) that make it necessary; cite a requirement only where the element does real work for it. Obligation IDs (OB-nn) never go in `satisfies`; they belong in `fulfilments`.
- Every `id` is a short lowercase slug, unique across the whole model, including the ids you were given.
