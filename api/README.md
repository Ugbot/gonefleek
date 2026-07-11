# GoneFleek API

Realtime market maker FastAPI service for the getfleek.com hackathon.

No Fleek API integration — powered by **synthetic data** and **scraped JSON listings** (agentkit scraper).

## Quick start

```bash
cd api
uv sync
uv run gonefleek
```

Open http://127.0.0.1:8000 for the demo UI, or http://127.0.0.1:8000/docs for the OpenAPI explorer.

Health reports both the CyRedis backend and the internal ontology projection
state: `GET /api/v1/health`.

On first boot the app auto-loads:
- synthetic suppliers, buyers, and lots
- any JSON files in `data/scraped/`

## Data workflow

### Synthetic data

```bash
uv run gonefleek-seed synthetic --suppliers 6 --buyers 12 --lots 20
```

### Scraped data

Drop scraped listing JSON into `data/scraped/`, then:

```bash
uv run gonefleek-seed scraped --file sample_listings.json
uv run gonefleek-seed scraped --all
```

Scraped imports create or update draft lots. Each timestamped listing becomes
an immutable `PriceObservation`; a later scrape updates pricing and metadata
only while its lot remains draft. Live and terminal auction history is never
rewritten. Real vendor identities map to stable `SupplierProfile` records, and
unknown vendors are deterministically partitioned into category supply desks.

## API

- `POST /api/v1/data/synthetic` — generate synthetic marketplace data
- `POST /api/v1/data/scraped/import` — import one scraped JSON file
- `POST /api/v1/data/scraped/import-all` — import all files in `data/scraped/`
- `GET /api/v1/data/scraped/files` — list available scraped files
- `POST /api/v1/participants` — register supplier or buyer
- `POST /api/v1/lots` — create inventory lot manually
- `POST /api/v1/lots/{id}/go-live` — start auction
- `POST /api/v1/lots/{id}/bids` — place bid
- `POST /api/v1/lots/{id}/instant-buy` — buy at ask immediately
- `GET /api/v1/pricing/quote` — typed category/grade/country pricing guidance
- `GET /api/v1/simulation/suppliers` — staged supplier behavior profiles
- `WS /ws/market` — global realtime feed
- `WS /ws/lots/{id}` — lot-specific feed

## QLever ontology projection

The API maintains an internal RDF projection in the local QLever service.
SQLite is authoritative; QLever is a recoverable read model and never sits on
the critical path for a bid or auction transition.

The vocabulary in `../ontology/gonefleek.ttl` defines:

- participants specialized as suppliers and buyers
- lots, bids, ownership, bidding, and winning-bid relationships
- prices, quantities, grades, provenance, and timestamps
- scraped and matched-auction price observations with normalized unit prices
- SKOS concepts for auction type, lot/bid status, and data source
- a small clothing category hierarchy; unknown category strings become stable
  concepts beneath `VintageClothing`

Dynamic resources use stable `urn:gonefleek:` identifiers and are stored in
the named graph `urn:gonefleek:graph:market`. The static OWL/SKOS vocabulary
remains in QLever's default graph.

### Start and configure

Start QLever from the repository root before the API:

```bash
docker compose up -d qlever
cd api
uv run gonefleek
```

Relevant API settings:

```bash
GONEFLEEK_ONTOLOGY_ENABLED=true
GONEFLEEK_QLEVER_URL=http://127.0.0.1:7019
GONEFLEEK_QLEVER_ACCESS_TOKEN=gonefleek-local-development
GONEFLEEK_ONTOLOGY_TIMEOUT_SECONDS=5
GONEFLEEK_ONTOLOGY_SYNC_BATCH_SIZE=100
GONEFLEEK_ONTOLOGY_RETRY_SECONDS=2
```

The access token must match the value passed to Docker Compose. It is used only
for internal SPARQL updates and is neither logged nor returned by the API.
QLever is bound to loopback, and FastAPI exposes no SPARQL, graph browsing,
market-mining, or graph-management route.

`ontology_status` in `/api/v1/health` is one of `ready`, `syncing`,
`unavailable`, or `disabled`. An unavailable graph does not make the market API
unhealthy.

### Reconciliation and persistence

Startup performs a full SQLite-to-QLever reconciliation after data seeding.
Subsequent entity changes are deduplicated and written in bounded batches.
Failed batches remain queued with bounded exponential backoff.

Operators can request the same full reconciliation locally:

```bash
uv run gonefleek-ontology reconcile
```

QLever indexes and update state live in the Compose named volume. A normal
`docker compose down` preserves them. `docker compose down -v` intentionally
removes that generated state, after which `docker compose up -d qlever`
rebuilds the static index and the API repopulates the market graph.

### Integration verification

The integration suite uses a real QLever instance; it does not mock the graph
service:

```bash
QLEVER_TEST_CONTAINER=<qlever-container-name> \
  uv run pytest -q tests/integration/test_ontology.py
```

`QLEVER_TEST_URL` and `QLEVER_TEST_ACCESS_TOKEN` override the default local
endpoint and token. Setting `QLEVER_TEST_CONTAINER` enables the outage/restart
recovery test using Podman; without it, only that test is skipped.

## Price discovery

Pricing uses bundle-normalized GBP unit prices. QLever selects semantically
compatible category cohorts; SQLite loads the authoritative numeric evidence,
and the API computes recency-weighted quantiles.

- scraped asking prices provide cold-start evidence
- matched auction prices have three times the source weight
- cohort fallback is category+grade+country, category+grade, category, then the
  current listing anchor
- quotes include ask, reserve, floor, bid increment, unit price, sample count,
  confidence, and provenance
- when QLever is unavailable, exact-category SQLite evidence is used without
  blocking imports or bids

Every English or Dutch match records a transaction observation, so repeated
simulations progressively replace listing assumptions with clearing prices.
The API exposes typed quote results but never exposes SPARQL.

## Inventory offers and consignments

`gonefleek-offers backfill` converts scraped draft lots into active offers
without deleting source history. Offer unit price compounds toward its floor:

```text
max(floor, base × (1 - decay_rate) ^ completed_intervals)
```

The highest eligible quantity tier discounts the decayed price, but never
below the floor.

- `GET/POST /api/v1/offers`
- `PATCH /api/v1/offers/{id}`
- `POST /api/v1/offers/{id}/purchase`
- `POST /api/v1/offers/{id}/pause|resume`
- `POST /api/v1/offers/{id}/auction-remainder`
- `POST /api/v1/consignment-orders/fill-or-kill`

Fill-or-kill orders combine multiple offers atomically. Exact quantity and
target+tolerance are hard limits; buyer presets weight price, local
`all-MiniLM-L6-v2` vector similarity, and QLever-backed semantic tags. Retries
with the same buyer/idempotency key return the original terminal result.

Seller bundles reserve exact quantities from multiple source offers and publish
one atomic composite listing. Source availability excludes reservations;
release restores availability, while a sale consumes every component.

Market analytics are available under `/api/v1/market/analytics/*`, including
order-book depth, time series, semantic-map points, and category-flow edges.
`POST /api/v1/demo/run` starts a deterministic non-destructive hackathon story.
