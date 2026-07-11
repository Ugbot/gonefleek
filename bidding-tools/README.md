# Bidding Tools

CLI helpers and bots that connect to the GoneFleek API for simulated or automated bidding.

## Setup

```bash
cd bidding-tools
uv sync
```

## Market simulation

Tools will call the API at `http://127.0.0.1:8000` by default. Start the API first:

```bash
cd ../api
uv run gonefleek
```

Run deterministic supplier activation and buyer demand:

```bash
cd ../bidding-tools
uv run gonefleek-simulate \
  --api-url http://127.0.0.1:8000 \
  --seed 2026 \
  --buyers 12 \
  --duration 60 \
  --auction-minutes 30
```

Scraped imports are staged as draft lots. Supplier agents read their API
profiles, respect per-supplier live-lot limits and activation cadence, and
launch those drafts through the existing `go-live` endpoint.

Buyer agents:

- register deterministic buyer participants from the seed
- consume `WS /ws/market` and poll as a recovery path
- request typed pricing guidance from `GET /api/v1/pricing/quote`
- bid English auctions incrementally up to their valuation
- wait for Dutch prices to reach their valuation
- submit weighted multi-offer fill-or-kill consignments against active offers

All mutations use the public market REST API; bots never access SQLite or
QLever directly.

The command prints JSON metrics for activations, bid attempts/acceptance,
sell-through, bid depth, supplier revenue, mean price error versus source ask,
consignments filled/killed, and mean time to match. Reusing the same seed gives the same supplier personas,
buyer preferences, and valuation multipliers.

Independent continuous processes:

```bash
uv run gonefleek-simulate-supply --duration 120 --action-rate 1
uv run gonefleek-simulate-demand --actors 12 --duration 120 --seed 2026
uv run gonefleek-simulate-market --actors 12 --duration 120
```

Supply creates and liquidates inventory; demand submits FOK consignments and
auction bids. Both use only REST/WebSockets so market charts reflect real flows.
