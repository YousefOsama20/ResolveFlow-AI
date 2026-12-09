# ResolveFlow AI Phase 1 File Guide

ResolveFlow AI downloads and validates three independent datasets. It puts retail and catalog records into PostgreSQL, writes Bitext inquiries to NLP splits, and keeps benchmark tasks with the private evaluator. The FastAPI application reads and updates the operational database through the retail service and repository.

## Follow the main workflows

1. **Prepare data.** `scripts/run_pipeline.py` selects a stage. The downloader writes raw files and manifests, validation writes processed artifacts and quality reports, and the importer loads PostgreSQL.
2. **Handle a request.** `backend/app/main.py` mounts the API router. The router validates the caller's input and supplies a database connection. The service enforces retail rules, and the repository executes SQLAlchemy queries.
3. **Confirm a write.** The first request previews an action and returns its details and a signed token. The second submits the same action with explicit confirmation and an idempotency key. The write and its audit record commit together.
4. **Evaluate a scenario.** `scripts/prepare_evaluation.py` loads a task, initializes a fresh official environment, and scores a matching transcript. The evaluator keeps its own state independently of the FastAPI database.

## Typical inputs and outputs

| Entry point | Input | Output |
| --- | --- | --- |
| `python -m scripts.run_pipeline --stage validate` | Local raw files, checksum manifests, optional product limit | Processed datasets and JSON profile and quality reports |
| `python -m scripts.run_pipeline --stage import` | Verified raw files and a migrated PostgreSQL database | Imported database records and a JSON import report |
| `GET /api/v1/products?offset=0&limit=25` | Page offset and limit | A JSON array of retail product objects |
| `POST /api/v1/orders/{order_id}/actions/preview` | Customer bearer token, order ID, and action object | An object containing `details` and `confirmation_token` |
| `POST /api/v1/orders/{order_id}/actions` | Customer bearer token, order ID, exact action object, token, explicit confirmation, and idempotency key | The resulting order object |
| `score(...)` | Official task dict, transcript file, communication settings, and evaluation type | A dict with source revision, task and simulation IDs, evaluation type, and official result |

## Dataset pipeline

### `scripts/run_pipeline.py`

This is the command-line entry point. The default all stage downloads, validates, and imports in that order. Explore and validate run the same profiling and artifact generation. Import expects a migrated PostgreSQL database. [Open file](../scripts/run_pipeline.py).

