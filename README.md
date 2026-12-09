# ResolveFlow AI

Phase 1 is a local customer operations backend populated from published retail, NLP and product metadata. See the [completion report](docs/phase_1_report.md) and [dataset registry](docs/dataset_registry.md).

## Windows setup

Run from the project directory with Python 3.14, Docker Desktop in Linux container mode and PowerShell. The official evaluator uses a separate Python 3.13 environment.

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install -r backend/requirements.txt
Copy-Item .env.example .env
```

Set a unique local PostgreSQL password and an independent signing secret with at least 32 bytes in `.env`. Run `python -c "import secrets; print(secrets.token_hex(32))"` to generate each value. Set `DATABASE_URL` to `postgresql+psycopg://resolveflow:<password>@127.0.0.1:55432/resolveflow`. URL-encode passwords if you use characters reserved in URLs.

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
docker compose -f docker-compose.yml -f compose.api.yml --profile api up -d --build
```

## Data pipeline

The `download`, `explore`, `validate`, `import` and `all` stages can be invoked separately. `explore` and `validate` both build the same profiles and processed artifacts. Imports preserve existing rows, including operational changes. To work from a clean baseline use a fresh database. Raw files and generated datasets are excluded from Git.

The default Amazon import reads 10,000 distinct ASINs from the first metadata shard in upstream order. Use `--amazon-limit 0` on the `all` stage to acquire and process all ten shards. For a custom limit beyond the first shard, run `python -m scripts.download_datasets --source amazon_electronics --amazon-full` first, then pass the desired limit to `validate` and `import`. Full processing uses batched Parquet reads and a disk-backed ID index. It requires disk space for the shards, normalized output and PostgreSQL.

## Business API

Customer and order endpoints require a customer-scoped bearer token issued by a trusted operator or integration after verifying benchmark identity. The local signer is an operator tool. Keep its secret outside customer and agent environments. For a verified benchmark customer, supply their ID as the final argument.

```powershell
.venv/Scripts/python -c "import sys; import backend.app.db.session; from backend.app.services.security import sign; print(sign('customer', sys.argv[1], 900))" VERIFIED_CUSTOMER_ID
```

For writes, first send the action to `POST /api/v1/orders/{order_id}/actions/preview` and present the returned details for customer approval. Then send the same action and the returned `confirmation_token` with `"confirmed": "yes"` to `POST /api/v1/orders/{order_id}/actions`, using an `Idempotency-Key` header. The address workflow uses `POST /customers/{customer_id}/address/preview` and `PATCH /customers/{customer_id}/address` under `/api/v1`. Encode the leading hash in retail order IDs as `%23`.

Financial changes are local ledger simulations. The application records return and exchange requests without sending email. Tests use disposable PostgreSQL schemas and published fixtures.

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
