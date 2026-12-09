"""Cache public catalog search responses with a short expiry."""

import json
from collections.abc import Callable
from typing import Any, cast

from fastapi.encoders import jsonable_encoder
from redis import Redis, RedisError

from backend.app.services.security import digest


def client(url: str | None) -> Redis | None:
    """Configure the optional Redis client for public search.

    Args:
        url: Redis connection URL, or an empty value to disable caching.

    Returns:
        A client with decoded responses and 250 ms connection and operation timeouts, or None.

    Raises:
        ValueError: If the Redis URL is invalid.
    """
    return Redis.from_url(url, decode_responses=True, socket_timeout=0.25, socket_connect_timeout=0.25) if url else None


def public_search(
    cache: Redis | None, query: str, offset: int, limit: int,
    load: Callable[[], list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Serve a public catalog search page through a best-effort cache.

    Key pages by exact query text, offset, and limit. Cache loaded results for
    60 seconds. Redis errors and malformed cached JSON fall back to the loader.

    Args:
        cache: Redis client, or None to bypass caching.
        query: Search text as received from the client.
        offset: Number of matches to skip.
        limit: Maximum page size.
        load: Callback that loads and serializes the page on a cache miss.

    Returns:
        The cached or freshly loaded page.
    """
    if cache is None:
        return load()
    key = f"resolveflow:catalog:v1:{digest([query, offset, limit])}"
    try:
        hit = cache.get(key)
        if hit is not None:
            return json.loads(cast(str | bytes, hit))
    except (RedisError, ValueError):
        pass
    records = load()
    try:
        cache.setex(key, 60, json.dumps(jsonable_encoder(records)))
    except RedisError:
        pass
    return records
