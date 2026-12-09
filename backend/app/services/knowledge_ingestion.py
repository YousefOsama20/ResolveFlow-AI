"""Extract source-linked evidence from existing policy and catalog records."""

import hashlib
import json
import textwrap
from typing import Any, Literal, TypedDict

EvidenceKind = Literal["policy", "catalog"]
CATALOG_CHUNK_SIZE = 1200
_SPECIFICATIONS = {
    "product dimensions", "package dimensions", "item dimensions l x w x h",
    "item weight", "item model number", "manufacturer", "hardware interface",
    "compatible devices", "connectivity technology", "connector type",
    "screen size", "memory storage capacity",
}


class EvidenceRow(TypedDict):
    """Represent a normalized source chunk and its citation metadata."""

    id: str
    kind: EvidenceKind
    organization_id: str | None
    source_id: str
    revision: str
    source_url: str
    section: str
    category: str | None
    position: int
    title: str
    body: str
    active: bool


def evidence_id(row: EvidenceRow) -> str:
    """Hash source, revision, and content fields while excluding the visibility flag."""
    payload = {key: value for key, value in row.items() if key not in {"id", "active"}}
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def policy_evidence(row: dict[str, Any]) -> EvidenceRow:
    """Convert one tenant policy section into citation-ready evidence.

    Args:
        row: Joined policy document and chunk with verified tenant scope,
            heading metadata, provenance, and original text.

    Returns:
        Evidence with the original section text and pinned source URL.

    Raises:
        KeyError: If a required provenance field is absent.
    """
    result = EvidenceRow(
        id="", kind="policy", organization_id=row["organization_id"],
        source_id=row["chunk_id"], revision=row["provenance"]["revision"],
        source_url=row["provenance"]["url"],
        section=" > ".join(row["metadata"]["section"]), category=None,
        position=0, title=row["title"], body=row["body"], active=True,
    )
    result["id"] = evidence_id(result)
    return result


def descriptions(value: object) -> list[str]:
    """Collect nonempty text values from a string or list of strings."""
    values = value if isinstance(value, list) else [value]
    return [item.strip() for item in values if isinstance(item, str) and item.strip()]


def specifications(raw: object) -> list[str]:
    """Read approved descriptive specifications from catalog JSON details."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return []
    if not isinstance(raw, dict):
        return []
    return [
        f"{key}: {value}" for key, value in sorted(raw.items())
        if key.casefold() in _SPECIFICATIONS and isinstance(value, (str, int, float))
    ]


def catalog_evidence(row: dict[str, Any]) -> list[EvidenceRow]:
    """Split one product's descriptive fields into bounded evidence chunks.

    Args:
        row: Imported Electronics product with a parent ASIN, raw metadata,
            a pinned revision, and its source shard filename.

    Returns:
        Deterministically identified chunks with shard citations and category
        metadata. Structured prices, ratings, and availability are excluded.
    """
    payload = row["payload"]
    category = payload.get("main_category")
    title = row["title"] or row["id"]
    base = (
        "https://huggingface.co/datasets/McAuley-Lab/Amazon-Reviews-2023/"
        f"resolve/{row['source_revision']}/raw_meta_Electronics/{row['source_file']}"
    )
    chunks = []
    sections = {
        "Description": descriptions(payload.get("description")),
        "Features": descriptions(payload.get("features")),
        "Specifications": specifications(payload.get("details")),
    }
    for section, values in sections.items():
        for body in textwrap.wrap(" ".join(values), width=CATALOG_CHUNK_SIZE):
            result = EvidenceRow(
                id="", kind="catalog", organization_id=None, source_id=row["id"],
                revision=row["source_revision"], source_url=base, section=section,
                category=category if isinstance(category, str) else None,
                position=len(chunks), title=title, body=body, active=True,
            )
            result["id"] = evidence_id(result)
            chunks.append(result)
    return chunks
