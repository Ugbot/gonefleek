from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from gonefleek.cache import cache_service
from gonefleek.database import get_session
from gonefleek.models.entities import LotStatus, ParticipantRole
from gonefleek.ontology import ontology_sync
from gonefleek.schemas import (
    BidCreate,
    BidRead,
    LotCreate,
    LotMatchResult,
    LotRead,
    LotStatus as LotStatusSchema,
    ParticipantCreate,
    ParticipantRead,
    ParticipantRole as ParticipantRoleSchema,
)
from gonefleek.services.market_maker import MarketMakerService

router = APIRouter(prefix="/api/v1")


def get_market_maker(
    session: AsyncSession = Depends(get_session),
) -> MarketMakerService:
    return MarketMakerService(session)


@router.get("/health")
async def health() -> dict[str, str]:
    return {
        "status": "ok",
        "cache_backend": cache_service.backend(),
        "ontology_status": ontology_sync.status.value,
    }


@router.post("/participants", response_model=ParticipantRead, status_code=201)
async def create_participant(
    data: ParticipantCreate,
    service: MarketMakerService = Depends(get_market_maker),
) -> ParticipantRead:
    try:
        return await service.create_participant(data)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/participants", response_model=list[ParticipantRead])
async def list_participants(
    role: ParticipantRoleSchema | None = Query(default=None),
    service: MarketMakerService = Depends(get_market_maker),
) -> list[ParticipantRead]:
    db_role = ParticipantRole(role.value) if role else None
    return await service.list_participants(db_role)


@router.post("/lots", response_model=LotRead, status_code=201)
async def create_lot(
    data: LotCreate,
    service: MarketMakerService = Depends(get_market_maker),
) -> LotRead:
    try:
        return await service.create_lot(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/lots", response_model=list[LotRead])
async def list_lots(
    status: LotStatusSchema | None = Query(default=None),
    service: MarketMakerService = Depends(get_market_maker),
) -> list[LotRead]:
    status_key = status.value if status else None
    cached = cache_service.get_lots(status_key)
    if cached is not None:
        return [LotRead.model_validate(item) for item in cached]

    db_status = LotStatus(status.value) if status else None
    lots = await service.list_lots(db_status)
    cache_service.set_lots(status_key, [lot.model_dump(mode="json") for lot in lots])
    return lots


@router.get("/lots/{lot_id}", response_model=LotRead)
async def get_lot(
    lot_id: int,
    service: MarketMakerService = Depends(get_market_maker),
) -> LotRead:
    cached = cache_service.get_lot(lot_id)
    if cached is not None:
        return LotRead.model_validate(cached)

    lot = await service.get_lot(lot_id)
    if lot is None:
        raise HTTPException(status_code=404, detail="Lot not found")
    cache_service.set_lot(lot_id, lot.model_dump(mode="json"))
    return lot


@router.post("/lots/{lot_id}/go-live", response_model=LotRead)
async def go_live(
    lot_id: int,
    duration_minutes: int = Query(default=30, gt=0),
    service: MarketMakerService = Depends(get_market_maker),
) -> LotRead:
    try:
        return await service.go_live(lot_id, duration_minutes=duration_minutes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/lots/{lot_id}/bids", response_model=list[BidRead])
async def list_bids(
    lot_id: int,
    service: MarketMakerService = Depends(get_market_maker),
) -> list[BidRead]:
    cached = cache_service.get_bids(lot_id)
    if cached is not None:
        return [BidRead.model_validate(item) for item in cached]

    bids = await service.list_bids(lot_id)
    cache_service.set_bids(lot_id, [bid.model_dump(mode="json") for bid in bids])
    return bids


@router.post("/lots/{lot_id}/bids", response_model=BidRead, status_code=201)
async def place_bid(
    lot_id: int,
    data: BidCreate,
    service: MarketMakerService = Depends(get_market_maker),
) -> BidRead:
    try:
        bid, _match = await service.place_bid(lot_id, data)
        return bid
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/lots/{lot_id}/instant-buy", response_model=LotMatchResult)
async def instant_buy(
    lot_id: int,
    buyer_id: int = Query(...),
    service: MarketMakerService = Depends(get_market_maker),
) -> LotMatchResult:
    try:
        return await service.instant_buy(lot_id, buyer_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
