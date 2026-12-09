# ResolveFlow AI

ResolveFlow AI is a customer operations backend with a published-data retail sandbox, tenant accounts, conversations, and support tickets. See the [completion report](docs/phase_1_report.md) and [dataset registry](docs/dataset_registry.md).

## Windows setup

Run from the project directory with Python 3.11, Docker Desktop in Linux container mode and PowerShell. The official evaluator uses a separate Python 3.13 environment.

```powershell
py -3.11 -m venv .venv
.venv/Scripts/python -m pip install -r backend/requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Set a unique local PostgreSQL password and independent signing secrets of at least 32 bytes for `AUTH_SECRET` and `JWT_SECRET` in `.env`. Run `python -c "import secrets; print(secrets.token_hex(32))"` to generate each value. Set `DATABASE_URL` to `postgresql+psycopg://resolveflow:<password>@127.0.0.1:55432/resolveflow`. URL-encode passwords if you use characters reserved in URLs.

```powershell
docker compose up -d --wait
.venv/Scripts/python -m alembic upgrade head
.venv/Scripts/python -m scripts.run_pipeline --stage all
.venv/Scripts/python -m pytest -q
.venv/Scripts/python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

The API reference is at `http://127.0.0.1:8000/docs`. From another terminal, check `Invoke-RestMethod http://127.0.0.1:8000/api/v1/health`.

To run the API in Docker after host-side migration and ETL, add `CONTAINER_DATABASE_URL=postgresql+psycopg://resolveflow:<password>@db:5432/resolveflow` to `.env` and use this command instead of starting Uvicorn on the host.

```powershell
docker compose -f docker-compose.yml -f compose.api.yml --profile api up -d --build --wait
```

## Data pipeline

The `download`, `explore`, `validate`, `import` and `all` stages can be invoked separately. `explore` and `validate` both build the same profiles and processed artifacts. Imports preserve existing rows, including operational changes. To work from a clean baseline use a fresh database. Raw files and generated datasets are excluded from Git.

The default Amazon import reads 10,000 distinct ASINs from the first metadata shard in upstream order. Use `--amazon-limit 0` on the `all` stage to acquire and process all ten shards. For a custom limit beyond the first shard, run `python -m scripts.download_datasets --source amazon_electronics --amazon-full` first, then pass the desired limit to `validate` and `import`. Full processing uses batched Parquet reads and a disk-backed ID index. It requires disk space for the shards, normalized output and PostgreSQL.

## Platform accounts and organizations

Register with `POST /api/v1/auth/register` and an email and password of at least 12 characters. Log in with `POST /api/v1/auth/login` to receive an access JWT and a refresh JWT. Use the access token in the Authorization header. `POST /api/v1/auth/refresh` accepts `{"refresh_token": "..."}` and replaces that token. `POST /api/v1/auth/logout` revokes the session.

Create an organization with `POST /api/v1/organizations` and `{"name": "Example Support"}`. Send its ID in `X-Organization-ID` for tenant routes. Owners and administrators add registered users by account ID with `POST /api/v1/organization/members`. Only owners assign the admin role. Agents can create conversations, messages, tickets and customer records. Viewers can read tenant resources. Tenant membership and role are checked against PostgreSQL for each request.

Use `POST /api/v1/customers` to create an organization customer. After verifying the customer and account through a trusted process, an organization administrator records the verification with `POST /api/v1/customers/{customer_id}/identity`, passing the registered `user_id` and `"identity_verified": true`. The customer then uses their own access JWT and the same organization header to call `GET /api/v1/customers/me` and access their own retail records. The verification route records the administrator's attestation. The project has no external identity-verification provider.

Create or list conversations at `/api/v1/conversations`. Read a conversation at `/api/v1/conversations/{id}` and list or append messages at `/api/v1/conversations/{id}/messages`. List or create tickets at `/api/v1/tickets`, and change a ticket's status with `PATCH /api/v1/tickets/{id}`.

## Retail and catalog

Operations in the benchmark sandbox can use a locally issued benchmark bearer token when `ENABLE_BENCHMARK_AUTH=true`. This setting is for development. Keep the benchmark signer out of customer and agent environments. The local signing command takes a verified benchmark customer ID.

```powershell
.venv/Scripts/python -c "import sys; import backend.app.db.session; from backend.app.services.security import sign; print(sign('customer', sys.argv[1], 900))" VERIFIED_CUSTOMER_ID
```

