# GoneFleek

Hackathon monorepo for a **realtime vintage wholesale market maker** — suppliers
liquidate inventory, buyers bid in English and Dutch auctions, and scraped
joinfleek.com listings feed a growing product corpus.

**Requires Python 3.14** and [agentkit](../imperial_hack/libs/agentkit) as a path dependency.

No Fleek API integration — everything runs on **synthetic data**, **scraped
public pages**, and locally simulated trading.

## What it does

GoneFleek models a B2B vintage wholesale exchange end to end:

1. **Ingest inventory** — scrape joinfleek.com collection/product pages, or seed
   synthetic suppliers and lots. Scraped listings land as JSON in `api/data/scraped/`
   and import into SQLite as draft lots with price observations.
2. **Price and stage** — the market API derives ask/reserve/floor from category
   cohorts, grade, country, quantity, and historical auction outcomes. Suppliers
   can also list fixed-price offers with decay and volume tiers (seller dashboard).
3. **Run auctions** — English (ascending) and Dutch (descending) auctions with
   WebSocket market feeds, instant-buy, and a background auction engine.
4. **Simulate demand** — bidding-tools agents activate draft lots, place bids,
   and assemble multi-supplier consignments via the public REST/WebSocket API.
5. **Project knowledge** — an RDF graph in QLever mirrors participants, lots,
   bids, categories, and price evidence for analytics and cohort pricing.

SQLite is the source of truth. CyRedis (or an in-memory fallback) caches hot
reads. QLever is a recoverable read model, not on the critical bid path.

## Technology

| Layer | Stack | Role |
|-------|-------|------|
| **Monorepo** | [uv](https://docs.astral.sh/uv/) workspace | Single lockfile; `api`, `scraping-tools`, `bidding-tools` packages |
| **Market API** | FastAPI, Uvicorn, SQLAlchemy, aiosqlite | REST + WebSocket backend on `:8000` |
| **Orchestration** | [agentkit](../imperial_hack/libs/agentkit), DBOS | Durable workflows for scraping; shared connector/ingestion patterns |
| **Scraper app** | FastAPI + FastMCP (`mcp` SDK) | Standalone control API and Cursor MCP on `:8010` |
| **Scraping** | httpx, BeautifulSoup, `__NEXT_DATA__` JSON | Public joinfleek.com pages only; rate-limited crawl |
| **Caching** | agentkit CyRedis | Read-through cache for lots, bids, feeds; memory fallback in dev |
| **Ontology** | RDF/OWL + SKOS (`gonefleek.ttl`), rdflib, [QLever](https://github.com/ad-freiburg/qlever) | SPARQL graph at `127.0.0.1:7019`; background sync from SQLite |
| **Pricing / offers** | NumPy, sentence-transformers | Cohort quotes, semantic offer matching, consignment assembly |
| **Simulation** | Python asyncio bots | Deterministic buyer/supplier agents over REST + WebSockets |
| **Seller UI** | TypeScript (seller-dashboard) | Fixed-price offer management at `/seller` |
| **Data generation** | Faker | Synthetic suppliers, buyers, and lots for demos |

```
gonefleek/
├── api/              # FastAPI market maker service + CyRedis cache
├── bidding-tools/    # Bidding bots, simulators, and CLI helpers
├── scraping-tools/   # Standalone scraper app (REST + MCP on :8010)
├── seller-dashboard/ # Seller liquidation / offers UI
├── ontology/         # Internal RDF/OWL + SKOS market vocabulary
├── docker-compose.yml # Local QLever graph service
└── data/             # (lives under api/data for scraped + synthetic inputs)
```

## Architecture

```mermaid
flowchart LR
    subgraph ingest [Ingest]
        Scraper[scraping-tools :8010]
        JSON[api/data/scraped/*.json]
        Scraper --> JSON
    end

    subgraph core [Market core :8000]
        API[FastAPI + SQLite]
        Cache[CyRedis cache]
        MM[Market maker + auctions]
        API --> Cache
        API --> MM
    end

    subgraph clients [Clients]
        UI[Demo UI / seller dashboard]
        Bots[bidding-tools agents]
        Cursor[Cursor MCP]
    end

    subgraph graph [Knowledge]
        QLever[QLever SPARQL :7019]
    end

    JSON --> API
    Scraper -->|REST import| API
    Cursor -->|MCP| Scraper
    UI --> API
    Bots --> API
    API -->|background RDF sync| QLever
```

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

| Folder | Purpose | Key tech |
|--------|---------|----------|
| `api/` | FastAPI backend, WebSocket feeds, market maker, CyRedis cache, QLever sync | FastAPI, SQLAlchemy, agentkit, rdflib |
| `scraping-tools/` | Standalone scraper (REST + MCP on :8010) for joinfleek.com | agentkit HTN workflow, FastMCP, httpx |
| `bidding-tools/` | Simulated buyers/suppliers over the public API | asyncio, WebSockets |
| `seller-dashboard/` | Seller offers and liquidation UI | TypeScript, served at `/seller` |
| `ontology/` | RDF vocabulary and QLever index config | OWL, SKOS, QLeverfile |

## Scrape joinfleek.com

The scraper is a **standalone FastAPI app** with an embedded **MCP server** so
Cursor (or scripts) can start jobs, absorb more categories, and trigger imports
without shell access.

**Default crawl speed:** one HTTP request every **15 seconds** (`request_delay_seconds`).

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

For the hackathon story, open `http://127.0.0.1:8000/demo` and click **Run
market story**. The dashboard renders the live order book, supply/sell-through,
floor recovery, semantic goods map, and category flows from actual simulated
transactions.

Run the two sides independently:

```bash
uv run --package gonefleek-bidding-tools gonefleek-simulate-supply --duration 120
uv run --package gonefleek-bidding-tools gonefleek-simulate-demand --actors 12 --duration 120
```

## CyRedis cache

The API caches lots, bids, and market feed events via agentkit's CyRedis layer.

- **Dev:** memory fallback (persisted to `api/data/cyredis_memory.json`)
- **Prod:** set `CYREDIS_ENABLED=true` and run a CyRedis server

```bash
CYREDIS_HOST=127.0.0.1 CYREDIS_PORT=6379 CYREDIS_NAMESPACE=gonefleek
```

See each folder's README for details.