- [`main()`](../scripts/run_pipeline.py#L6). Read the stage and catalog limit from command-line arguments, run the chosen stages, and return None.

### `scripts/download_datasets.py`

Maps each dataset name to files at a pinned upstream revision. Downloads use temporary files and keep a local manifest of source URLs, sizes, and digests. Existing verified files are reused. [Open file](../scripts/download_datasets.py).

- [`files(source, full=False)`](../scripts/download_datasets.py#L20). Yield (local filename, pinned URL) pairs for a source name and optional full-shard flag.
- [`digest(path)`](../scripts/download_datasets.py#L42). Read a file path and return its SHA-256 as a hexadecimal string.
- [`write_json(path, payload)`](../scripts/download_datasets.py#L48). Atomically write a JSON-serializable payload to a path and return None.
- [`manifest(source)`](../scripts/download_datasets.py#L66). Read a source name and return a filename-to-metadata dict, or an empty dict before download.
- [`verify(source)`](../scripts/download_datasets.py#L72). Check a named source against its manifest and pinned checksums. Return None or raise on a mismatch.
- [`download(source, full=False)`](../scripts/download_datasets.py#L87). Fetch files for a named source and optional full-shard flag. Save raw files and their manifest and return None.

### `scripts/dataset_checksums.json`

Stores the expected SHA-256 digest by dataset and filename. The Amazon entry includes checksums for the optional metadata shards. [Open file](../scripts/dataset_checksums.json).

### `scripts/explore_datasets.py`

A direct profiling entry point. Running it as a module invokes validate() with the default 10,000-product limit. [Open file](../scripts/explore_datasets.py).

### `scripts/validate_data.py`

Reads raw data, verifies the three sources, and generates profiles and processed artifacts. Retail checks include customer links, product variant references, payment ownership references, and differences between item totals and net payments. [Open file](../scripts/validate_data.py).

- [`unique_object(pairs)`](../scripts/validate_data.py#L12). Convert JSON key-value pairs into a dict and raise if a key occurs more than once.
- [`load_retail()`](../scripts/validate_data.py#L20). Read the local benchmark database and return its nested collections dict with Decimal prices.
- [`retail_quality(db)`](../scripts/validate_data.py#L26). Check a retail database dict and return record counts, column names, statuses and relationship issue counts.
- [`validate(amazon_limit=10000)`](../scripts/validate_data.py#L75). Verify the three sources and process the requested catalog limit. Write artifacts and return quality stats keyed by source.

### `scripts/preprocess_bitext.py`

Reads customer inquiries and labels from the Bitext CSV. It groups normalized matches and inquiries within two edits, then assigns whole groups to deterministic intent-balanced splits. Output records retain the inquiry, labels, response, metadata, and source provenance. [Open file](../scripts/preprocess_bitext.py).

- [`normalize(text)`](../scripts/preprocess_bitext.py#L9). Normalize an inquiry string for duplicate matching and return its case-folded word text.
- [`prepare()`](../scripts/preprocess_bitext.py#L14). Read the pinned Bitext CSV, write grouped NLP splits, and return counts and label distributions as a dict.
- [`root(index)`](../scripts/preprocess_bitext.py#L40). Find an inquiry index's cluster representative and return its integer index after path compression.
- [`cost(name)`](../scripts/preprocess_bitext.py#L85). Return the numeric stratification penalty for adding the current group to the named split.

### `scripts/import_products.py`

Streams Electronics Parquet batches and tracks unique parent ASINs with a temporary SQLite database. Output rows hold normalized fields alongside the upstream payload. The upstream string None is treated as a missing price. [Open file](../scripts/import_products.py).

- [`catalog_rows(limit=10000, quality=None)`](../scripts/import_products.py#L11). Read Parquet up to the unique-product limit, or all shards for zero. Yield catalog row dicts and fill optional quality stats.

### `scripts/import_policies.py`

Reads retail policy Markdown and uses its headings as chunk boundaries. The full document and the chunk records carry checksums. Joining the chunks in position order reconstructs the original source text. [Open file](../scripts/import_policies.py).

- [`policy_records()`](../scripts/import_policies.py#L7). Read the pinned Markdown and return (document dict, list of chunk dicts) with hierarchy and checksums.

### `scripts/import_retail.py`

Turns nested retail fixtures into table rows, then imports retail data, policy records, and the separate catalog in a transaction. Inserts skip existing primary keys. The final report records table counts and relationship checks, or the reason a transaction rolled back. [Open file](../scripts/import_retail.py).

- [`retail_rows(db)`](../scripts/import_retail.py#L14). Convert the nested retail database dict into a mapping of SQLAlchemy tables to lists of row dicts.
- [`load_table(connection, table, rows)`](../scripts/import_retail.py#L59). Insert an iterable of row dicts into a table on the given connection. Return the count processed, including conflicts.
- [`run_import(limit=10000)`](../scripts/import_retail.py#L69). Import retail, policy and catalog rows with the given product limit. Write a JSON result report and return None.

## Backend and data access

### `backend/app/main.py`

Creates the FastAPI application, attaches the v1 router, and manages the database engine for the app lifetime. Error handlers standardize the JSON response envelope. [Open file](../backend/app/main.py).

- [`lifespan(app)`](../backend/app/main.py#L14). Attach a database engine to the FastAPI app. Yield None during startup and dispose of the engine at shutdown.
- [`http_error(request: Request, error: HTTPException)`](../backend/app/main.py#L28). Take a request and HTTP exception. Return a JSON error response with the exception's status and headers.
- [`validation_error(request: Request, error: RequestValidationError)`](../backend/app/main.py#L34). Take a request and validation exception. Return a 422 JSON response containing error locations and messages.
- [`database_error(request: Request, error: SQLAlchemyError)`](../backend/app/main.py#L41). Take a request and database exception. Return a 503 JSON response with a generic error message.
- [`unexpected_error(request: Request, error: Exception)`](../backend/app/main.py#L46). Take a request and unexpected exception. Return a 500 JSON response with a generic error message.

### `backend/app/api/v1/endpoints/retail.py`

Receives typed HTTP requests. Dependencies supply a transaction and, for customer operations, the verified customer identity. Read endpoints expose profiles, orders, order items, retail products, catalog products, policies, and payment references. Write endpoints pass preview and confirmation requests to the service. [Open file](../backend/app/api/v1/endpoints/retail.py).

- [`connection(request: Request)`](../backend/app/api/v1/endpoints/retail.py#L15). Open a transaction using the request's application engine and yield its SQLAlchemy Connection.
- [`customer(authorization: Annotated[str &#124; None, Header()]=None)`](../backend/app/api/v1/endpoints/retail.py#L21). Read the Authorization header and return the customer ID string from a valid bearer token.
- [`health(db: DB)`](../backend/app/api/v1/endpoints/retail.py#L36). Probe the supplied database connection and return a JSON object with status set to ok.
- [`customer_details(customer_id: str, db: DB, actor: Actor)`](../backend/app/api/v1/endpoints/retail.py#L43). Read a customer ID with an authenticated actor and database connection. Return one customer profile object.
- [`customer_orders(customer_id: str, db: DB, actor: Actor, offset: Offset=0, limit: Limit=25)`](../backend/app/api/v1/endpoints/retail.py#L49). Read a customer ID, authenticated actor and pagination parameters. Return a page of that customer's order objects.
- [`get_order(order_id: str, db: DB, actor: Actor)`](../backend/app/api/v1/endpoints/retail.py#L56). Read an order ID and authenticated actor from a database connection. Return the owned order object.
- [`order_items(order_id: str, db: DB, actor: Actor, offset: Offset=0, limit: Limit=25)`](../backend/app/api/v1/endpoints/retail.py#L62). Read an order ID, authenticated actor and pagination parameters. Return a page of the owned order's item objects.
- [`products(db: DB, offset: Offset=0, limit: Limit=25)`](../backend/app/api/v1/endpoints/retail.py#L69). Read the database connection and pagination parameters, and return a list of retail product objects.
- [`product(product_id: str, db: DB, offset: Offset=0, limit: Limit=25)`](../backend/app/api/v1/endpoints/retail.py#L75). Read a retail product ID and pagination parameters. Return a product object with a page of its variants.
- [`catalog(db: DB, offset: Offset=0, limit: Limit=25)`](../backend/app/api/v1/endpoints/retail.py#L83). Read the database connection and pagination parameters, and return a list of external catalog product objects.
- [`catalog_product(product_id: str, db: DB)`](../backend/app/api/v1/endpoints/retail.py#L89). Look up an external product by its parent ASIN and return one catalog product object.
- [`policies(db: DB, offset: Offset=0, limit: Limit=25)`](../backend/app/api/v1/endpoints/retail.py#L97). Read the database connection and pagination parameters, and return a list of policy document objects.
- [`preview_order(order_id: str, payload: schema.OrderAction, db: DB, actor: Actor)`](../backend/app/api/v1/endpoints/retail.py#L103). Take an order ID, typed action payload and authenticated actor. Return action details and a confirmation token.
- [`update_order(order_id: str, payload: schema.Confirmation, db: DB, actor: Actor, key: Key)`](../backend/app/api/v1/endpoints/retail.py#L109). Take an order ID, confirmed action, authenticated actor and idempotency key. Return the resulting order object.
- [`preview_address(customer_id: str, payload: schema.Address, db: DB, actor: Actor)`](../backend/app/api/v1/endpoints/retail.py#L115). Take a customer ID, address payload and authenticated actor. Return address change details and a confirmation token.
- [`update_address(customer_id: str, payload: schema.AddressConfirmation, db: DB, actor: Actor, key: Key)`](../backend/app/api/v1/endpoints/retail.py#L121). Take a customer ID, confirmed address, authenticated actor and idempotency key. Return the updated customer object.
- [`payment_methods(customer_id: str, db: DB, actor: Actor, offset: Offset=0, limit: Limit=25)`](../backend/app/api/v1/endpoints/retail.py#L126). Read a customer ID, authenticated actor and pagination parameters. Return a list of method IDs and kinds.
- [`payment_history(order_id: str, db: DB, actor: Actor, offset: Offset=0, limit: Limit=25)`](../backend/app/api/v1/endpoints/retail.py#L133). Read an order ID, authenticated actor and pagination parameters. Return a list of simulated transaction objects.

### `backend/app/schemas/retail.py`

Defines Pydantic request and response shapes. OrderAction selects the request model using the action field. Confirmation and AddressConfirmation carry the original values, an explicit yes, and the signed confirmation token. Customer, Order, Item, ProductDetail, CatalogProduct, Policy, Preview, and the payment models define the returned JSON fields. [Open file](../backend/app/schemas/retail.py).

### `backend/app/services/retail.py`

Enforces customer ownership, order status, valid payment methods, and replacement rules. The preview describes the proposed action and binds a signed token to the actor, target, payload, and resource state. The confirmed path locks the customer, verifies the request, applies changes, and saves an audit result in the same transaction. An idempotency key lets a retry return the saved result. [Open file](../backend/app/services/retail.py).

- [`require(condition, message='Operation is ineligible', status=409)`](../backend/app/services/retail.py#L11). Take a condition, error message and HTTP status. Return None if the condition holds or raise an HTTPException.
- [`owned_customer(db, actor, target, lock=False)`](../backend/app/services/retail.py#L17). Check the actor and target customer IDs on the given connection. Return the customer row mapping, optionally locked.
- [`owned_order(db, actor, target, lock=False)`](../backend/app/services/retail.py#L25). Look up an order by ID and customer owner on the given connection. Return the order row mapping, optionally locked.
- [`preview(actor, target, payload, state, **summary)`](../backend/app/services/retail.py#L32). Build a dict containing action details and a signed confirmation token from the actor, target, payload and current state.
- [`authorize_write(db, actor, target, payload, token, key, state)`](../backend/app/services/retail.py#L38). Check the actor, target, payload, token, key and current state. Return a saved result dict for a replay or None for a new write.
- [`record(db, actor, target, payload, key, result)`](../backend/app/services/retail.py#L52). Save an audit row for the actor, target, payload and key, then return the supplied result dict.
- [`address_action(db, actor, target, address, token=None, key=None)`](../backend/app/services/retail.py#L61). Preview or apply an address dict for the owning customer. Return a preview dict or the updated customer dict.
- [`gift_delta(db, method, delta, apply)`](../backend/app/services/retail.py#L76). Check a simulated gift-card balance against a Decimal change. Apply the change when requested and return None.
- [`order_action(db, actor, target, payload, token=None, key=None)`](../backend/app/services/retail.py#L89). Evaluate an order action dict for the owning customer. Return preview details and a token, or the order dict after confirmation.
- [`method(key)`](../backend/app/services/retail.py#L113). Look up a payment method ID for the current customer and return its row mapping or None.
- [`transaction(kind, amount, method_id)`](../backend/app/services/retail.py#L117). Take a transaction kind, Decimal amount and method ID. Append a simulated payment row during execution and return None.

### `backend/app/services/security.py`

Signs and validates scoped, expiring tokens with the environment's signing key. Payload digests allow confirmation and idempotency checks to compare the action submitted by the caller with the previously recorded action. [Open file](../backend/app/services/security.py).

- [`secret()`](../backend/app/services/security.py#L11). Read AUTH_SECRET and return the signing key as bytes, or raise if it is unavailable.
- [`sign(scope, payload, ttl)`](../backend/app/services/security.py#L19). Sign a JSON-compatible payload for the given scope and lifetime in seconds. Return an encoded token string.
- [`verify(scope, token)`](../backend/app/services/security.py#L25). Validate a signed token string against its scope and expiry, then return the decoded JSON payload.
- [`digest(payload)`](../backend/app/services/security.py#L39). Serialize a JSON-compatible payload with stable key order and return its hexadecimal SHA-256 digest.

### `backend/app/repositories/retail.py`

Contains the SQLAlchemy queries and updates used by the API and service. Read helpers return row mappings. Write helpers operate on the connection supplied by the caller, which controls the transaction. [Open file](../backend/app/repositories/retail.py).

- [`one(db, table, lock=False, **where)`](../backend/app/repositories/retail.py#L6). Query a table on the given connection by equality filters, optionally locking the match. Return one row mapping or None.
- [`many(db, table, offset=0, limit=None, **where)`](../backend/app/repositories/retail.py#L12). Query a table by equality filters with an offset and limit. Return a list of row mappings in primary-key order.
- [`change(db, table, where, **values)`](../backend/app/repositories/retail.py#L18). Update rows in a table matching the supplied filter dict with the given column values. Return None.
- [`append_transaction(db, order_id, history, kind, amount, method_id)`](../backend/app/repositories/retail.py#L23). Insert a simulated payment row from the order ID, kind, amount and method ID, append it to history, and return None.

### `backend/app/models/tables.py`

Defines the SQLAlchemy table metadata, keys, relationships, indexes, and value constraints. Retail orders refer to retail products through variants. The external catalog has its own table. The business action table stores audit and idempotency records. [Open file](../backend/app/models/tables.py).

- [`table(name, *columns)`](../backend/app/models/tables.py#L12). Register a table name and column definitions in the shared metadata and return a SQLAlchemy Table.
- [`text(name, **options)`](../backend/app/models/tables.py#L17). Create a named non-null string column with the supplied SQLAlchemy options and return the Column.
- [`json_column(name)`](../backend/app/models/tables.py#L22). Create and return a non-null PostgreSQL JSONB Column with the given name.
- [`index_position()`](../backend/app/models/tables.py#L27). Return the integer position Column used as part of an ordered child row's primary key.
- [`money(name)`](../backend/app/models/tables.py#L32). Return a non-null Numeric Column for the named monetary field.
- [`order_fk()`](../backend/app/models/tables.py#L37). Return an order_id Column that is both a primary-key component and an order foreign key.

### `backend/app/db/session.py`

Loads local environment configuration and constructs the PostgreSQL engine used by the HTTP API, ETL, and migrations. [Open file](../backend/app/db/session.py).

- [`database_url()`](../backend/app/db/session.py#L9). Read DATABASE_URL from the environment and return it as a string, or raise if it is absent.
- [`connect()`](../backend/app/db/session.py#L17). Use the configured database URL to return a SQLAlchemy Engine with connection checks and hidden parameters.

## Evaluation and tests

### `scripts/prepare_evaluation.py`

Loads the official benchmark split and validates task IDs. Baseline snapshots reset independently of the operational database. The scoring adapter prepares the upstream data directory and passes the selected task and matching transcript to the official evaluator. [Open file](../scripts/prepare_evaluation.py).

- [`load_tasks(split)`](../scripts/prepare_evaluation.py#L13). Validate the private benchmark files and return a list of original task dicts for the named official split.
- [`__init__(self)`](../scripts/prepare_evaluation.py#L33). Read the verified retail database into an immutable bytes snapshot and return None.
- [`reset(self)`](../scripts/prepare_evaluation.py#L38). Parse the stored snapshot and return a fresh nested retail database dict.
- [`prepare()`](../scripts/prepare_evaluation.py#L43). Validate the official splits and write the private evaluation manifest. Return None.
- [`configure_upstream()`](../scripts/prepare_evaluation.py#L52). Prepare the pinned retail files at the upstream runtime's expected data path and return None.
- [`initialize_scenario(task_row)`](../scripts/prepare_evaluation.py#L71). Apply the initial state from a task dict to a fresh official retail Environment and return it.
- [`score(task_row, simulation_path, communication_config, evaluation_type='all')`](../scripts/prepare_evaluation.py#L91). Score a task dict and simulation file using the supplied scoring config and mode. Return a dict with IDs and the official result.

### `backend/tests/evaluation_smoke.py`

Runs a private offline check comparing a no-op transcript with a transcript that reaches the expected database state. Its JSON result maps the two replay names to their scores. [Open file](../backend/tests/evaluation_smoke.py).

- [`verify_outcomes(workspace)`](../backend/tests/evaluation_smoke.py#L8). Take a private output directory, run two official offline replays, and write their scores to JSON. Return None.

### `backend/tests/test_phase1.py`

Exercises downloads, data transforms, migrations, repeat imports, source separation, API policy decisions, idempotency, audit behavior, and rollback. Database tests use a disposable PostgreSQL schema. The official evaluator test uses TAU2_TEST_PYTHON when configured. [Open file](../backend/tests/test_phase1.py).

- [`postgres(tmp_path_factory)`](../backend/tests/test_phase1.py#L24). Take Pytest's temporary-path factory, create an isolated schema, and yield (engine, Alembic config).
- [`seeded(postgres)`](../backend/tests/test_phase1.py#L52). Take the isolated database fixture, apply migrations and seed twice, then return the populated SQLAlchemy Engine.
- [`auth(actor)`](../backend/tests/test_phase1.py#L62). Take a benchmark customer ID and return a dict containing a signed Authorization header.
- [`count(db, table)`](../backend/tests/test_phase1.py#L67). Take a database connection and table, and return the integer row count.
- [`test_pinned_downloads_idempotent()`](../backend/tests/test_phase1.py#L72). Recheck all local source manifests across repeated downloads. Return None after the assertions.
- [`test_retail_transformation_and_baseline()`](../backend/tests/test_phase1.py#L82). Check the local retail fixture counts, relationships and exact policy reconstruction. Return None after the assertions.
- [`test_evaluation_splits_and_reset()`](../backend/tests/test_phase1.py#L93). Check that official split IDs are disjoint and a mutated baseline can be reset. Return None after the assertions.
- [`test_constraints_idempotent_seed_and_source_separation(seeded)`](../backend/tests/test_phase1.py#L104). Use the seeded engine to check table counts, pgvector and rejected key violations. Return None after the assertions.
- [`test_api_reads_and_cancel_idempotency(seeded)`](../backend/tests/test_phase1.py#L118). Use seeded retail data to check reads, authorization, cancellation replay and audit count. Return None after the assertions.
- [`test_write_rolls_back_when_audit_fails(seeded, monkeypatch)`](../backend/tests/test_phase1.py#L150). Use the seeded engine and monkeypatch fixture to simulate audit failure and verify rollback. Return None after the assertions.
- [`fail(*args)`](../backend/tests/test_phase1.py#L161). Accept any positional arguments and raise a RuntimeError to simulate a failed audit write.
- [`test_order_policy_operations(seeded, action)`](../backend/tests/test_phase1.py#L174). Take the seeded engine and an action name, exercise eligible and rejected requests, and return None after the assertions.
- [`test_customer_default_address(seeded)`](../backend/tests/test_phase1.py#L226). Use a seeded customer to preview and apply an address update. Return None after the assertions.
- [`test_bitext_output_provenance_and_split_disjointness()`](../backend/tests/test_phase1.py#L243). Read the processed Bitext splits and check provenance, intent coverage and inquiry separation. Return None after the assertions.
- [`test_official_evaluator_when_configured(tmp_path)`](../backend/tests/test_phase1.py#L265). Take a temporary directory and run the configured benchmark subprocess. Return None on success or skip if the runtime is absent.

## Setup and configuration

### `alembic.ini`

Points Alembic to backend/alembic and adds the project directory to the migration import path. [Open file](../alembic.ini).

### `backend/alembic/env.py`

Connects Alembic to the application's database settings and table metadata. It supports applying migrations online and rendering SQL offline. [Open file](../backend/alembic/env.py).

### `backend/alembic/script.py.mako`

Templates the revision metadata and upgrade and downgrade functions when Alembic generates a migration. [Open file](../backend/alembic/script.py.mako).

### `backend/alembic/versions/56bc2f705ea2_phase_1_schema.py`

Installs pgvector and creates the Phase 1 tables, indexes, constraints, and foreign keys. Downgrade drops the application tables in dependency order. [Open file](../backend/alembic/versions/56bc2f705ea2_phase_1_schema.py).

- [`upgrade()`](../backend/alembic/versions/56bc2f705ea2_phase_1_schema.py#L12). Use Alembic's active connection to install pgvector and create the Phase 1 tables. Return None.
- [`downgrade()`](../backend/alembic/versions/56bc2f705ea2_phase_1_schema.py#L140). Use Alembic's active connection to drop the Phase 1 tables in dependency order and return None.

### `backend/requirements.txt`

Pins the top-level Python packages for FastAPI, PostgreSQL, migrations, the data pipeline, and tests. [Open file](../backend/requirements.txt).

### `backend/Dockerfile`

Builds the FastAPI runtime image, copies the application code, and starts Uvicorn as an unprivileged user. [Open file](../backend/Dockerfile).

### `docker-compose.yml`

Runs PostgreSQL with pgvector, persistent storage, a health check, and a loopback port for development. [Open file](../docker-compose.yml).

### `compose.api.yml`

Adds the optional API container and starts it after the database is healthy. It uses the container network database URL. [Open file](../compose.api.yml).

### `.env.example`

Lists configuration variables for PostgreSQL, the host and container database URLs, and the signing secret. The local .env supplies their values. [Open file](../.env.example).

### `.gitignore`

Keeps local credentials, the virtual environment, caches, acquired datasets, processed datasets, and evaluation files out of Git. [Open file](../.gitignore).

### `.dockerignore`

Excludes local credentials, datasets, tests, and other development files from the Docker build context. [Open file](../.dockerignore).

### `.vscode/settings.json`

Enables the Python extension's environment file in VS Code terminals. [Open file](../.vscode/settings.json).

### `pytest.ini`

Limits Pytest discovery to backend/tests. [Open file](../pytest.ini).

## Project documentation

### `README.md`

Explains Windows setup, Docker startup, pipeline commands, the business API, and the evaluator. [Open file](../README.md).

### `ResolveFlow_AI_Project_Context.md`

Captures the original project objectives, intended directory structure, and Phase 1 checklist. [Open file](../ResolveFlow_AI_Project_Context.md).

### `docs/architecture.md`

Shows the flow from raw datasets to PostgreSQL, NLP splits, the private evaluator, and the layered API. [Open file](architecture.md).

### `docs/database_schema.md`

Shows the database entities and constraints in an ER diagram. [Open file](database_schema.md).

### `docs/data_dictionary.md`

Explains source fields and how each dataset represents them. [Open file](data_dictionary.md).

### `docs/dataset_registry.md`

Records upstream sources, pinned versions, acquired files, checksums, and licensing findings. [Open file](dataset_registry.md).

### `docs/phase_1_report.md`

Records the verified Phase 1 results, execution checks, remaining unverified paths, and follow-up considerations. [Open file](phase_1_report.md).

## Generated data and reports

| File or directory | Role and shape |
| --- | --- |
| `data/raw/tau2_retail/db.json` | Original JSON object containing users, orders, and products keyed by ID |
| `data/raw/tau2_retail/policy.md` | Original benchmark policy in Markdown |
| `data/raw/tau2_retail/tasks.json` and `split_tasks.json` | Private task objects and the official mapping from split name to task IDs |
| `data/raw/tau2_retail/reference/` | Pinned upstream domain model, tools, environment, utilities, and evaluator source references |
| `data/raw/bitext/bitext-retail-ecommerce-llm-chatbot-training-dataset.csv` | Original tabular inquiries with instruction, intent, category, tags, and response |
| `data/raw/amazon_electronics/*.parquet` | Original columnar metadata shards with parent ASINs and nested product attributes |
| `data/raw/*/manifest.json` | Map from acquired filename to URL, size, SHA-256, and download date |
| `data/raw/tau2_retail/LICENSE`, `data/raw/bitext/README.md`, and `data/raw/amazon_electronics/README.md` | Upstream license text or dataset cards acquired with the source files |
| `data/processed/retail/baseline.json` | Normalized baseline mapping from table name to row objects |
| `data/processed/nlp/{train,validation,test}.json` | JSON arrays of Bitext inquiry records with labels, original response, metadata, and provenance |
| `data/processed/products/electronics.jsonl` | One normalized external catalog product object per line |
| `data/reports/dataset_profile.json` | Per-source file manifests and profiles |
| `data/reports/data_quality_report.json` | Per-source validation results with counts, missing values, and relationship or labeling checks |
| `data/reports/import_results.json` | Import status plus source and database counts, or failure information |
| `data/evaluation/manifest.json` | Private map of the pinned revision, split counts, and baseline path |
| `data/evaluation/upstream_data/` | Private retail assets prepared for the official evaluator's expected directory layout |
| `data/evaluation/offline-smoke/offline-results.json` | Offline replay scores keyed by scenario |
| `data/evaluation/result.json` | Written when the evaluator CLI scores a submitted transcript |
| `data/evaluation/upstream_source/` and `data/evaluation/venv/` | Pinned official checkout and separate Python runtime used for scoring |
