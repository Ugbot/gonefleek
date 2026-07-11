import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from gonefleek.config import settings
from gonefleek.data.importer import DataImporter
from gonefleek.database import Base
from gonefleek.models.entities import (
    Lot,
    LotStatus,
    PriceObservation,
    SupplierProfile,
)


def _write_dataset(
    directory: Path,
    filename: str,
    *,
    observed_at: datetime,
    total_price: float,
) -> None:
    payload = {
        "source": "joinfleek.com",
        "scraped_at": observed_at.isoformat(),
        "listings": [
            {
                "external_id": "jf-repeat-1",
                "source_url": "https://www.joinfleek.com/products/repeat-1",
                "title": "Repeated Denim Bundle",
                "supplier_name": "Unknown Supplier",
                "category": "denim",
                "grade": "A/B",
                "quantity": 20,
                "total_price": total_price,
                "unit_price": total_price / 20,
                "currency": "GBP",
                "price_confidence": 0.7,
                "scraped_at": observed_at.isoformat(),
            }
        ],
    }
    (directory / filename).write_text(json.dumps(payload), encoding="utf-8")


@pytest.mark.asyncio
async def test_repeat_scrapes_preserve_history_and_update_only_drafts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first_at = datetime(2026, 7, 11, 10, tzinfo=timezone.utc)
    _write_dataset(tmp_path, "first.json", observed_at=first_at, total_price=200)
    _write_dataset(
        tmp_path,
        "second.json",
        observed_at=first_at + timedelta(hours=1),
        total_price=240,
    )
    _write_dataset(
        tmp_path,
        "third.json",
        observed_at=first_at + timedelta(hours=2),
        total_price=260,
    )
    _write_dataset(
        tmp_path,
        "fourth.json",
        observed_at=first_at + timedelta(hours=3),
        total_price=280,
    )
    monkeypatch.setattr(settings, "scraped_dir", tmp_path)

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'market.db'}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    async with sessions() as session:
        importer = DataImporter(session)
        first = await importer.import_scraped_file("first.json")
        second = await importer.import_scraped_file("second.json")

        assert first.lots_created == 1
        assert first.participants_created == 1
        assert second.lots_updated == 1
        assert second.observations_created == 1

        lot = (await session.execute(select(Lot))).scalar_one()
        assert lot.status == LotStatus.DRAFT
        assert lot.ask_price == 240
        assert lot.quantity == 20
        assert (await session.scalar(select(func.count(PriceObservation.id)))) == 2
        profile = (await session.execute(select(SupplierProfile))).scalar_one()
        assert profile.external_vendor_id.startswith("simulated:denim:")

        lot.status = LotStatus.LIVE
        await session.commit()
        third = await importer.import_scraped_file("third.json")
        await session.refresh(lot)
        assert third.lots_created == 0
        assert third.lots_updated == 0
        assert lot.ask_price == 240
        assert (await session.scalar(select(func.count(PriceObservation.id)))) == 3

        lot.status = LotStatus.EXPIRED
        await session.commit()
        fourth = await importer.import_scraped_file("fourth.json")
        assert fourth.lots_created == 1
        assert await session.scalar(select(func.count(Lot.id))) == 2
        latest_lot = (
            await session.execute(select(Lot).order_by(Lot.id.desc()).limit(1))
        ).scalar_one()
        assert latest_lot.status == LotStatus.DRAFT
        assert latest_lot.ask_price == 260

    await engine.dispose()
