import asyncio
import json
import random
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

from websockets.asyncio.client import connect

from gonefleek_bidding.client import MarketApiClient, MarketApiError

_CATEGORIES = ("denim", "tees", "y2k", "sportswear", "outerwear", "mixed")


@dataclass(slots=True)
class SimulationMetrics:
    supplier_activations: int = 0
    bids_attempted: int = 0
    bids_accepted: int = 0
    matched_lots: int = 0
    total_lots: int = 0
    total_bid_depth: int = 0
    supplier_revenue: float = 0.0
    mean_price_error: float = 0.0
    mean_time_to_match_seconds: float = 0.0
    consignments_filled: int = 0
    consignments_killed: int = 0

    def as_dict(self) -> dict[str, int | float]:
        result = asdict(self)
        result["sell_through"] = round(
            self.matched_lots / self.total_lots if self.total_lots else 0.0,
            4,
        )
        return result


class SupplierActivationBot:
    def __init__(
        self,
        client: MarketApiClient,
        metrics: SimulationMetrics,
        *,
        duration_minutes: int = 30,
        poll_interval: float = 1.0,
    ) -> None:
        self._client = client
        self._metrics = metrics
        self._duration_minutes = duration_minutes
        self._poll_interval = max(0.25, poll_interval)
        self._last_activation: dict[int, float] = {}

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self._activate_ready_lots()
                await self._manage_remainders()
            except MarketApiError:
                pass
            await _wait(stop, self._poll_interval)

    async def _activate_ready_lots(self) -> None:
        loop_time = asyncio.get_running_loop().time()
        profiles = await self._client.supplier_profiles()
        draft_lots = await self._client.lots("draft")
        live_lots = await self._client.lots("live")
        for profile in profiles:
            participant_id = int(profile["participant_id"])
            interval = int(profile["activation_interval_seconds"])
            last_activation = self._last_activation.get(participant_id, 0.0)
            if loop_time - last_activation < interval:
                continue
            live_count = sum(
                1 for lot in live_lots if int(lot["supplier_id"]) == participant_id
            )
            capacity = int(profile["max_live_lots"]) - live_count
            if capacity <= 0:
                continue
            candidates = [
                lot for lot in draft_lots if int(lot["supplier_id"]) == participant_id
            ]
            for lot in candidates[:capacity]:
                await self._client.go_live(int(lot["id"]), self._duration_minutes)
                self._metrics.supplier_activations += 1
                self._last_activation[participant_id] = loop_time

    async def _manage_remainders(self) -> None:
        offers = await self._client.offers(status="active")
        now = datetime.now().timestamp()
        eligible: list[dict[str, Any]] = []
        for offer in offers:
            created = _parse_datetime(offer.get("created_at"))
            age = now - created.timestamp() if created else 0
            threshold = max(1, int(offer["original_quantity"]) // 4)
            has_sold = int(offer["remaining_quantity"]) < int(
                offer["original_quantity"]
            )
            if (has_sold and int(offer["remaining_quantity"]) <= threshold) or age >= 180:
                eligible.append(offer)
        if eligible:
            oldest = min(eligible, key=lambda offer: (offer["created_at"], offer["id"]))
            await self._client.auction_remainder(int(oldest["id"]))


class BuyerBot:
    def __init__(
        self,
        client: MarketApiClient,
        metrics: SimulationMetrics,
        *,
        seed: int,
        index: int,
        poll_interval: float = 1.0,
    ) -> None:
        self._client = client
        self._metrics = metrics
        self._seed = seed
        self._index = index
        generator = random.Random(seed + index * 7919)
        self._preferences = set(generator.sample(_CATEGORIES, k=3))
        self._valuation_multiplier = generator.uniform(0.82, 1.18)
        self._buyer_id: int | None = None
        self._evaluation_lock = asyncio.Lock()
        self._poll_interval = max(0.25, poll_interval)
        self._poll_count = 0

    async def run(self, stop: asyncio.Event) -> None:
        self._buyer_id = await self._ensure_buyer()
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(self._poll_market(stop))
            tasks.create_task(self._listen_market(stop))

    async def _ensure_buyer(self) -> int:
        email = f"buyer-bot-{self._seed}-{self._index}@buyers.synthetic"
        try:
            buyer = await self._client.create_buyer(
                f"Buyer Bot {self._index + 1}",
                email,
            )
            return int(buyer["id"])
        except MarketApiError:
            buyers = await self._client.participants("buyer")
            for buyer in buyers:
                if buyer["email"] == email:
                    return int(buyer["id"])
            raise

    async def _poll_market(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                lots = await self._client.lots("live")
                if lots:
                    index = (self._poll_count + self._index) % len(lots)
                    await self._evaluate(lots[index])
                self._poll_count += 1
                if self._poll_count % 5 == 0:
                    await self._submit_consignment()
            except MarketApiError:
                pass
            await _wait(stop, self._poll_interval)

    async def _listen_market(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                async with connect(self._client.market_websocket_url) as websocket:
                    while not stop.is_set():
                        message = await asyncio.wait_for(websocket.recv(), timeout=1.0)
                        event = json.loads(message)
                        lot_id = event.get("lot_id")
                        if lot_id is not None:
                            await self._evaluate(await self._client.lot(int(lot_id)))
            except TimeoutError:
                continue
            except (OSError, ValueError, MarketApiError):
                await _wait(stop, 0.5)

    async def _evaluate(self, lot: dict[str, Any]) -> None:
        if lot.get("status") != "live" or self._buyer_id is None:
            return
        async with self._evaluation_lock:
            category = str(lot["category"]).casefold()
            anchor = float(lot["ask_price"]) / int(lot["quantity"])
            quote = await self._client.pricing_quote(
                category=category,
                grade=str(lot["grade"]),
                country=lot.get("country"),
                quantity=int(lot["quantity"]),
                anchor_unit_price=anchor,
            )
            preference_factor = 1.0 if category in self._preferences else 0.72
            valuation = (
                float(quote["ask_price"])
                * self._valuation_multiplier
                * preference_factor
            )
            bids = await self._client.bids(int(lot["id"]))
            if any(
                int(bid["buyer_id"]) == self._buyer_id
                and bid["status"] in {"winning", "matched"}
                for bid in bids
            ):
                return
            if lot["auction_type"] == "dutch":
                amount = float(lot["current_price"])
                if amount > valuation:
                    return
            else:
                amount = (
                    float(lot["reserve_price"])
                    if not bids
                    else float(lot["current_price"]) + float(lot["min_bid_increment"])
                )
                if amount > valuation:
                    return
            self._metrics.bids_attempted += 1
            try:
                await self._client.place_bid(
                    int(lot["id"]),
                    self._buyer_id,
                    amount,
                )
            except MarketApiError:
                return
            self._metrics.bids_accepted += 1

    async def _submit_consignment(self) -> None:
        if self._buyer_id is None:
            return
        offers = await self._client.offers(status="active")
        if not offers:
            return
        preferred = [
            offer
            for offer in offers
            if str(offer["category"]).casefold() in self._preferences
        ]
        candidates = preferred or offers
        category = str(candidates[0]["category"])
        available = sum(int(item["remaining_quantity"]) for item in candidates)
        quantity = min(15, available)
        if quantity <= 0:
            return
        average_unit = sum(
            float(item["current_unit_price"]) for item in candidates
        ) / len(candidates)
        key = f"bot-{self._seed}-{self._index}-{self._poll_count}"
        result = await self._client.fill_or_kill(
            {
                "buyer_id": self._buyer_id,
                "query_text": f"vintage {category} wholesale consignment",
                "semantic_tags": [category, "vintage"],
                "quantity": quantity,
                "target_total": round(average_unit * quantity, 2),
                "tolerance_percent": 0.15,
                "match_preset": (
                    "closest_match" if self._index % 3 == 0 else "balanced"
                ),
                "idempotency_key": key,
            }
        )
        if result["status"] == "filled":
            self._metrics.consignments_filled += 1
        else:
            self._metrics.consignments_killed += 1


class MarketSimulation:
    def __init__(
        self,
        api_url: str,
        *,
        seed: int,
        buyer_count: int,
        auction_duration_minutes: int,
        poll_interval: float = 1.0,
    ) -> None:
        self._api_url = api_url
        self._seed = seed
        self._buyer_count = buyer_count
        self._auction_duration_minutes = auction_duration_minutes
        self._poll_interval = max(0.25, poll_interval)
        self.metrics = SimulationMetrics()

    async def run(self, duration_seconds: float) -> SimulationMetrics:
        stop = asyncio.Event()
        clients: list[MarketApiClient] = []
        supplier_client = MarketApiClient(self._api_url)
        clients.append(supplier_client)
        supplier = SupplierActivationBot(
            supplier_client,
            self.metrics,
            duration_minutes=self._auction_duration_minutes,
            poll_interval=self._poll_interval,
        )
        try:
            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(supplier.run(stop))
                for index in range(self._buyer_count):
                    client = MarketApiClient(self._api_url)
                    clients.append(client)
                    buyer = BuyerBot(
                        client,
                        self.metrics,
                        seed=self._seed,
                        index=index,
                        poll_interval=self._poll_interval,
                    )
                    tasks.create_task(buyer.run(stop))
                tasks.create_task(self._stop_after(stop, duration_seconds))
            await self._collect_metrics(supplier_client)
            return self.metrics
        finally:
            for client in clients:
                await client.close()

    async def _stop_after(self, stop: asyncio.Event, duration_seconds: float) -> None:
        await asyncio.sleep(duration_seconds)
        stop.set()

    async def _collect_metrics(self, client: MarketApiClient) -> None:
        lots = await client.lots()
        matched = [lot for lot in lots if lot["status"] == "matched"]
        self.metrics.total_lots = len(lots)
        self.metrics.matched_lots = len(matched)
        price_errors: list[float] = []
        match_times: list[float] = []
        for lot in matched:
            price = float(lot["current_price"])
            ask = float(lot["ask_price"])
            self.metrics.supplier_revenue += price
            if ask > 0:
                price_errors.append(abs(price - ask) / ask)
            bids = await client.bids(int(lot["id"]))
            self.metrics.total_bid_depth += len(bids)
            created_at = _parse_datetime(lot.get("created_at"))
            updated_at = _parse_datetime(lot.get("updated_at"))
            if created_at and updated_at:
                match_times.append(max(0.0, (updated_at - created_at).total_seconds()))
        self.metrics.supplier_revenue = round(self.metrics.supplier_revenue, 2)
        if price_errors:
            self.metrics.mean_price_error = round(
                sum(price_errors) / len(price_errors),
                4,
            )
        if match_times:
            self.metrics.mean_time_to_match_seconds = round(
                sum(match_times) / len(match_times),
                2,
            )


async def _wait(stop: asyncio.Event, timeout: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=timeout)
    except TimeoutError:
        pass


def _parse_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None
