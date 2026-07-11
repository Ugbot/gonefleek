import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from gonefleek_bidding.simulation import MarketSimulation


def _available_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def _write_scrape(directory: Path) -> None:
    observed_at = datetime.now(timezone.utc).isoformat()
    listings = []
    for index, category in enumerate(("denim", "y2k", "sportswear"), start=1):
        listings.append(
            {
                "external_id": f"simulation-{index}",
                "source_url": f"https://example.test/products/{index}",
                "title": f"{category.title()} Simulation Bundle",
                "supplier_name": "Simulation Wholesale",
                "vendor_id": "simulation-vendor",
                "category": category,
                "grade": "A/B",
                "quantity": 20,
                "total_price": 200,
                "unit_price": 10,
                "currency": "GBP",
                "price_confidence": 0.9,
                "scraped_at": observed_at,
            }
        )
    payload = {
        "source": "integration-fixture",
        "scraped_at": observed_at,
        "listings": listings,
    }
    (directory / "simulation.json").write_text(
        json.dumps(payload),
        encoding="utf-8",
    )


@pytest.mark.asyncio
async def test_scraped_suppliers_and_buyers_create_market_outcomes(
    tmp_path: Path,
) -> None:
    port = _available_port()
    _write_scrape(tmp_path)
    environment = {
        **os.environ,
        "GONEFLEEK_DATABASE_URL": f"sqlite+aiosqlite:///{tmp_path / 'market.db'}",
        "GONEFLEEK_SCRAPED_DIR": str(tmp_path),
        "GONEFLEEK_SEED_ON_STARTUP": "false",
        "GONEFLEEK_IMPORT_SCRAPED_ON_STARTUP": "false",
        "GONEFLEEK_ONTOLOGY_TIMEOUT_SECONDS": "1",
    }
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "gonefleek.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=Path(__file__).parents[2] / "api",
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    api_url = f"http://127.0.0.1:{port}"
    try:
        await _wait_for_api(api_url)
        async with httpx.AsyncClient(base_url=api_url, timeout=30) as client:
            response = await client.post(
                "/api/v1/data/scraped/import",
                json={
                    "filename": "simulation.json",
                    "go_live": False,
                    "duration_minutes": 1,
                },
            )
            response.raise_for_status()
            assert response.json()["lots_created"] == 3

        simulation = MarketSimulation(
            api_url,
            seed=2026,
            buyer_count=12,
            auction_duration_minutes=1,
        )
        metrics = await simulation.run(duration_seconds=10)
        assert metrics.consignments_filled > 0
        assert metrics.bids_accepted > 0
        assert metrics.matched_lots > 0
        assert metrics.supplier_revenue > 0
        await _assert_market_outcome_updates_pricing(api_url)
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


async def _wait_for_api(api_url: str) -> None:
    deadline = time.monotonic() + 15
    async with httpx.AsyncClient(timeout=1) as client:
        while time.monotonic() < deadline:
            try:
                response = await client.get(f"{api_url}/api/v1/health")
                if response.status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.1)
    raise AssertionError("test API did not start")


async def _assert_market_outcome_updates_pricing(api_url: str) -> None:
    deadline = time.monotonic() + 10
    async with httpx.AsyncClient(base_url=api_url, timeout=2) as client:
        matched = (
            await client.get("/api/v1/lots", params={"status": "matched"})
        ).json()
        assert matched
        lot = matched[0]
        params = {
            "category": lot["category"],
            "grade": lot["grade"],
            "country": lot.get("country"),
            "quantity": lot["quantity"],
            "anchor_unit_price": lot["ask_price"] / lot["quantity"],
        }
        while time.monotonic() < deadline:
            response = await client.get("/api/v1/pricing/quote", params=params)
            response.raise_for_status()
            quote = response.json()
            if quote["sample_size"] >= 2 and "auction_match" in quote["provenance"]:
                assert any(
                    source in quote["provenance"]
                    for source in (
                        "qlever-semantic-cohort",
                        "sqlite-category-fallback",
                    )
                )
                return
            await asyncio.sleep(0.1)
    raise AssertionError("matched auction was not incorporated into pricing")
