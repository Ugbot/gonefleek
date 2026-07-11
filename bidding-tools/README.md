# Bidding Tools

CLI helpers and bots that connect to the GoneFleek API for simulated or automated bidding.

## Setup

```bash
cd bidding-tools
uv sync
```

## Usage

Tools will call the API at `http://127.0.0.1:8000` by default. Start the API first:

```bash
cd ../api
uv run gonefleek
```

Add scripts here for:
- WebSocket bid listeners
- Automated buyer bots
- Load-test bid generators
