# GoneFleek

Hackathon monorepo for a realtime vintage wholesale market maker.

**Requires Python 3.14** and [agentkit](../imperial_hack/libs/agentkit) as a path dependency.

```
gonefleek/
├── api/              # FastAPI market maker service + CyRedis cache
├── bidding-tools/    # Bidding bots, simulators, and CLI helpers
├── scraping-tools/   # Standalone scraper app (REST + MCP on :8010)
├── ontology/         # Internal RDF/OWL + SKOS market vocabulary
├── docker-compose.yml # Local QLever graph service
└── data/             # (lives under api/data for scraped + synthetic inputs)
```

No Fleek API integration — everything runs on synthetic and scraped data.

## Quick start

```bash
docker compose up -d qlever
uv sync
cd api
uv run gonefleek
```

- Demo UI: http://127.0.0.1:8000
- API docs: http://127.0.0.1:8000/docs
- Health (shows cache and ontology status): http://127.0.0.1:8000/api/v1/health

## Internal market ontology

QLever runs locally on `127.0.0.1:7019` and stores an RDF projection of
participants, lots, bids, auction state, and product categories. SQLite remains
the source of truth. The API reconciles the complete graph at startup, then
batches entity updates in the background. Auction and bidding operations remain
available if QLever is temporarily unavailable; queued changes are retried.

The SPARQL endpoint is not proxied through FastAPI and is bound to loopback.
Application query/update text stays inside `gonefleek.ontology`.

Use the same development token for the container and API:

```bash
export GONEFLEEK_QLEVER_ACCESS_TOKEN=gonefleek-local-development
docker compose up -d qlever
```

Rebuild the market projection from SQLite:

```bash
cd api
uv run gonefleek-ontology reconcile
```

`docker compose down` stops QLever while retaining its named volume. To
intentionally discard the generated index and persisted updates, run
`docker compose down -v`; the ontology index will be rebuilt on the next start.
See `api/README.md` for configuration and integration-test details.

## Packages

| Folder | Purpose |
|--------|---------|
| `api/` | FastAPI backend, WebSocket feeds, market maker, CyRedis cache |
| `bidding-tools/` | Tools that connect to the API for automated/simulated bidding |
| `scraping-tools/` | Standalone scraper app (REST + MCP on :8010) for joinfleek.com |

## Scrape joinfleek.com

**Standalone scraper app** (recommended):

```bash
cd scraping-tools
uv run gonefleek-scraper
```

Then use REST (`:8010/docs`) or connect Cursor MCP to `http://127.0.0.1:8010/mcp`.

```bash
# Absorb more listings via REST
curl -X POST http://127.0.0.1:8010/api/v1/scrape/absorb \
  -H 'Content-Type: application/json' \
  -d '{"categories":["denim","y2k"],"max_items_per_category":5,"trigger_import":true}'
```

CLI one-shot:

```bash
cd scraping-tools
uv run gonefleek-scrape --categories denim --max-items 5 --import
```

Imported listings become priced draft lots rather than going live immediately.
The API preserves scrape history, creates deterministic supplier personas, and
uses QLever category cohorts plus SQLite evidence to set ask/reserve/floor
prices. Auction outcomes feed back into later quotes with higher weight than
listing asks.

Launch the staged suppliers and generate buyer demand:

```bash
cd bidding-tools
uv run gonefleek-simulate --seed 2026 --buyers 12 --duration 60
```

This drives the existing REST/WebSocket market and prints sell-through,
clearing-price, bid-depth, supplier-revenue, and timing metrics.

## Seller liquidation dashboard

```bash
cd seller-dashboard
npm install
npm run build
cd ../api
uv run gonefleek-offers backfill
uv run gonefleek
```

Open `http://127.0.0.1:8000/seller`. Scraped draft inventory becomes decaying
fixed-price offers with protected floors and volume tiers. Buyers can assemble
atomic multi-supplier consignments by natural-language/vector similarity,
semantic tags, exact quantity, and target all-in total. Remaining stock can be
sent to the existing English/Dutch auction market.

## CyRedis cache

The API caches lots, bids, and market feed events via agentkit's CyRedis layer.

- **Dev:** memory fallback (persisted to `api/data/cyredis_memory.json`)
- **Prod:** set `CYREDIS_ENABLED=true` and run a CyRedis server

```bash
CYREDIS_HOST=127.0.0.1 CYREDIS_PORT=6379 CYREDIS_NAMESPACE=gonefleek
```

See each folder's README for details.
