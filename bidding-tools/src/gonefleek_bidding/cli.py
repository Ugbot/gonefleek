import argparse
import asyncio
import json

from gonefleek_bidding.simulation import MarketSimulation


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run deterministic GoneFleek supplier and buyer agents."
    )
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--buyers", type=int, default=8)
    parser.add_argument("--duration", type=float, default=60.0, help="Run seconds")
    parser.add_argument("--auction-minutes", type=int, default=30)
    args = parser.parse_args()
    if args.buyers <= 0 or args.duration <= 0 or args.auction_minutes <= 0:
        parser.error("buyers, duration, and auction-minutes must be positive")

    simulation = MarketSimulation(
        args.api_url,
        seed=args.seed,
        buyer_count=args.buyers,
        auction_duration_minutes=args.auction_minutes,
    )
    metrics = asyncio.run(simulation.run(args.duration))
    print(json.dumps(metrics.as_dict(), indent=2, sort_keys=True))
