"""Backfill active knowledge evidence with resumable local embeddings."""

import argparse

from sqlalchemy.engine import Engine

from backend.app.db.session import connect
from backend.app.repositories.embeddings import pending_evidence, save_embeddings
from backend.app.services.embeddings import (
    EmbeddingProvider,
    configured_provider,
    valid_vector,
)
from backend.app.services.knowledge_ingestion import EvidenceKind


def backfill(engine: Engine, provider: EmbeddingProvider, batch_size: int, limit: int | None = None,
             kind: EvidenceKind | None = None) -> int:
    """Encode and commit missing vectors in independent batches.

    Args:
        engine: PostgreSQL engine holding the evidence and embedding tables.
        provider: Local or injected provider for the selected embedding space.
        batch_size: Maximum chunks per provider call and database commit.
        limit: Optional upper bound on newly processed chunks.
        kind: Optional policy or catalog subset.

    Returns:
        Number of chunks processed during this invocation.

    Raises:
        ValueError: If a limit or provider batch is invalid.
    """
    if not 1 <= batch_size <= 128 or (limit is not None and limit < 1):
        raise ValueError("Expected batch size 1–128 and an optional positive limit")
    total = 0
    after = ""
    while limit is None or total < limit:
        size = batch_size if limit is None else min(batch_size, limit - total)
        with engine.connect() as db:
            rows = pending_evidence(db, provider.model_id, size, after, kind)
        if not rows:
            break
        vectors = provider.encode([f'{row["title"]}\n{row["section"]}\n{row["body"]}' for row in rows], "passage")
        if len(vectors) != len(rows) or not all(map(valid_vector, vectors)):
            raise ValueError("Embedding provider returned an invalid batch")
        with engine.begin() as db:
            save_embeddings(db, provider.model_id, [(row["id"], vector) for row, vector in zip(rows, vectors, strict=True)])
        after = rows[-1]["id"]
        total += len(rows)
        if total == len(rows) or total % (batch_size * 16) == 0:
            print(f"{total:,} evidence chunks processed", flush=True)
    return total


def main() -> None:
    """Load the configured provider and backfill missing evidence vectors."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--source", choices=("policy", "catalog"))
    args = parser.parse_args()
    engine = connect()
    try:
        print(f"Processed {backfill(engine, configured_provider(), args.batch_size, args.limit, args.source):,} chunks")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
