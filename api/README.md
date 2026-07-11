# GoneFleek API

Realtime market maker FastAPI service for the getfleek.com hackathon.

No Fleek API integration — powered by **synthetic data** and **scraped JSON listings**.

## Quick start

```bash
cd api
uv sync
uv run gonefleek
```

Open http://127.0.0.1:8000 for the demo UI, or http://127.0.0.1:8000/docs for the OpenAPI explorer.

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
- `WS /ws/market` — global realtime feed
- `WS /ws/lots/{id}` — lot-specific feed