Start a write with `POST /api/v1/orders/{order_id}/actions/preview`. Present the returned details for customer approval. Send the same action and returned `confirmation_token`, with `"confirmed": "yes"` and an `Idempotency-Key` header, to the corresponding `/cancel`, `/address` (PATCH), `/returns`, or `/exchanges` route. The shared `/actions` route also accepts confirmed writes. Encode the leading hash in order IDs as `%23`.

`GET /api/v1/catalog/search?q=cable` searches the independent Electronics catalog using PostgreSQL full-text search. Redis holds public search pages for 60 seconds and the API queries PostgreSQL directly when the cache is unavailable. Financial changes are local simulations. Returns and exchanges record the request without sending email.

## Evaluation

Run `python -m scripts.prepare_evaluation` to validate splits and prepare the evaluator manifest. Keep `data/raw/tau2_retail` and `data/evaluation` private to the evaluator. The API image does not include these paths. Use a separate account or container for any future agent or training process.

Install the official pinned source into a separate evaluator environment. Install uv with `.venv/Scripts/python -m pip install uv` if needed, then use `.venv/Scripts/uv` in place of `uv` below. This sparse checkout needs the code and root package files only.

```powershell
$revision = '65e418bb7cea9cbf546811ac9ec96e7f4468e6c4'
$source = 'data/evaluation/upstream_source'
git init $source
git -C $source remote add origin https://github.com/sierra-research/tau2-bench.git
git -C $source sparse-checkout set src/tau2
git -C $source fetch --depth=1 --filter=blob:none origin $revision
git -C $source checkout --detach FETCH_HEAD
$env:UV_PROJECT_ENVIRONMENT = Join-Path (Get-Location) 'data/evaluation/venv'
uv sync --project $source --python 3.13 --locked --no-dev
uv pip install --python data/evaluation/venv/Scripts/python.exe audioop-lts==0.2.2
data/evaluation/venv/Scripts/python -m scripts.prepare_evaluation --split test --task-id 5
```

