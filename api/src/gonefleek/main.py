from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from gonefleek.api.data_routes import router as data_router
from gonefleek.api.analytics_routes import router as analytics_router
from gonefleek.api.offer_routes import router as offer_router
from gonefleek.api.pricing_routes import router as pricing_router
from gonefleek.api.routes import router as api_router
from gonefleek.config import settings
from gonefleek.background import startup
from gonefleek.websocket.manager import handle_global_feed, handle_lot_feed


@asynccontextmanager
async def lifespan(app: FastAPI):
    runtime = await startup()
    try:
        yield
    finally:
        await runtime.stop()


app = FastAPI(
    title=settings.app_name,
    description="Realtime market maker for Fleek wholesale inventory liquidation and bidding.",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)
app.include_router(data_router)
app.include_router(pricing_router)
app.include_router(offer_router)
app.include_router(analytics_router)

dashboard_dist = Path(__file__).parents[3] / "seller-dashboard" / "dist"
if dashboard_dist.exists():
    app.mount(
        "/seller/assets",
        StaticFiles(directory=dashboard_dist / "assets"),
        name="seller-assets",
    )


@app.get("/", response_class=HTMLResponse)
async def demo_page() -> str:
    return DEMO_HTML


@app.get("/seller", response_class=FileResponse)
@app.get("/seller/{path:path}", response_class=FileResponse)
@app.get("/market", response_class=FileResponse)
@app.get("/demo", response_class=FileResponse)
@app.get("/showcase", response_class=FileResponse)
async def seller_dashboard(path: str = "") -> FileResponse:
    if not dashboard_dist.exists():
        raise RuntimeError("seller dashboard has not been built")
    return FileResponse(dashboard_dist / "index.html")


@app.websocket("/ws/market")
async def market_feed(websocket: WebSocket) -> None:
    await handle_global_feed(websocket)


@app.websocket("/ws/lots/{lot_id}")
async def lot_feed(websocket: WebSocket, lot_id: int) -> None:
    await handle_lot_feed(websocket, lot_id)


def run() -> None:
    import uvicorn

    uvicorn.run("gonefleek.main:app", host="0.0.0.0", port=8000, reload=True)


