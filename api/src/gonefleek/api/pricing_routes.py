from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from gonefleek.database import get_session
from gonefleek.models.entities import Participant, SupplierProfile
from gonefleek.schemas import PriceQuoteRead, SupplierSimulationProfileRead
from gonefleek.services.price_discovery import price_discovery

router = APIRouter(prefix="/api/v1", tags=["pricing", "simulation"])


@router.get("/pricing/quote", response_model=PriceQuoteRead)
async def pricing_quote(
    category: str = Query(min_length=2, max_length=80),
    grade: str = Query(default="A/B", min_length=1, max_length=20),
    country: str | None = Query(default=None, max_length=80),
    quantity: int = Query(gt=0, le=10000),
    anchor_unit_price: float | None = Query(default=None, gt=0),
    session: AsyncSession = Depends(get_session),
) -> PriceQuoteRead:
    try:
        return await price_discovery.quote(
            session,
            category=category,
            grade=grade,
            country=country,
            quantity=quantity,
            anchor_unit_price=anchor_unit_price,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get(
    "/simulation/suppliers",
    response_model=list[SupplierSimulationProfileRead],
)
async def simulation_suppliers(
    session: AsyncSession = Depends(get_session),
) -> list[SupplierSimulationProfileRead]:
    result = await session.execute(
        select(SupplierProfile, Participant)
        .join(Participant, Participant.id == SupplierProfile.participant_id)
        .order_by(SupplierProfile.id)
    )
    return [
        SupplierSimulationProfileRead(
            participant_id=participant.id,
            name=participant.name,
            source=profile.source,
            urgency=profile.urgency,
            preferred_auction_type=profile.preferred_auction_type,
            activation_interval_seconds=profile.activation_interval_seconds,
            max_live_lots=profile.max_live_lots,
            simulation_seed=profile.simulation_seed,
        )
        for profile, participant in result.all()
    ]
