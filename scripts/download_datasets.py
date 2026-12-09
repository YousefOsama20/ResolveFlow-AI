"""Fetch and verify pinned retail, Bitext, and Amazon Electronics source files."""

import argparse
import hashlib
import json
import shutil
import tempfile
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from urllib.request import urlopen

RAW = Path(__file__).resolve().parents[1] / "data" / "raw"
TAU = "65e418bb7cea9cbf546811ac9ec96e7f4468e6c4"
BITEXT = "12dd624ddcd3057382b2faad661bcda1fa869491"
AMAZON = "2b6d039ed471f2ba5fd2acb718bf33b0a7e5598e"
RETAIL = f"https://raw.githubusercontent.com/sierra-research/tau2-bench/{TAU}"
HF = "https://huggingface.co/datasets"
CHECKSUMS = json.loads(Path(__file__).with_name("dataset_checksums.json").read_bytes())
BITEXT_FILE = "bitext-retail-ecommerce-llm-chatbot-training-dataset.csv"


def files(source: str, full: bool = False) -> Iterator[tuple[str, str]]:
    """Enumerate pinned assets for a dataset.

    Args:
        source: Dataset key from SOURCES. Unknown keys yield no entries.
        full: Include all ten Electronics shards instead of the first shard.

    Yields:
        Relative local filenames paired with their upstream URLs.
    """
    if source == "tau2_retail":
        yield "LICENSE", f"{RETAIL}/LICENSE"
        for name in ("db.json", "tasks.json", "split_tasks.json", "policy.md"):
            yield name, f"{RETAIL}/data/tau2/domains/retail/{name}"
        for name in ("data_model.py", "tools.py", "environment.py", "utils.py"):
            yield f"reference/{name}", f"{RETAIL}/src/tau2/domains/retail/{name}"
        for name in ("evaluator.py", "evaluator_env.py", "evaluator_action.py"):
            yield f"reference/{name}", f"{RETAIL}/src/tau2/evaluator/{name}"
    elif source == "bitext":
        base = f"{HF}/bitext/Bitext-retail-ecommerce-llm-chatbot-training-dataset/resolve/{BITEXT}"
        for name in (BITEXT_FILE, "README.md"):
            yield name, f"{base}/{name}"
    elif source == "amazon_electronics":
        base = f"{HF}/McAuley-Lab/Amazon-Reviews-2023/resolve/{AMAZON}"
        yield "README.md", f"{base}/README.md"
        for index in range(10 if full else 1):
            name = f"full-{index:05d}-of-00010.parquet"
            yield name, f"{base}/raw_meta_Electronics/{name}"


def digest(path: Path) -> str:
    """Read the file at path and return its hexadecimal SHA-256 digest."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_json(path: Path, payload: object) -> None:
    """Write JSON by replacing the destination with a completed temporary file.

    Args:
        path: Destination file. Missing parent directories are created.
        payload: JSON-serializable data.

    Raises:
        OSError: If the file cannot be written or replaced.
        TypeError: If a value is not JSON-serializable.
        ValueError: If the payload contains circular references.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as out:
        temporary = Path(out.name)
        try:
            json.dump(payload, out, indent=2, ensure_ascii=False)
            out.write("\n")
        except BaseException:
            out.close()
            temporary.unlink()
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def manifest(source: str) -> dict[str, dict[str, str | int]]:
    """Load the local download manifest.

    Args:
        source: Dataset key from SOURCES.

    Returns:
        Metadata keyed by relative filename, or an empty mapping before download.

    Raises:
        OSError: If the existing manifest cannot be read.
        JSONDecodeError: If the manifest contains invalid JSON.
    """
    path = RAW / source / "manifest.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def verify(source: str) -> None:
    """Check local assets against their recorded and pinned integrity values.

    The default asset set must be present. Each recorded file is verified,
    including optional Electronics shards already in the manifest.

    Args:
        source: Dataset key from SOURCES.

    Raises:
        ValueError: If the manifest is missing or incomplete, or if an asset
            differs in size or checksum.
        OSError: If an asset or manifest cannot be read.
    """
    entries = manifest(source)
    if not entries:
        raise ValueError(f"No download manifest for {source}")
    if not {name for name, _ in files(source)} <= entries.keys():
        raise ValueError(f"Incomplete download manifest for {source}")
    for name, entry in entries.items():
        if CHECKSUMS[source].get(name, entry["sha256"]) != entry["sha256"]:
            raise ValueError(f"Pinned checksum mismatch: {source}/{name}")
        path = RAW / source / name
        if path.stat().st_size != entry["bytes"] or digest(path) != entry["sha256"]:
            raise ValueError(f"Checksum mismatch: {path}")


def download(source: str, full: bool = False) -> None:
    """Download missing assets from a pinned dataset revision.

    Check recorded files before reusing them. Stream unrecorded assets to
    temporary files and update the manifest after each asset is accepted.

    Args:
        source: Dataset key from SOURCES.
        full: Include all ten Electronics shards instead of the first shard.

    Raises:
        ValueError: If a recorded file, pre-existing raw file, or download
            differs from its expected URL or checksum.
        OSError: If a network or file operation fails.
    """
    directory = RAW / source
    entries = manifest(source)
    for name, url in files(source, full):
        path = directory / name
        expected = CHECKSUMS[source].get(name)
        if name in entries:
            if (entries[name]["url"] != url or digest(path) != entries[name]["sha256"]
                    or (expected and entries[name]["sha256"] != expected)):
                raise ValueError(f"Raw file differs from pinned manifest: {path}")
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
            temporary = Path(out.name)
            try:
                with urlopen(url, timeout=90) as response:
                    shutil.copyfileobj(response, out, length=1024 * 1024)
            except BaseException:
                out.close()
                temporary.unlink()
                raise
        try:
            record = {
                "url": url, "bytes": temporary.stat().st_size,
                "sha256": digest(temporary), "download_date": date.today().isoformat(),
            }
            if expected and record["sha256"] != expected:
                raise ValueError(f"Download differs from pinned SHA-256: {url}")
            if path.exists():
                if digest(path) != record["sha256"]:
                    raise ValueError(f"Existing raw file differs from upstream: {path}")
            else:
                temporary.rename(path)
            entries[name] = record
            write_json(directory / "manifest.json", entries)
            print(f"{source}/{name}: {record['bytes']:,} bytes", flush=True)
        finally:
            temporary.unlink(missing_ok=True)


SOURCES = ("tau2_retail", "bitext", "amazon_electronics")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", choices=(*SOURCES, "all"), default="all")
    parser.add_argument("--amazon-full", action="store_true")
    args = parser.parse_args()
    for source in SOURCES if args.source == "all" else (args.source,):
        download(source, args.amazon_full)
