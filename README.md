# GoneFleek

Hackathon monorepo for a realtime vintage wholesale market maker.

```
gonefleek/
├── api/              # FastAPI market maker service
├── bidding-tools/    # Bidding bots, simulators, and CLI helpers
└── data/             # (lives under api/data for scraped + synthetic inputs)
```

No Fleek API integration — everything runs on synthetic and scraped data.

## Quick start

```bash
cd api
uv sync
uv run gonefleek
```

- Demo UI: http://127.0.0.1:8000
- API docs: http://127.0.0.1:8000/docs

## Packages

| Folder | Purpose |
|--------|---------|
| `api/` | FastAPI backend, WebSocket feeds, market maker, data import |
| `bidding-tools/` | Tools that connect to the API for automated/simulated bidding |

See each folder's README for details.
