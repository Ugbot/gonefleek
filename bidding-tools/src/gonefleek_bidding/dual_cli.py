import argparse
import asyncio
import json

from gonefleek_bidding.client import MarketApiClient
from gonefleek_bidding.simulation import (
    BuyerBot,
    MarketSimulation,
    SimulationMetrics,
    SupplierActivationBot,
)


def _parser(name: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=f"Run GoneFleek {name} simulation")
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--actors", type=int, default=8)
    parser.add_argument("--duration", type=float, default=60)
    parser.add_argument("--action-rate", type=float, default=1.0)
    return parser


async def _run_supply(api_url: str, duration: float, action_rate: float) -> dict:
    client = MarketApiClient(api_url)
    metrics = SimulationMetrics()
    stop = asyncio.Event()
    poll_interval = 1.0 / max(0.05, action_rate)
    bot = SupplierActivationBot(
        client,
        metrics,
        duration_minutes=30,
        poll_interval=poll_interval,
    )
    try:
        await client.simulation_event(
            {"side": "supply", "strategy": "mixed", "action": "started"}
        )
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(bot.run(stop))
            tasks.create_task(_stop_after(stop, duration))
        await client.simulation_event(
            {"side": "supply", "strategy": "mixed", "action": "stopped"}
        )
        return metrics.as_dict()
    finally:
        await client.close()


async def _run_demand(
    api_url: str,
    seed: int,
    actors: int,
    duration: float,
    action_rate: float,
) -> dict:
    stop = asyncio.Event()
    metrics = SimulationMetrics()
    clients: list[MarketApiClient] = []
    poll_interval = 1.0 / max(0.05, action_rate)
    try:
        async with asyncio.TaskGroup() as tasks:
            for index in range(actors):
                client = MarketApiClient(api_url)
                clients.append(client)
                tasks.create_task(
                    BuyerBot(
                        client,
                        metrics,
                        seed=seed,
                        index=index,
                        poll_interval=poll_interval,
                    ).run(stop)
                )
                await client.simulation_event(
                    {
                        "side": "demand",
                        "actor_id": index,
                        "strategy": ("closest_match" if index % 3 == 0 else "balanced"),
                        "action": "started",
                    }
                )
            tasks.create_task(_stop_after(stop, duration))
        return metrics.as_dict()
    finally:
        for client in clients:
            await client.close()


async def _stop_after(stop: asyncio.Event, duration: float) -> None:
    await asyncio.sleep(duration)
    stop.set()


def supply_main() -> None:
    args = _parser("supply-side").parse_args()
    result = asyncio.run(_run_supply(args.api_url, args.duration, args.action_rate))
    print(json.dumps(result, indent=2, sort_keys=True))


def demand_main() -> None:
    args = _parser("demand-side").parse_args()
    result = asyncio.run(
        _run_demand(
            args.api_url,
            args.seed,
            args.actors,
            args.duration,
            args.action_rate,
        )
    )
    print(json.dumps(result, indent=2, sort_keys=True))


def market_main() -> None:
    args = _parser("two-sided market").parse_args()
    simulation = MarketSimulation(
        args.api_url,
        seed=args.seed,
        buyer_count=args.actors,
        auction_duration_minutes=30,
        poll_interval=1.0 / max(0.05, args.action_rate),
    )
    result = asyncio.run(simulation.run(args.duration))
    print(json.dumps(result.as_dict(), indent=2, sort_keys=True))
