from datetime import datetime, timezone
from typing import Callable

from rdflib import Literal
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from gonefleek.config import settings
from gonefleek.models.entities import ObservationSource, PriceObservation
from gonefleek.ontology import OntologyStatus, ontology_sync
from gonefleek.ontology.client import QLeverClient, QLeverError
from gonefleek.schemas import PriceQuoteRead

_MIN_COHORT_SIZE = 3


class PriceDiscoveryService:
    def __init__(
        self,
        client: QLeverClient,
        ontology_status: Callable[[], OntologyStatus] | None = None,
    ) -> None:
        self._client = client
        self._ontology_status = ontology_status or (lambda: ontology_sync.status)

    async def close(self) -> None:
        await self._client.close()

    async def quote(
        self,
        session: AsyncSession,
        *,
        category: str,
        grade: str,
        country: str | None,
        quantity: int,
        anchor_unit_price: float | None = None,
    ) -> PriceQuoteRead:
        if quantity <= 0:
            raise ValueError("quantity must be positive")

        graph_used = False
        if self._ontology_status() == OntologyStatus.READY:
            try:
                candidate_ids = await self._semantic_candidate_ids(category)
                observations = await self._load_by_ids(session, candidate_ids)
                graph_used = bool(candidate_ids)
            except QLeverError:
                observations = []
        else:
            observations = []

        if not observations:
            observations = await self._load_exact_category(session, category)

        cohort_name, cohort = self._select_cohort(observations, grade, country)
        if not cohort and anchor_unit_price is None:
            raise ValueError("no pricing evidence for this category")

        weighted = self._weighted_values(cohort)
        if anchor_unit_price is not None:
            weighted.append((anchor_unit_price, 0.5))
        weighted.sort(key=lambda item: item[0])

        ask_unit = self._weighted_quantile(weighted, 0.5)
        reserve_unit = self._weighted_quantile(weighted, 0.25)
        floor_unit = self._weighted_quantile(weighted, 0.15)
        ask_price = round(ask_unit * quantity, 2)
        reserve_price = round(
            min(ask_price * 0.9, reserve_unit * quantity),
            2,
        )
        floor_price = round(
            min(reserve_price * 0.9, floor_unit * quantity),
            2,
        )
        total_weight = sum(weight for _, weight in weighted)
        confidence = round(min(1.0, total_weight / 8.0), 3)
        sources = sorted({observation.source.value for observation in cohort})
        provenance = [
            "qlever-semantic-cohort" if graph_used else "sqlite-category-fallback",
            cohort_name,
            *sources,
        ]
        if anchor_unit_price is not None:
            provenance.append("current-listing-anchor")

        return PriceQuoteRead(
            category=category,
            grade=grade,
            country=country,
            quantity=quantity,
            ask_price=ask_price,
            reserve_price=reserve_price,
            floor_price=floor_price,
            min_bid_increment=round(max(1.0, ask_price * 0.025), 2),
            unit_price=round(ask_unit, 4),
            sample_size=len(cohort),
            confidence=confidence,
            provenance=provenance,
        )

    async def _semantic_candidate_ids(self, category: str) -> list[int]:
        category_literal = Literal(category.casefold()).n3()
        result = await self._client.query(
            f"""
            PREFIX gf: <https://gonefleek.local/ontology#>
            PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
            SELECT DISTINCT ?observation WHERE {{
              GRAPH <urn:gonefleek:graph:market> {{
                ?observation a gf:PriceObservation ;
                  gf:category ?observedCategory .
              }}
              {{
                ?observedCategory skos:broader* ?targetCategory .
                ?targetCategory skos:prefLabel ?label .
              }}
              UNION
              {{
                GRAPH <urn:gonefleek:graph:market> {{
                  ?observedCategory skos:broader* ?targetCategory .
                  ?targetCategory skos:prefLabel ?label .
                }}
              }}
              FILTER(LCASE(STR(?label)) = {category_literal})
            }}
            """
        )
        ids: list[int] = []
        for binding in result.get("results", {}).get("bindings", []):
            value = binding.get("observation", {}).get("value", "")
            try:
                ids.append(int(value.rsplit(":", 1)[-1]))
            except ValueError:
                continue
        return ids

    async def _load_by_ids(
        self,
        session: AsyncSession,
        observation_ids: list[int],
    ) -> list[PriceObservation]:
        if not observation_ids:
            return []
        result = await session.execute(
            select(PriceObservation).where(
                PriceObservation.id.in_(observation_ids),
                PriceObservation.currency == "GBP",
            )
        )
        return list(result.scalars().all())

    async def _load_exact_category(
        self,
        session: AsyncSession,
        category: str,
    ) -> list[PriceObservation]:
        result = await session.execute(
            select(PriceObservation).where(
                func.lower(PriceObservation.category) == category.casefold(),
                PriceObservation.currency == "GBP",
            )
        )
        return list(result.scalars().all())

    def _select_cohort(
        self,
        observations: list[PriceObservation],
        grade: str,
        country: str | None,
    ) -> tuple[str, list[PriceObservation]]:
        grade_matches = [
            item for item in observations if item.grade.casefold() == grade.casefold()
        ]
        if country:
            country_matches = [
                item
                for item in grade_matches
                if item.country and item.country.casefold() == country.casefold()
            ]
            if len(country_matches) >= _MIN_COHORT_SIZE:
                return "category-grade-country", country_matches
        if len(grade_matches) >= _MIN_COHORT_SIZE:
            return "category-grade", grade_matches
        if observations:
            return "category", observations
        return "listing-only", []

    def _weighted_values(
        self,
        observations: list[PriceObservation],
    ) -> list[tuple[float, float]]:
        now = datetime.now(timezone.utc)
        weighted: list[tuple[float, float]] = []
        for observation in observations:
            observed_at = observation.observed_at
            if observed_at.tzinfo is None:
                observed_at = observed_at.replace(tzinfo=timezone.utc)
            age_days = max(0.0, (now - observed_at).total_seconds() / 86400)
            recency_weight = max(0.25, 1.0 / (1.0 + age_days / 30.0))
            source_weight = (
                3.0 if observation.source == ObservationSource.AUCTION_MATCH else 1.0
            )
            weight = max(0.05, observation.confidence * recency_weight * source_weight)
            weighted.append((observation.unit_price, weight))
        return weighted

    def _weighted_quantile(
        self,
        weighted: list[tuple[float, float]],
        quantile: float,
    ) -> float:
        if not weighted:
            raise ValueError("cannot price an empty evidence set")
        target = sum(weight for _, weight in weighted) * quantile
        cumulative = 0.0
        for value, weight in weighted:
            cumulative += weight
            if cumulative >= target:
                return value
        return weighted[-1][0]


price_discovery = PriceDiscoveryService(
    QLeverClient(
        settings.qlever_url,
        settings.qlever_access_token,
        settings.ontology_timeout_seconds,
    )
)
