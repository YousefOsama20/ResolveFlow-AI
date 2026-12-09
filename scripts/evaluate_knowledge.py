"""Evaluate keyword, semantic, and hybrid knowledge retrieval on labeled queries."""

import argparse
import json
from pathlib import Path
from statistics import median
from time import perf_counter
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.engine import Connection

from backend.app.db.session import connect
from backend.app.models.knowledge import embedding, evidence
from backend.app.models.platform import BENCHMARK_ORG
from backend.app.schemas.knowledge import RetrievalMode, RetrievalQuery
from backend.app.services.embeddings import EmbeddingProvider, configured_provider
from backend.app.services.knowledge import retrieve
from backend.app.services.knowledge_ingestion import EvidenceKind
from scripts.download_datasets import write_json

# Encode Arabic explicitly so the fixture survives Windows shell code pages.
CASES: tuple[tuple[EvidenceKind, str, str], ...] = (
    ("policy", "cancel pending order", "Cancel pending order"),
    ("policy", "exchange delivered order", "Exchange delivered order"),
    ("policy", "return delivered order", "Return delivered order"),
    ("policy", "\u0625\u0644\u063a\u0627\u0621 \u0637\u0644\u0628 \u0644\u0633\u0647 \u0645\u0627\u062a\u0634\u062d\u0646\u0634", "Cancel pending order"),
    ("policy", "\u0643\u064a\u0641 \u0623\u0631\u062c\u0639 \u0637\u0644\u0628\u0627 \u0648\u0635\u0644\u0646\u064a\u061f", "Return delivered order"),
    ("catalog", "Kindle Paperwhite 5Pack Micro USB Cable", "B01M707FMD"),
    ("catalog", "Fatshark teleporter V3 headset", "Fatshark"),
)


def evaluate(db: Connection, provider: EmbeddingProvider) -> dict[str, Any]:
    """Measure hit rate, reciprocal rank and warm latency on the labeled cases.

    Args:
        db: Connection to the imported evidence and populated vector table.
        provider: Model used both for indexing and query embeddings.

    Returns:
        Per-mode aggregate metrics and the observed rank for each query.
    """
    coverage_query = (
        select(evidence.c.kind, func.count(evidence.c.id), func.count(embedding.c.evidence_id))
        .select_from(evidence.outerjoin(embedding, and_(
            evidence.c.id == embedding.c.evidence_id, embedding.c.model_id == provider.model_id,
        )))
        .where(evidence.c.active.is_(True)).group_by(evidence.c.kind)
    )
    report: dict[str, Any] = {
        "model_id": provider.model_id,
        "coverage": {kind: {"active": active, "embedded": encoded}
                     for kind, active, encoded in db.execute(coverage_query)},
    }
    modes: tuple[RetrievalMode, ...] = ("keyword", "semantic", "hybrid")
    provider.encode(["warmup"], "query")
    for mode in modes:
        results = []
        for kind, query, label in CASES:
            start = perf_counter()
            outcome = retrieve(
                db, RetrievalQuery(query=query, mode=mode), kind, provider=provider,
                organization_id=BENCHMARK_ORG if kind == "policy" else None,
            )
            elapsed = (perf_counter() - start) * 1000
            rank = next((index for index, hit in enumerate(outcome.hits, 1)
                         if label.casefold() in (
                             hit.section if kind == "policy" else f"{hit.source_id} {hit.title}"
                         ).casefold()), None)
            results.append({"kind": kind, "query": query, "expected": label, "rank": rank, "ms": round(elapsed, 1)})
        report[mode] = {
            "hit_at_5": round(sum(row["rank"] is not None for row in results) / len(results), 3),
            "mrr_at_5": round(sum(1 / row["rank"] for row in results if row["rank"]) / len(results), 3),
            "median_ms": round(median(row["ms"] for row in results), 1),
            "cases": results,
        }
    return report


def main() -> None:
    """Evaluate live evidence and print or save the resulting JSON report."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--require-complete", action="store_true")
    args = parser.parse_args()
    engine = connect()
    try:
        with engine.connect() as db:
            report = evaluate(db, configured_provider())
    finally:
        engine.dispose()
    if args.require_complete and (
        not {"policy", "catalog"} <= report["coverage"].keys()
        or any(row["active"] != row["embedded"] for row in report["coverage"].values())
    ):
        parser.error("Some active evidence has no embedding for the configured model")
    if args.output:
        write_json(args.output, report)
    else:
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
