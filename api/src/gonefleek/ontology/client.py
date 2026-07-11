from typing import Any

import httpx


class QLeverError(RuntimeError):
    pass


class QLeverClient:
    def __init__(
        self,
        endpoint: str,
        access_token: str,
        timeout_seconds: float,
    ) -> None:
        self._endpoint = endpoint.rstrip("/") + "/"
        self._access_token = access_token
        self._timeout = httpx.Timeout(timeout_seconds)
        self._client: httpx.AsyncClient | None = None

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def health(self) -> bool:
        try:
            result = await self.query("ASK { ?subject ?predicate ?object }")
        except QLeverError:
            return False
        return bool(result.get("boolean"))

    async def query(self, sparql: str) -> dict[str, Any]:
        try:
            response = await self._http_client().post(
                "",
                content=sparql.encode(),
                headers={
                    "Accept": "application/sparql-results+json",
                    "Content-Type": "application/sparql-query",
                },
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise QLeverError("QLever query failed") from exc
        if not isinstance(payload, dict):
            raise QLeverError("QLever returned an invalid query response")
        return payload

    async def update(self, sparql: str) -> None:
        try:
            response = await self._http_client().post(
                "",
                content=sparql.encode(),
                headers={
                    "Authorization": f"Bearer {self._access_token}",
                    "Content-Type": "application/sparql-update",
                },
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise QLeverError("QLever update failed") from exc

    def _http_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self._endpoint,
                timeout=self._timeout,
            )
        return self._client