DEMO_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>GoneFleek Market Maker</title>
  <style>
    :root {
      color-scheme: dark;
      --bg: #0b0f14;
      --panel: #121821;
      --accent: #7cf4c4;
      --accent-2: #ff7a59;
      --text: #e8eef7;
      --muted: #8da0b8;
      --border: #243041;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: "IBM Plex Sans", system-ui, sans-serif;
      background: radial-gradient(circle at top left, #162033, var(--bg) 55%);
      color: var(--text);
      min-height: 100vh;
    }
    header {
      padding: 1.5rem 2rem;
      border-bottom: 1px solid var(--border);
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 1rem;
    }
    header h1 { margin: 0; font-size: 1.4rem; letter-spacing: 0.02em; }
    header p { margin: 0.25rem 0 0; color: var(--muted); font-size: 0.9rem; }
    .status { font-size: 0.85rem; color: var(--accent); }
    main {
      display: grid;
      grid-template-columns: 1.2fr 1fr;
      gap: 1rem;
      padding: 1rem 2rem 2rem;
    }
    .panel {
      background: color-mix(in srgb, var(--panel) 92%, white 8%);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 1rem;
      min-height: 320px;
    }
    .panel h2 {
      margin: 0 0 0.75rem;
      font-size: 1rem;
      text-transform: uppercase;
      letter-spacing: 0.08em;
      color: var(--muted);
    }
    .lot {
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 0.85rem;
      margin-bottom: 0.75rem;
      cursor: pointer;
      transition: border-color 0.15s ease;
    }
    .lot:hover, .lot.active { border-color: var(--accent); }
    .lot-title { font-weight: 600; }
    .lot-meta { color: var(--muted); font-size: 0.85rem; margin-top: 0.25rem; }
    .price { color: var(--accent); font-weight: 700; }
    .feed {
      font-family: "IBM Plex Mono", monospace;
      font-size: 0.78rem;
      max-height: 520px;
      overflow: auto;
      white-space: pre-wrap;
      line-height: 1.45;
    }
    .controls {
      display: flex;
      gap: 0.5rem;
      margin-top: 0.75rem;
      flex-wrap: wrap;
    }
    input, select, button {
      background: #0f1520;
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 0.55rem 0.7rem;
      font: inherit;
    }
    button {
      background: linear-gradient(135deg, var(--accent), #4fd3ff);
      color: #041018;
      border: none;
      font-weight: 700;
      cursor: pointer;
    }
    button.secondary {
      background: transparent;
      color: var(--accent-2);
      border: 1px solid var(--accent-2);
    }
    @media (max-width: 900px) {
      main { grid-template-columns: 1fr; }
    }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>GoneFleek Market Maker</h1>
      <p>Realtime liquidation auctions for Fleek suppliers and buyers</p>
    </div>
    <div class="status" id="connection-status">Connecting...</div>
  </header>
  <main>
    <section class="panel">
      <h2>Live Inventory</h2>
      <div id="lots"></div>
      <div class="controls">
        <select id="buyer-select"></select>
        <input id="bid-amount" type="number" step="1" placeholder="Bid amount" />
        <button id="place-bid">Place Bid</button>
        <button id="instant-buy" class="secondary">Instant Buy</button>
      </div>
    </section>
    <section class="panel">
      <h2>Market Feed</h2>
      <div class="feed" id="feed"></div>
    </section>
  </main>
  <script>
    const lotsEl = document.getElementById("lots");
    const feedEl = document.getElementById("feed");
    const statusEl = document.getElementById("connection-status");
    const buyerSelect = document.getElementById("buyer-select");
    const bidAmountInput = document.getElementById("bid-amount");
    let selectedLotId = null;
    let lots = [];

    function log(event) {
      const line = `[${new Date().toLocaleTimeString()}] ${event.event} ${JSON.stringify(event.payload)}`;
      feedEl.textContent = line + "\\n" + feedEl.textContent;
    }

    async function loadParticipants() {
      const res = await fetch("/api/v1/participants?role=buyer");
      const buyers = await res.json();
      buyerSelect.innerHTML = buyers.map(b => `<option value="${b.id}">${b.name}</option>`).join("");
    }

    function renderLots() {
      lotsEl.innerHTML = lots.map(lot => `
        <div class="lot ${selectedLotId === lot.id ? 'active' : ''}" data-id="${lot.id}">
          <div class="lot-title">${lot.title}</div>
          <div class="lot-meta">${lot.category} · ${lot.quantity} pcs · ${lot.auction_type} · ${lot.status} · ${lot.data_source}</div>
          <div class="lot-meta">Current: <span class="price">$${lot.current_price}</span> · Ask: $${lot.ask_price}</div>
        </div>
      `).join("");
      document.querySelectorAll(".lot").forEach(el => {
        el.addEventListener("click", () => {
          selectedLotId = Number(el.dataset.id);
          renderLots();
        });
      });
    }

    async function loadLots() {
      const res = await fetch("/api/v1/lots");
      lots = await res.json();
      if (!selectedLotId && lots.length) selectedLotId = lots[0].id;
      renderLots();
    }

    async function placeBid() {
      if (!selectedLotId) return;
      const amount = Number(bidAmountInput.value);
      const buyer_id = Number(buyerSelect.value);
      const res = await fetch(`/api/v1/lots/${selectedLotId}/bids`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ buyer_id, amount }),
      });
      const data = await res.json();
      if (!res.ok) alert(data.detail || "Bid failed");
      await loadLots();
    }

    async function instantBuy() {
      if (!selectedLotId) return;
      const buyer_id = Number(buyerSelect.value);
      const res = await fetch(`/api/v1/lots/${selectedLotId}/instant-buy?buyer_id=${buyer_id}`, {
        method: "POST",
      });
      const data = await res.json();
      if (!res.ok) alert(data.detail || "Instant buy failed");
      await loadLots();
    }

    function connectFeed() {
      const ws = new WebSocket(`ws://${location.host}/ws/market`);
      ws.onopen = () => { statusEl.textContent = "Live market feed connected"; };
      ws.onclose = () => {
        statusEl.textContent = "Disconnected — retrying...";
        setTimeout(connectFeed, 1500);
      };
      ws.onmessage = (msg) => {
        const event = JSON.parse(msg.data);
        log(event);
        if (event.lot_id) loadLots();
      };
      setInterval(() => ws.readyState === WebSocket.OPEN && ws.send("ping"), 20000);
    }

    document.getElementById("place-bid").addEventListener("click", placeBid);
    document.getElementById("instant-buy").addEventListener("click", instantBuy);
    loadParticipants();
    loadLots();
    connectFeed();
  </script>
</body>
</html>
"""