The Python 3.13 compatibility package supplies the audioop import reached by the upstream package startup. [audioop-lts](https://pypi.org/project/audioop-lts/0.2.2/).

Add `--simulation PATH --evaluation-type env` for an offline native end-state score. For the official full score, pass `--simulation PATH --communication-config PATH` with upstream communication settings. Full scoring can run the upstream LLM judges where a task calls for them. Results stay in `data/evaluation/result.json`.

Set `$env:TAU2_TEST_PYTHON = (Resolve-Path data/evaluation/venv/Scripts/python.exe).Path` before running Pytest to exercise the official offline evaluator. The smoke test verifies that replay can match the expected database state without reproducing the reference read calls.

See [architecture](docs/architecture.md), [database schema and ER diagram](docs/database_schema.md), and [data dictionary](docs/data_dictionary.md).
"# ResolveFlow-AI" 

## Phase 1 and 2 verification

The combined suite passed 18 tests on Python 3.11.18 with the separate official evaluator enabled. The suite covers PostgreSQL migrations and repeat imports, retail approvals and ownership, account login and refresh rotation, customer identity links, and conversation and ticket isolation. Docker reported the API, PostgreSQL, and Redis healthy. A live catalog query returned three products and populated the Redis cache.

The verified Amazon import contains the default 10,000 unique products. Full Electronics ingestion and LLM-assisted benchmark scoring remain optional unverified paths. Amazon commercial-use and redistribution rights remain unverified.

## Phase 3 multilingual NLP

The orchestrator entry point is `analyze_message(text, provider) -> NlpResult` in `backend/app/services/nlp.py`. It normalizes Unicode and whitespace, validates the model prediction, and computes clarification fields in Python. The result contains language, dialect, one of 18 intents, sentiment, urgency, and nullable entities. Order tracking and delivery complaints accept an order ID or tracking ID. Cancellation requires an order ID and reason. The service returns analysis for the caller to use in a later workflow.

`backend/app/services/intent_mapping.py` maps all 46 original Bitext labels. Ambiguous or unsupported dataset labels map to `UNKNOWN`. The original labels remain available in the processed datasets. This mapping is for dataset labels, while live messages go through the NLP provider.

For a live run, set `OPENROUTER_API_KEY` in the local `.env`. `NLP_OPENROUTER_MODEL` defaults to `meta/muse-ember-1.1:free` through OpenRouter. The classifier sends the customer message to OpenRouter, requires a strict output schema, and excludes upstream routes that collect data. [OpenRouter structured outputs](https://openrouter.ai/docs/guides/features/structured-outputs) · [Provider routing](https://openrouter.ai/docs/guides/routing/provider-selection).

```powershell
'My order is late. When will it arrive?' | .venv/Scripts/python -m scripts.analyze_message
.venv/Scripts/python -m pytest -q backend/tests/test_nlp.py
```

The focused tests use a fake provider and mocked HTTP responses, including refusal, incomplete output, and invalid payloads. They run without provider credentials.


## Phase 4 knowledge ingestion and keyword retrieval

The first Phase 4 milestone builds a PostgreSQL evidence index from the imported retail policy and Electronics catalog. Run the migration and refresh the evidence after the Phase 1 import.

```powershell
.venv/Scripts/python -m alembic upgrade head
.venv/Scripts/python -m scripts.ingest_knowledge
```

Use `--source policy --organization-id <id>` to refresh a single tenant policy or `--source catalog` to refresh the shared catalog. A refresh retains previous revisions and marks the latest evidence as active. Policy sections retain their original text and heading paths. Catalog chunks contain descriptions, features, and selected specifications. Citations carry the pinned source URL, revision, and the source chunk ID or parent ASIN.

`search_evidence(db, query, kind, ...)` returns ranked evidence and citation metadata. Policy callers provide an organization ID from trusted authentication context. The shared catalog supports exact category filtering. Empty results indicate that the keyword index found no evidence. The imported Electronics evidence describes a historical snapshot. Live price, stock, order, and payment questions belong to the business APIs.

### Embeddings and hybrid retrieval

Phase 4 uses a pinned, quantized multilingual E5-small ONNX model. The model runs on CPU, encodes queries and passages with their respective prefixes, and stores a normalized 384-dimensional vector per evidence revision and model. This implementation truncates at 256 input tokens. [Model documentation](https://huggingface.co/intfloat/multilingual-e5-small).

```powershell
.venv/Scripts/python -m pip install -r backend/requirements.txt
.venv/Scripts/python -m scripts.download_embedding_model
.venv/Scripts/python -m alembic upgrade head
.venv/Scripts/python -m scripts.embed_knowledge --source policy
.venv/Scripts/python -m scripts.embed_knowledge --source catalog
.venv/Scripts/python -m scripts.evaluate_knowledge --require-complete --output data/reports/knowledge_retrieval_evaluation.json
```

Embedding backfill commits each batch and skips existing vectors for the pinned model. Rerun it after refreshing evidence. The default model folder is gitignored and mounted read-only by the API container. Use `KNOWLEDGE_MODEL_DIR` to change the native host path or `KNOWLEDGE_MODEL_HOST_DIR` to change the Compose mount source. The report records embedding coverage, hit rate and reciprocal rank at five, and median search latency. It uses a small, hand-labeled English and Arabic smoke set.

| HTTP endpoint | Scope |
| --- | --- |
| `POST /api/v1/knowledge/policies/search` | Requires an access JWT and `X-Organization-ID`. Membership controls the policy scope. |
| `POST /api/v1/knowledge/catalog/search` | Searches the shared historical Electronics catalog. |

Both accept `query`, `mode` (`keyword`, `semantic`, or `hybrid`), `limit`, and optional exact `source_id` and `revision` filters. Catalog also accepts `category`. Active evidence is filtered before exact cosine ranking. Hybrid retrieval reranks the independent lexical and vector lists using reciprocal rank fusion and returns citations with each hit. An empty hit list sets `insufficient_evidence`.

`knowledge_tools(engine, provider, organization_id)` supplies two LangGraph-compatible structured tools. Bind the verified tenant before constructing the tools. The tool arguments expose search text and optional catalog category. Grounded answer generation belongs to Phase 5.


## Phase 5 read-only agent milestone

`POST /api/v1/agents/execute` runs one LangGraph turn. Send an access JWT and `X-Organization-ID` for an owner, admin, or agent. The JSON body accepts a conversation ID and a message.

```json
{
  "conversation_id": "<conversation-id>",
  "message": "Where is order #W1234567?"
}
```

The graph classifies the message and routes it to tracking, policy retrieval, or an unsupported-workflow response. For tracking, the authenticated account needs a verified customer identity in the selected organization, and the conversation must belong to that same customer. The graph checks the extracted reference against the message and returns the order status and tracking references only after an ownership-scoped lookup. For policy questions, it returns a source-linked excerpt from tenant-scoped hybrid retrieval.

The endpoint writes an execution record, a compact audit event, and sanitized metadata for completed lookups. Its initial workflows are read-only and its response templates use English. Use the Phase 3 OpenRouter configuration for live classification and the Phase 4 local model for hybrid policy retrieval. The isolated test suite supplies fixture providers.

Durable graph checkpointing, approval interrupts, business mutations, additional specialist workflows, and execution-history endpoints remain Phase 5 milestones.
