"""Build database records from the pinned retail policy Markdown."""

import hashlib
import re
from typing import Any

from scripts.download_datasets import RAW, RETAIL, TAU


def policy_records() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Split the source policy into ordered Markdown sections.

    The first chunk includes any preamble before the first heading.

    Returns:
        The full document and its chunks with heading paths and SHA-256 checksums.

    Raises:
        OSError: If the source policy cannot be read.
        UnicodeDecodeError: If the source is not UTF-8.
        ValueError: If concatenating the chunks would alter the policy.
    """
    path = RAW / "tau2_retail" / "policy.md"
    raw = path.read_bytes()
    content = raw.decode("utf-8")
    document = {
        "id": "tau2-retail-policy", "title": "Retail agent policy", "content": content,
        "source_url": f"{RETAIL}/data/tau2/domains/retail/policy.md", "source_revision": TAU,
        "checksum": hashlib.sha256(raw).hexdigest(),
    }
    headings = list(re.finditer(r"^(#{1,6}) (.+)$", content, re.MULTILINE))
    chunks = []
    hierarchy = {}
    for index, match in enumerate(headings):
        level = len(match[1])
        hierarchy = {key: value for key, value in hierarchy.items() if key < level}
        hierarchy[level] = match[2].strip()
        start = match.start() if index else 0
        end = headings[index + 1].start() if index + 1 < len(headings) else len(content)
        section = content[start:end]
        chunks.append({
            "document_id": document["id"], "position": index, "section": list(hierarchy.values()),
            "content": section, "checksum": hashlib.sha256(section.encode()).hexdigest(),
        })
    if "".join(chunk["content"] for chunk in chunks) != content:
        raise ValueError("Policy chunking would alter source content")
    return document, chunks
