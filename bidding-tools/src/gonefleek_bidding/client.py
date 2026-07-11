from typing import Any

import httpx


class MarketApiError(RuntimeError):
    pass


class MarketApiClient:
    def __init__(self, base_url: str, timeout_seconds: float = 10.0) -> None:
        self.base_url = base_url.rstrip("/")
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(timeout_seconds),
        )

    @property
    def market_websocket_url(self) -> str:
        scheme = "wss" if self.base_url.startswith("https://") else "ws"
        host = self.base_url.split("://", 1)[-1]
        return f"{scheme}://{host}/ws/market"

    async def close(self) -> None:
        await self._client.aclose()

    async def participants(self, role: str | None = None) -> list[dict[str, Any]]:
        params = {"role": role} if role else None
        return await self._request("GET", "/api/v1/participants", params=params)

    async def create_buyer(self, name: str, email: str) -> dict[str, Any]:
        return await self._request(
            "POST",
            "/api/v1/participants",
            json={"name": name, "email": email, "role": "buyer"},
        )

    async def lots(self, status: str | None = None) -> list[dict[str, Any]]:
        params = {"status": status} if status else None
        return await self._request("GET", "/api/v1/lots", params=params)

    async def lot(self, lot_id: int) -> dict[str, Any]:
        return await self._request("GET", f"/api/v1/lots/{lot_id}")

    async def bids(self, lot_id: int) -> list[dict[str, Any]]:
        return await self._request("GET", f"/api/v1/lots/{lot_id}/bids")

    async def go_live(self, lot_id: int, duration_minutes: int) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/api/v1/lots/{lot_id}/go-live",
            params={"duration_minutes": duration_minutes},
        )

    async def place_bid(
        self,
        lot_id: int,
        buyer_id: int,
        amount: float,
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/api/v1/lots/{lot_id}/bids",
            json={"buyer_id": buyer_id, "amount": round(amount, 2)},
        )

    async def pricing_quote(
        self,
        *,
        category: str,
        grade: str,
        country: str | None,
        quantity: int,
        anchor_unit_price: float,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "category": category,
            "grade": grade,
            "quantity": quantity,
            "anchor_unit_price": anchor_unit_price,
        }
        if country:
            params["country"] = country
        return await self._request("GET", "/api/v1/pricing/quote", params=params)

    async def supplier_profiles(self) -> list[dict[str, Any]]:
        return await self._request("GET", "/api/v1/simulation/suppliers")

    async def offers(
        self,
        *,
        supplier_id: int | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if supplier_id is not None:
            params["supplier_id"] = supplier_id
        if status is not None:
            params["status"] = status
        return await self._request("GET", "/api/v1/offers", params=params)

    async def auction_remainder(self, offer_id: int) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/api/v1/offers/{offer_id}/auction-remainder",
            params={"duration_minutes": 30},
        )

    async def fill_or_kill(
        self,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            "/api/v1/consignment-orders/fill-or-kill",
            json=payload,
        )

    async def simulation_event(self, payload: dict[str, Any]) -> None:
        await self._request("POST", "/api/v1/simulation/events", json=payload)

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = await self._client.request(method, path, **kwargs)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise MarketApiError(f"{method} {path} failed") from exc
