# Drive GoneFleek Scraper from Cursor (MCP)

The standalone scraper runs a **REST control API** and an **MCP server** on the same port (`8010`).

```
Cursor ──(MCP streamable-HTTP)──▶ http://127.0.0.1:8010/mcp
Scripts ──(REST)────────────────▶ http://127.0.0.1:8010/api/v1/scrape/*
```

## Setup

1. **Start the scraper app:**

```bash
cd scraping-tools
uv sync
uv run gonefleek-scraper
```

2. **Add to Cursor** — project `.cursor/mcp.json` or `~/.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "gonefleek-scraper": {
      "url": "http://127.0.0.1:8010/mcp"
    }
  }
}
```

3. Enable the server in Cursor MCP settings.

## MCP tools

| Tool | Purpose |
|------|---------|
| `start_scrape` | Start a background scrape job |
| `get_scrape_job` | Poll job status by `job_id` |
| `list_scrape_jobs` | List recent jobs |
| `absorb_more_data` | Scrape more categories/items and optionally import |
| `list_scraped_files` | List exported JSON in `api/data/scraped/` |
| `import_to_market` | Push scraped files into GoneFleek market API |

All scrape tools accept `request_delay_seconds` (default **15**) to throttle HTTP requests.

## MCP resources

| Resource | Purpose |
|----------|---------|
| `scraper://status` | Health + last completed job |
| `scraper://files/{filename}` | Read exported JSON content |

## REST API (same capabilities)

| Method | Path |
|--------|------|
| `GET` | `/api/v1/health` |
| `POST` | `/api/v1/scrape/jobs` |
| `GET` | `/api/v1/scrape/jobs` |
| `GET` | `/api/v1/scrape/jobs/{id}` |
| `POST` | `/api/v1/scrape/absorb` |
| `GET` | `/api/v1/scrape/files` |
| `POST` | `/api/v1/scrape/import` |

OpenAPI docs: http://127.0.0.1:8010/docs

## Typical Cursor flow

1. `absorb_more_data(categories=["denim","y2k"], max_items_per_category=10, request_delay_seconds=15, trigger_import=true)`
2. `get_scrape_job(job_id="job-...")` until `status` is `completed`
3. `list_scraped_files()` to verify export

No joinfleek.com login required — public pages only.
