import hashlib
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

import numpy as np
from sentence_transformers import SentenceTransformer

from gonefleek.models.entities import InventoryOffer, VolumeDiscountTier

_CENT = Decimal("0.01")
MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"


@dataclass(frozen=True, slots=True)
class OfferPrice:
    base_unit_price: Decimal
    decayed_unit_price: Decimal
    effective_unit_price: Decimal
    total_price: Decimal
    discount_percent: Decimal
    completed_intervals: int


class OfferPricingService:
    def quote(
        self,
        offer: InventoryOffer,
        quantity: int,
        tiers: list[VolumeDiscountTier],
        *,
        now: datetime | None = None,
    ) -> OfferPrice:
        if quantity <= 0 or (
            offer.remaining_quantity > 0 and quantity > offer.remaining_quantity
        ):
            raise ValueError("quantity is outside available inventory")
        current_time = now or datetime.now(timezone.utc)
        started = offer.decay_started_at
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        elapsed = max(0.0, (current_time - started).total_seconds())
        intervals = int(elapsed // max(1, offer.decay_interval_seconds))
        base = Decimal(str(offer.base_unit_price))
        floor = Decimal(str(offer.floor_unit_price))
        rate = Decimal(str(offer.decay_percent))
        decayed = max(floor, base * ((Decimal("1") - rate) ** intervals))
        discount = Decimal("0")
        for tier in sorted(tiers, key=lambda item: item.min_quantity):
            if quantity >= tier.min_quantity:
                discount = Decimal(str(tier.discount_percent))
        effective = max(floor, decayed * (Decimal("1") - discount))
        total = (effective * quantity).quantize(_CENT, rounding=ROUND_HALF_UP)
        return OfferPrice(
            base_unit_price=base,
            decayed_unit_price=decayed.quantize(_CENT, rounding=ROUND_HALF_UP),
            effective_unit_price=effective.quantize(_CENT, rounding=ROUND_HALF_UP),
            total_price=total,
            discount_percent=discount,
            completed_intervals=intervals,
        )


class LocalEmbeddingService:
    def __init__(self) -> None:
        self._model: SentenceTransformer | None = None
        self._lock = threading.Lock()

    @property
    def model_name(self) -> str:
        return MODEL_NAME

    def source_text(self, offer: InventoryOffer, tags: list[str]) -> str:
        return " | ".join(
            value
            for value in (
                offer.title,
                offer.description,
                offer.category,
                offer.grade,
                offer.country or "",
                " ".join(sorted(tags)),
            )
            if value
        )

    def source_hash(self, text: str) -> str:
        return hashlib.sha256(text.encode()).hexdigest()

    def encode(self, texts: list[str]) -> np.ndarray:
        with self._lock:
            if self._model is None:
                self._model = SentenceTransformer(MODEL_NAME)
            vectors = self._model.encode(
                texts,
                convert_to_numpy=True,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
        return np.asarray(vectors, dtype=np.float32)

    def pack(self, vector: np.ndarray) -> bytes:
        return np.asarray(vector, dtype=np.float32).tobytes()

    def unpack(self, data: bytes, dimensions: int) -> np.ndarray:
        vector = np.frombuffer(data, dtype=np.float32, count=dimensions)
        return vector.copy()

    def cosine(self, left: np.ndarray, right: np.ndarray) -> float:
        denominator = float(np.linalg.norm(left) * np.linalg.norm(right))
        if denominator == 0:
            return 0.0
        return float(np.dot(left, right) / denominator)


offer_pricing = OfferPricingService()
local_embeddings = LocalEmbeddingService()
