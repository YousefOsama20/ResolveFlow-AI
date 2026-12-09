"""Encode multilingual evidence locally using the pinned E5 ONNX model."""

import os
from collections import defaultdict
from collections.abc import Sequence
from functools import lru_cache
from math import isfinite
from pathlib import Path
from typing import Literal, Protocol

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

from backend.app.models.knowledge import EMBEDDING_DIMENSIONS

MODEL_REVISION = "761b726dd34fb83930e26aab4e9ac3899aa1fa78"
MODEL_ID = f"multilingual-e5-small-int8:{MODEL_REVISION}:256"
DEFAULT_MODEL_DIR = "data/models/multilingual-e5-small"


class EmbeddingProvider(Protocol):
    """Produce vectors in a single identified embedding space."""

    model_id: str

    def encode(self, texts: Sequence[str], purpose: Literal["query", "passage"]) -> list[list[float]]:
        """Return one vector per input in the original order."""
        ...


class E5Provider:
    """Run normalized mean-pooled E5 embeddings through ONNX Runtime."""

    model_id = MODEL_ID

    def __init__(self, directory: Path, threads: int = 2) -> None:
        """Load the local tokenizer and ONNX weights for CPU inference.

        Args:
            directory: Directory containing the pinned tokenizer and ONNX model.
            threads: Number of CPU threads used by the inference session.

        Raises:
            FileNotFoundError: If either required artifact is absent.
        """
        tokenizer_path = directory / "tokenizer.json"
        model_path = directory / "onnx/model_quantized.onnx"
        if not tokenizer_path.is_file() or not model_path.is_file():
            raise FileNotFoundError(f"E5 model assets are missing under {directory}")
        self.tokenizer = Tokenizer.from_file(str(tokenizer_path))
        self.tokenizer.enable_truncation(max_length=256)
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(model_path), options, providers=["CPUExecutionProvider"])
        self.inputs = {entry.name for entry in self.session.get_inputs()}

    def encode(self, texts: Sequence[str], purpose: Literal["query", "passage"]) -> list[list[float]]:
        """Encode prefixed texts, mean-pool valid tokens, and normalize each vector.

        Args:
            texts: Texts that fit in one inference batch. Inputs truncate to 256 tokens.
            purpose: E5 prefix for a search query or indexed evidence.

        Returns:
            One 384-element unit vector per input, in input order.
        """
        if not texts:
            return []
        encoded = self.tokenizer.encode_batch([f"{purpose}: {text}" for text in texts])
        buckets: dict[int, list[int]] = defaultdict(list)
        for index, item in enumerate(encoded):
            buckets[(len(item.ids) - 1) // 16].append(index)

        output: list[list[float]] = [[] for _ in encoded]
        for indices in buckets.values():
            width = max(len(encoded[index].ids) for index in indices)
            ids = np.full((len(indices), width), 1, dtype=np.int64)
            mask = np.zeros_like(ids)
            for row, index in enumerate(indices):
                item = encoded[index]
                ids[row, :len(item.ids)] = item.ids
                mask[row, :len(item.ids)] = item.attention_mask
            arrays = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
            vectors = self.session.run(["last_hidden_state"], {key: arrays[key] for key in self.inputs})[0]
            pooled = (vectors * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1)[:, None]
            normalized = (pooled / np.linalg.norm(pooled, axis=1, keepdims=True)).tolist()
            for index, vector in zip(indices, normalized, strict=True):
                output[index] = vector
        return output


@lru_cache(maxsize=1)
def configured_provider() -> E5Provider:
    """Load one reusable CPU embedding provider from local environment settings."""
    directory = Path(os.getenv("KNOWLEDGE_MODEL_DIR", DEFAULT_MODEL_DIR))
    threads = int(os.getenv("KNOWLEDGE_MODEL_THREADS", "2"))
    if not 1 <= threads <= 16:
        raise ValueError("KNOWLEDGE_MODEL_THREADS must be between 1 and 16")
    return E5Provider(directory, threads)


def valid_vector(vector: Sequence[float]) -> bool:
    """Check the vector has the expected size and finite nonzero values."""
    return len(vector) == EMBEDDING_DIMENSIONS and all(map(isfinite, vector)) and any(vector)
