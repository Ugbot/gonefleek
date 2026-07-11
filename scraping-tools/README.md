# Scraping Tools — Standalone Scraper App

Standalone joinfleek.com scraper with **REST control API** and **MCP** on port `8010`.

## Quick start

```bash
cd scraping-tools
uv sync
uv run gonefleek-scraper
```

- REST docs: http://127.0.0.1:8010/docs
- Health: http://127.0.0.1:8010/api/v1/health
- MCP: http://127.0.0.1:8010/mcp

See [docs/cursor-mcp.md](docs/cursor-mcp.md) for Cursor setup.

## REST examples

```bash
# Start a scrape job
curl -X POST http://127.0.0.1:8010/api/v1/scrape/jobs \
  -H 'Content-Type: application/json' \
  -d '{"categories":["denim"],"max_items_per_category":3,"request_delay_seconds":15,"trigger_import":false}'

# Poll job status
curl http://127.0.0.1:8010/api/v1/scrape/jobs/job-xxxxxxxxxxxx

# Absorb more data
curl -X POST http://127.0.0.1:8010/api/v1/scrape/absorb \
  -H 'Content-Type: application/json' \
  -d '{"categories":["y2k"],"max_items_per_category":5,"request_delay_seconds":15,"trigger_import":true}'

# List exported files
curl http://127.0.0.1:8010/api/v1/scrape/files

# Import available scraped JSON into market API
curl -X POST http://127.0.0.1:8010/api/v1/scrape/import \
  -H 'Content-Type: application/json' \
  -d '{"go_live":false,"duration_minutes":60}'
```

## CLI (one-shot)

```bash
uv run gonefleek-scrape --categories denim --max-items 3 --import
```

## Architecture

```
JoinFleekConnector → agentkit IngestionHub → HTN workflow
  fetch_pages → parse_listings → export_dataset → [trigger_api_import]
```

Output: `../api/data/scraped/scrape_{timestamp}.json`

The workflow imports only the file produced by the current scrape job. Imported
inventory remains staged as draft lots for supplier simulation; it is not
automatically launched.

## Pricing and provenance

Collection records are enriched from product pages by canonical product ID,
with product slug as a fallback when JoinFleek uses different IDs between page
types. Each exported listing includes:

- bundle `total_price` and normalized `unit_price`
- three-letter `currency` and whether it was inferred
- whether shipping is included in the captured total
- vendor ID/name, grade, country, and source URL
- confidence values for supplier, grade, country, and price
- the exact scrape timestamp

Invalid quantity and zero/missing price records fail the quality gate. GBP is
the canonical JoinFleek currency; inferred currency is explicitly marked.
Repeated scrapes are valuable: the API stores each timestamped observation
instead of discarding price changes.

## Environment

```
GONEFLEEK_SCRAPER_API_BASE_URL=http://127.0.0.1:8000
GONEFLEEK_SCRAPER_API_PORT=8010
GONEFLEEK_SCRAPER_SCRAPE_OUTPUT_DIR=../api/data/scraped
GONEFLEEK_SCRAPER_MAX_ITEMS_PER_CATEGORY=10
GONEFLEEK_SCRAPER_ENRICH_PRODUCT_DETAILS=true
GONEFLEEK_SCRAPER_REQUEST_DELAY_SECONDS=15
GONEFLEEK_SCRAPER_MCP_ENABLED=true
```

Requires Python 3.14 and agentkit from `../../imperial_hack/libs/agentkit`.
