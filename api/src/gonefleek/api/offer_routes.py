from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from gonefleek.database import get_session
from gonefleek.models.entities import OfferStatus
from gonefleek.schemas import (
    BundleCreate,
    BundleRead,
    ConsignmentOrderRead,
    FillOrKillCreate,
    InventoryOfferCreate,
    InventoryOfferRead,
    InventoryOfferUpdate,
    OfferPurchaseCreate,
    OfferPurchaseRead,
)
from gonefleek.services.offer_market import OfferMarketService

router = APIRouter(prefix="/api/v1", tags=["offers", "consignments"])


def get_offer_market(
    session: AsyncSession = Depends(get_session),
) -> OfferMarketService:
    return OfferMarketService(session)


@router.get("/offers", response_model=list[InventoryOfferRead])
async def list_offers(
    supplier_id: int | None = None,
    status: str | None = None,
    service: OfferMarketService = Depends(get_offer_market),
) -> list[InventoryOfferRead]:
    try:
        parsed_status = OfferStatus(status) if status else None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="invalid offer status") from exc
    return await service.list_offers(supplier_id=supplier_id, status=parsed_status)


@router.get("/offers/{offer_id}", response_model=InventoryOfferRead)
async def get_offer(
    offer_id: int,
    service: OfferMarketService = Depends(get_offer_market),
) -> InventoryOfferRead:
    offer = await service.get_offer(offer_id)
    if offer is None:
        raise HTTPException(status_code=404, detail="offer not found")
    return offer


@router.post("/offers/bundles", response_model=BundleRead, status_code=201)
async def create_bundle(
    data: BundleCreate,
    service: OfferMarketService = Depends(get_offer_market),
) -> BundleRead:
    try:
        return await service.create_bundle(data)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/offers/{offer_id}/bundle", response_model=BundleRead)
async def get_bundle(
    offer_id: int,
    service: OfferMarketService = Depends(get_offer_market),
) -> BundleRead:
    bundle = await service.get_bundle(offer_id)
    if bundle is None:
        raise HTTPException(status_code=404, detail="bundle not found")
    return bundle


@router.post("/offers/{offer_id}/bundle/release", response_model=BundleRead)
async def release_bundle(
    offer_id: int,
    service: OfferMarketService = Depends(get_offer_market),
) -> BundleRead:
    try:
        return await service.release_bundle(offer_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/offers", response_model=InventoryOfferRead, status_code=201)
async def create_offer(
    data: InventoryOfferCreate,
    service: OfferMarketService = Depends(get_offer_market),
) -> InventoryOfferRead:
    try:
        return await service.create_offer(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/offers/{offer_id}", response_model=InventoryOfferRead)
async def update_offer(
    offer_id: int,
    data: InventoryOfferUpdate,
    service: OfferMarketService = Depends(get_offer_market),
) -> InventoryOfferRead:
    try:
        return await service.update_offer(offer_id, data)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/offers/{offer_id}/pause", response_model=InventoryOfferRead)
async def pause_offer(
    offer_id: int,
    service: OfferMarketService = Depends(get_offer_market),
) -> InventoryOfferRead:
    try:
        return await service.set_status(offer_id, OfferStatus.PAUSED)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/offers/{offer_id}/resume", response_model=InventoryOfferRead)
async def resume_offer(
    offer_id: int,
    service: OfferMarketService = Depends(get_offer_market),
) -> InventoryOfferRead:
    try:
        return await service.set_status(offer_id, OfferStatus.ACTIVE)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/offers/{offer_id}/auction-remainder")
async def auction_remainder(
    offer_id: int,
    duration_minutes: int = Query(default=30, gt=0),
    service: OfferMarketService = Depends(get_offer_market),
) -> dict[str, int]:
    try:
        lot_id = await service.auction_remainder(offer_id, duration_minutes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"lot_id": lot_id}


@router.post(
    "/offers/{offer_id}/purchase",
    response_model=OfferPurchaseRead,
)
async def purchase_offer(
    offer_id: int,
    data: OfferPurchaseCreate,
    service: OfferMarketService = Depends(get_offer_market),
) -> OfferPurchaseRead:
    try:
        return await service.purchase(offer_id, data)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post(
    "/consignment-orders/fill-or-kill",
    response_model=ConsignmentOrderRead,
)
async def fill_or_kill(
    data: FillOrKillCreate,
    service: OfferMarketService = Depends(get_offer_market),
) -> ConsignmentOrderRead:
    try:
        return await service.fill_or_kill(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get(
    "/consignment-orders/{order_id}",
    response_model=ConsignmentOrderRead,
)
async def get_consignment_order(
    order_id: int,
    service: OfferMarketService = Depends(get_offer_market),
) -> ConsignmentOrderRead:
    order = await service.get_order(order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="consignment order not found")
    return order


@router.get(
    "/consignment-orders",
    response_model=list[ConsignmentOrderRead],
)
async def list_consignment_orders(
    supplier_id: int = Query(..., gt=0),
    service: OfferMarketService = Depends(get_offer_market),
) -> list[ConsignmentOrderRead]:
    return await service.list_supplier_orders(supplier_id)
