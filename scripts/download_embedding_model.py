"""Fetch and verify the pinned local E5 tokenizer and ONNX weights."""

import argparse
from pathlib import Path
from urllib.request import urlopen

from backend.app.services.embeddings import DEFAULT_MODEL_DIR, MODEL_REVISION
from scripts.download_datasets import digest

ASSETS = {
    "tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
    "onnx/model_quantized.onnx": "f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193",
}


def fetch(directory: Path) -> None:
    """Verify cached model assets or download the pinned files atomically.

    Args:
        directory: Writable directory for the tokenizer and ONNX weights.

    Raises:
        OSError: If the download or local file operation fails.
        ValueError: If a cached or downloaded artifact has an unexpected hash.
    """
    base = f"https://huggingface.co/Xenova/multilingual-e5-small/resolve/{MODEL_REVISION}"
    for relative_path, expected in ASSETS.items():
        target = directory / relative_path
        if target.exists():
            if digest(target) != expected:
                raise ValueError(f"Cached model asset has an unexpected checksum: {target}")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(target.suffix + ".part")
        try:
            with urlopen(f"{base}/{relative_path}", timeout=90) as response, temporary.open("wb") as stream:
                while block := response.read(1024 * 1024):
                    stream.write(block)
            if digest(temporary) != expected:
                raise ValueError(f"Downloaded model asset has an unexpected checksum: {target.name}")
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)


def main() -> None:
    """Parse a destination and prepare the pinned embedding model."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path(DEFAULT_MODEL_DIR))
    args = parser.parse_args()
    fetch(args.directory)
    print(f"Verified E5 artifacts in {args.directory}")


if __name__ == "__main__":
    main()
