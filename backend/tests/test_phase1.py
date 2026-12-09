"""Verify Phase 1 source integrity, database constraints, retail routes, and evaluator replay."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any, Never, cast
from urllib.parse import quote
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Table, create_engine, func, select, text
from sqlalchemy.engine import Connection, Engine, make_url
from sqlalchemy.exc import IntegrityError

from backend.app.db.session import database_url
from backend.app.main import app
from backend.app.models import platform
from backend.app.models import tables as t
from backend.app.services.security import sign
from scripts import import_retail
from scripts.download_datasets import SOURCES, download, verify
from scripts.import_policies import policy_records
from scripts.prepare_evaluation import Baseline, load_tasks
from scripts.validate_data import load_retail, retail_quality


@pytest.fixture(scope="session")
def postgres(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Engine, Config]]:
    """Create and migrate an isolated PostgreSQL schema for the test session.

    Temporarily point DATABASE_URL at the new schema and drop the schema
    when the fixture is torn down.

    Args:
        tmp_path_factory: Factory used to isolate import reports.

    Yields:
        The schema-scoped engine and Alembic configuration.
    """
    main = create_engine(database_url())
    namespace = "test_" + uuid4().hex
    with main.begin() as db:
        db.execute(text(f"CREATE SCHEMA {namespace}"))
    url = make_url(database_url()).update_query_dict({"options": f"-csearch_path={namespace},public"})
    from _pytest.monkeypatch import MonkeyPatch
    with MonkeyPatch.context() as patch:
        patch.setenv("DATABASE_URL", url.render_as_string(hide_password=False))
        patch.setenv("ENABLE_BENCHMARK_AUTH", "true")
        patch.delenv("REDIS_URL", raising=False)
        engine = create_engine(url)
        config = Config("alembic.ini")
        try:
            with engine.connect() as db:
                assert db.scalar(text("SELECT current_schema()")) == namespace
                assert db.scalar(text("SELECT to_regclass(:table)"), {"table": f"{namespace}.alembic_version"}) is None
            command.upgrade(config, "head")
            command.check(config)
            patch.setattr(import_retail, "REPORTS", tmp_path_factory.mktemp("reports"))
            yield engine, config
        finally:
            engine.dispose()
            with main.begin() as db:
                db.execute(text(f"DROP SCHEMA {namespace} CASCADE"))
            main.dispose()


@pytest.fixture(scope="session")
def seeded(postgres: tuple[Engine, Config]) -> Engine:
    """Exercise migration reversal and seed the test schema twice.

    Args:
        postgres: Schema-scoped engine and migration configuration.

    Returns:
        The engine for the populated schema.
    """
    engine, config = postgres
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    import_retail.run_import()
    import_retail.run_import()
    return engine


def auth(actor: str) -> dict[str, str]:
    """Build a bearer header containing a signed benchmark customer ID."""
    return {"Authorization": "Bearer " + sign("customer", actor, 600)}


def count(db: Connection, table: Table) -> int:
    """Count rows in the given table using the active connection."""
    return cast(int, db.scalar(select(func.count()).select_from(table)))


def test_pinned_downloads_idempotent() -> None:
    """Verify that repeating a pinned download leaves each local manifest unchanged."""
    from scripts.download_datasets import manifest
    for source in SOURCES:
        original = manifest(source)
        download(source)
        verify(source)
        assert manifest(source) == original


def test_retail_transformation_and_baseline() -> None:
    """Check retail source counts and relationships and reconstruct the policy from chunks."""
    report = retail_quality(load_retail())
    assert report["records"]["order_items"] == 2978
    assert report["relationships"]["invalid_order_item_variant"] == 0
    assert report["relationships"]["payment_amount_differs_from_item_total"] == 102
    document, chunks = policy_records()
    assert "".join(c["content"] for c in chunks) == document["content"]
    assert len(chunks) == 12


def test_evaluation_splits_and_reset() -> None:
    """Check official split disjointness and reset a changed retail baseline."""
    train = {task["id"] for task in load_tasks("train")}
    test = {task["id"] for task in load_tasks("test")}
    assert len(train) == 74 and len(test) == 40 and not train & test
    baseline = Baseline()
    state = baseline.reset()
    state["orders"].clear()
    assert len(baseline.reset()["orders"]) == 1000


def test_constraints_idempotent_seed_and_source_separation(seeded: Engine) -> None:
    """Verify seed counts, pgvector availability, and order-item key constraints."""
    with seeded.begin() as db:
        assert count(db, t.customer) == 500
        assert count(db, t.product) == 50
        assert count(db, t.catalog) == 10000
        assert db.scalar(text("SELECT count(*) FROM pg_extension WHERE extname = 'vector'")) == 1
        invalid = dict(db.execute(select(t.order_item).limit(1)).mappings().one())
        with pytest.raises(IntegrityError), db.begin_nested():
            db.execute(t.order_item.insert().values(**{**invalid, "order_id": "missing"}))
        with pytest.raises(IntegrityError), db.begin_nested():
            db.execute(t.order_item.insert().values(**invalid))


def test_api_reads_and_cancel_idempotency(seeded: Engine) -> None:
    """Check ownership, retail reads, and replay of a confirmed cancellation.

    Args:
        seeded: Isolated database engine populated with benchmark customers
            and orders.
    """
    with seeded.begin() as db:
        order = db.execute(select(t.order).where(t.order.c.status == "pending").limit(1)).mappings().one()
        other_customer = db.scalar(select(t.customer.c.id).where(t.customer.c.id != order["customer_id"]).limit(1))
    actor, key = order["customer_id"], uuid4().hex
    url = "/api/v1/orders/" + quote(order["id"], safe="")
    headers = {**auth(actor), "Idempotency-Key": key}
    action = {"action": "cancel", "reason": "ordered by mistake"}
    with TestClient(app) as api:
        assert api.get("/api/v1/health").json() == {"status": "ok"}
        assert api.get("/api/v1/products?limit=2").status_code == 200
        assert len(api.get("/api/v1/catalog/products?limit=1").json()) == 1
        assert api.get("/api/v1/policies").status_code == 200
        assert api.get(url).status_code == 401
        assert api.get(url, headers=auth("unknown_customer")).status_code == 401
        assert other_customer is not None
        assert api.get(url, headers=auth(other_customer)).status_code == 404
        assert api.get(url + "/items", headers=headers).status_code == 200
        assert api.post(url + "/actions", json={}, headers=headers).status_code == 422
        response = api.post(url + "/actions/preview", json=action, headers=headers)
        assert response.status_code == 200, response.text
        payload = {"action": action, "confirmed": "yes", "confirmation_token": response.json()["confirmation_token"]}
        wrong = {**payload, "action": {**action, "reason": "no longer needed"}}
        assert api.post(url + "/actions", json=wrong, headers=headers).status_code == 409
        result = api.post(url + "/actions", json=payload, headers=headers)
        assert result.status_code == 200, result.text
        assert result.json()["status"] == "cancelled"
        assert api.post(url + "/actions", json=payload, headers=headers).json() == result.json()
        assert api.post(url + "/actions/preview", json=action, headers=headers).status_code == 409
    with seeded.begin() as db:
        assert db.scalar(select(func.count()).select_from(t.audit).filter_by(customer_id=actor, idempotency_key=key)) == 1


def test_write_rolls_back_when_audit_fails(seeded: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """Check that a failed audit write rolls back the order changes.

    Args:
        seeded: Isolated database engine containing a pending order.
        monkeypatch: Fixture used to replace the audit writer with a failure.
    """
    from backend.app.services import retail

    with seeded.begin() as db:
        order = db.execute(select(t.order).where(t.order.c.status == "pending").limit(1)).mappings().one()
    actor = order["customer_id"]
    url = "/api/v1/orders/" + quote(order["id"], safe="")
    headers = {**auth(actor), "Idempotency-Key": uuid4().hex}
    action = {"action": "cancel", "reason": "no longer needed"}

    def fail(*args: object) -> Never:
        """Force the audit call to fail before the request transaction commits."""
        raise RuntimeError("intentional audit failure")

    monkeypatch.setattr(retail, "record", fail)
    with TestClient(app, raise_server_exceptions=False) as api:
        preview = api.post(url + "/actions/preview", json=action, headers=headers)
        payload = {"action": action, "confirmed": "yes", "confirmation_token": preview.json()["confirmation_token"]}
        assert api.post(url + "/actions", json=payload, headers=headers).status_code == 500
        assert api.get(url, headers=headers).json()["status"] == "pending"


@pytest.mark.parametrize("action", ["shipping_address", "payment", "modify_items", "return", "exchange"])
def test_order_policy_operations(seeded: Engine, action: str) -> None:
    """Exercise order actions and reject ineligible item selections.

    Args:
        seeded: Isolated database engine with eligible benchmark orders.
        action: Parametrized order action used to select the request and
            expected outcome.
    """
    status = "delivered" if action in {"return", "exchange"} else "pending"
    with seeded.begin() as db:
        original = t.payment_transaction.alias()
        replacement = t.variant.alias()
        query = (
            select(
                t.order.c.id, t.order.c.customer_id, t.order.c.address, original.c.payment_method_id,
                t.order_item.c.item_id, replacement.c.id.label("replacement"), t.payment_method.c.id.label("second_method"),
            )
            .select_from(t.order.join(original, t.order.c.id == original.c.order_id)
                         .join(t.order_item, t.order.c.id == t.order_item.c.order_id)
                         .join(replacement, replacement.c.product_id == t.order_item.c.product_id)
                         .outerjoin(t.payment_method, (t.payment_method.c.customer_id == t.order.c.customer_id)
                                    & (t.payment_method.c.kind == "paypal")
                                    & (t.payment_method.c.id != original.c.payment_method_id)))
            .where(t.order.c.status == status, replacement.c.available, replacement.c.id != t.order_item.c.item_id)
            .order_by(t.order.c.id.desc())
        )
        if action == "payment":
            query = query.where(t.payment_method.c.id.is_not(None))
        elif action in {"modify_items", "exchange"}:
            query = query.where(~original.c.payment_method_id.like("gift_card%"))
        row = db.execute(query.limit(1)).mappings().first()
    assert row is not None
    headers = {**auth(row["customer_id"]), "Idempotency-Key": uuid4().hex}
    url = "/api/v1/orders/" + quote(row["id"], safe="") + "/actions"
    payload: dict[str, Any] = {"action": action}
    if action == "shipping_address":
        payload["address"] = row["address"]
    else:
        payload["payment_method_id"] = row["second_method"] if action == "payment" else row["payment_method_id"]
    if action in {"return", "exchange", "modify_items"}:
        payload["item_ids"] = [row["item_id"]]
    if action in {"exchange", "modify_items"}:
        payload["new_item_ids"] = [row["replacement"]]
    with TestClient(app) as api:
        if "item_ids" in payload:
            invalid = {**payload, "item_ids": ["missing-item"]}
            assert api.post(url + "/preview", json=invalid, headers=headers).status_code == 409
        first = api.post(url + "/preview", json=payload, headers=headers)
        assert first.status_code == 200, first.text
        path = {
            "shipping_address": "address", "return": "returns", "exchange": "exchanges",
        }.get(action, "actions")
        result = api.request("PATCH" if action == "shipping_address" else "POST",
                             url.removesuffix("actions") + path, json={
            "action": payload, "confirmation_token": first.json()["confirmation_token"], "confirmed": "yes",
        }, headers=headers)
        assert result.status_code == 200, result.text
        assert result.json()["status"] == {
            "exchange": "exchange requested", "return": "return requested", "modify_items": "pending (item modified)",
        }.get(action, "pending")
    request_table = {"return": platform.return_request, "exchange": platform.exchange_request}.get(action)
    if request_table is not None:
        with seeded.begin() as db:
            assert db.scalar(select(request_table.c.order_id).filter_by(order_id=row["id"])) == row["id"]


def test_customer_default_address(seeded: Engine) -> None:
    """Verify the confirmed default-address workflow.

    Args:
        seeded: Isolated database engine containing an existing customer.
    """
    with seeded.begin() as db:
        customer = db.execute(select(t.customer).limit(1)).mappings().one()
    url = f"/api/v1/customers/{customer['id']}/address"
    headers = {**auth(customer["id"]), "Idempotency-Key": uuid4().hex}
    address = {**customer["address"], "address2": ""}
    with TestClient(app) as api:
        preview = api.post(url + "/preview", json=address, headers=headers)
        assert preview.status_code == 200, preview.text
        result = api.patch(url, json={
            "address": address, "confirmed": "yes", "confirmation_token": preview.json()["confirmation_token"],
        }, headers=headers)
        assert result.status_code == 200, result.text
        assert result.json()["address"] == address


def test_bitext_output_provenance_and_split_disjointness() -> None:
    """Verify source provenance, intent coverage, and inquiry separation across Bitext splits."""
    import json

    from scripts.download_datasets import BITEXT, RAW
    from scripts.preprocess_bitext import normalize

    target = RAW.parent / "processed" / "nlp"
    seen = {}
    records = set()
    for split in ("train", "validation", "test"):
        rows = json.loads((target / f"{split}.json").read_bytes())
        assert len({row["intent"] for row in rows}) == 46
        for row in rows:
            key = normalize(row["inquiry"])
            assert seen.setdefault(key, split) == split
            origin = row["provenance"]
            assert origin["revision"] == BITEXT
            assert origin["record_number"] not in records
            records.add(origin["record_number"])
    assert len(records) == 44884


def test_official_evaluator_when_configured(tmp_path: Path) -> None:
    """Run the official offline evaluator when its interpreter is configured.

    Args:
        tmp_path: Directory for the evaluator subprocess and its results.
    """
    import os
    import subprocess

    python = os.getenv("TAU2_TEST_PYTHON")
    if not python:
        pytest.skip("Set TAU2_TEST_PYTHON to the separate pinned evaluator environment")
    subprocess.run(
        [python, "-m", "backend.tests.evaluation_smoke", str(tmp_path)],
        check=True, timeout=120,
    )
