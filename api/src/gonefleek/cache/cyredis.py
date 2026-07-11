from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from agentkit.cyredis.client import cyredis_using_memory, get_cyredis_client, reset_cyredis_client

from gonefleek.config import settings

logger = logging.getLogger(__name__)

_client: Any | None = None


def init_cyredis() -> None:
    global _client
    reset_cyredis_client()
    _client = get_cyredis_client()
    backend = "memory" if cyredis_using_memory() else "cyredis"
    logger.info("CyRedis cache backend: %s (namespace=%s)", backend, settings.cyredis_namespace)


def cache_backend_name() -> str:
    get_cyredis_client()
    return "memory" if cyredis_using_memory() else "cyredis"


def _key(name: str) -> str:
    return f"{settings.cyredis_namespace}:{name}"


def get_json(key: str) -> Any | None:
    if not settings.cache_enabled:
        return None
    client = get_cyredis_client()
    raw = client.get(_key(key))
    if raw is None:
        return None
    return json.loads(raw)


def set_json(key: str, value: Any, *, ttl_seconds: int | None = None) -> None:
    if not settings.cache_enabled:
        return
    client = get_cyredis_client()
    payload = json.dumps(value, default=str)
    client.set(_key(key), payload)
    if ttl_seconds and hasattr(client, "expire"):
        client.expire(_key(key), ttl_seconds)


def delete(key: str) -> None:
    if not settings.cache_enabled:
        return
    client = get_cyredis_client()
    client.delete(_key(key))


def delete_pattern(prefix: str) -> None:
    if not settings.cache_enabled:
        return
    client = get_cyredis_client()
    full_prefix = _key(prefix)
    keys = client.keys(f"{full_prefix}*")
    for key in keys:
        client.delete(key)


def append_feed_event(event: dict[str, Any], *, max_items: int = 100) -> None:
    if not settings.cache_enabled:
        return
    client = get_cyredis_client()
    feed_key = _key("market:feed")
    payload = json.dumps(event, default=str)
    if hasattr(client, "lpush"):
        client.lpush(feed_key, payload)
        if hasattr(client, "ltrim"):
            client.ltrim(feed_key, 0, max_items - 1)
        return
    existing = get_json("market:feed") or []
    existing.insert(0, event)
    set_json("market:feed", existing[:max_items])


def get_feed_events(*, limit: int = 50) -> list[dict[str, Any]]:
    if not settings.cache_enabled:
        return []
    client = get_cyredis_client()
    feed_key = _key("market:feed")
    if hasattr(client, "lrange"):
        raw_items = client.lrange(feed_key, 0, limit - 1)
        return [json.loads(item) for item in raw_items]
    return get_json("market:feed") or []
