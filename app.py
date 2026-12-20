"""
app.py — Philips Xitanium Auto-Dimming Web Server

Logic:
  Scheduled break            → OFF
  Person detected            → 100% FULL
  No person after timeout    → 5% DIM
  Manual override            → buttons set fixed state

Run:
  uvicorn app:app --host 0.0.0.0 --port 8000 --reload
"""

import os
import asyncio
import logging
import json
from datetime import datetime, time as dtime
from pathlib import Path
from typing import Set

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from dali_controller import DALIController
from dali_multi import DaliMulti
from zone_control import update_zones, set_zone_roi, ZONES

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
log = logging.getLogger("app")

# ── App ─────────────────────────────────────────────────────────────────────
app = FastAPI(title="Xitanium DALI Auto-Dim")
BASE = Path(__file__).parent
if (BASE / "static").is_dir():
    app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")

dali = DALIController()          # Zone 0 single-light Easy Mode (original)
dali_multi = DaliMulti()         # Two-driver Full DALI mode (zones)

# ── State ───────────────────────────────────────────────────────────────────
class State:
    person_detected: bool = False
    last_detection_time: float = 0
    plc_connected: bool = False
    mode: str = "AUTO"              # AUTO | MANUAL | LUNCH
    target_state: str = "DIM"       # OFF | DIM | FULL
    current_state: str = "OFF"
    manual_override: str | None = None  # "OFF" | "DIM" | "FULL" | None
    no_person_timeout_sec: int = 5   # timeout in seconds
    lunch_start: dtime = dtime(23, 0)
    lunch_end:   dtime = dtime(23, 1)
    busy: bool = False               # True while DALI command is executing

state = State()

# ── WebSocket clients ───────────────────────────────────────────────────────
clients: Set[WebSocket] = set()

async def broadcast():
    if not clients: return
    msg = json.dumps(get_state_dict())
    for ws in list(clients):
        try: await ws.send_text(msg)
        except: clients.discard(ws)


def get_state_dict() -> dict:
    now = datetime.now()
    elapsed = None
    if state.last_detection_time > 0:
        elapsed = int(asyncio.get_event_loop().time() - state.last_detection_time)
    pct = {"OFF": 0, "DIM": 5, "FULL": 100}.get(state.current_state, 0)
    return {
        "person_detected": state.person_detected,
        "current_state": state.current_state,
        "target_state": state.target_state,
        "current_percent": pct,
        "plc_connected": state.plc_connected,
        "simulated": dali.simulated,
        "mode": state.mode,
        "manual_override": state.manual_override,
        "lunch_start": state.lunch_start.strftime("%H:%M"),
        "lunch_end":   state.lunch_end.strftime("%H:%M"),
        "lunch_active": is_lunch(now.time()),
        "time_now": now.strftime("%H:%M:%S"),
        "seconds_since_detection": elapsed,
        "no_person_timeout": state.no_person_timeout_sec,
        "busy": state.busy,
    }


def is_lunch(now: dtime) -> bool:
    s, e = state.lunch_start, state.lunch_end
    return s <= now < e if s <= e else (now >= s or now < e)


# ── Models ──────────────────────────────────────────────────────────────────
class DetectPayload(BaseModel):
    detected: bool

class ManualPayload(BaseModel):
    mode: str   # "FULL" | "DIM" | "OFF" | "AUTO"

class LunchPayload(BaseModel):
    start: str
    end: str


# ── Routes ──────────────────────────────────────────────────────────────────
@app.get("/", response_class=HTMLResponse)
async def index():
    page = BASE / "templates" / "index.html"
    if page.is_file():
        return page.read_text(encoding="utf-8")
    return HTMLResponse("<h1>DALI lighting backend</h1><p>The original camera interface was not supplied. Use <a href='/docs'>API documentation</a> to test this backend.</p>")


@app.get("/api/status")
async def get_status():
    return JSONResponse(get_state_dict())


@app.post("/api/detect")
async def detect(p: DetectPayload):
    state.person_detected = p.detected
    if p.detected:
        state.last_detection_time = asyncio.get_event_loop().time()
    return {"ok": True}


@app.post("/api/manual")
async def manual(p: ManualPayload):
    m = p.mode.upper()
    if m == "AUTO":
        state.manual_override = None
        state.mode = "AUTO"
        log.info("Switched to AUTO")
    elif m in ("FULL", "DIM", "OFF"):
        state.manual_override = m
        state.mode = "MANUAL"
        log.info(f"Manual override → {m}")
    else:
        return JSONResponse({"error": "invalid"}, status_code=400)
    return {"ok": True, "mode": state.mode}


@app.post("/api/lunch")
async def lunch(p: LunchPayload):
    try:
        h1, m1 = map(int, p.start.split(":"))
        h2, m2 = map(int, p.end.split(":"))
        state.lunch_start = dtime(h1, m1)
        state.lunch_end = dtime(h2, m2)
        log.info(f"Lunch: {p.start}–{p.end}")
        return {"ok": True}
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=400)



# ── Zone routes (two-driver / ROI) ───────────────────────────────────────────
from fastapi import Request

@app.post("/api/zones")
async def api_zones(req: Request):
    """Browser sends ROI rectangles the user drew.
    body: {"zones":[{"id":1,"roi":{x,y,w,h},"addr":0,"name":"Xitanium"}, ...]}"""
    data = await req.json()
    for z in data.get("zones", []):
        set_zone_roi(z["id"], z["roi"], z.get("addr"), z.get("name"))
    return {"ok": True, "zones": ZONES}


@app.post("/api/detect_zones")
async def api_detect_zones(req: Request):
    """Browser sends person box CENTRES (normalised).
    body: {"persons":[{"cx":0.3,"cy":0.5}, ...]}"""
    data = await req.json()
    occ = await update_zones(data.get("persons", []), dali_multi)
    return {"ok": True, "occupancy": occ}


@app.websocket("/ws/state")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    clients.add(ws)
    try:
        await ws.send_text(json.dumps(get_state_dict()))
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        clients.discard(ws)


# ── Control loop ─────────────────────────────────────────────────────────────
async def control_loop():
    """Decides target state and applies it. Runs every 2 seconds."""
    while True:
        try:
            if state.busy:
                await asyncio.sleep(0.5)
                continue

            now = datetime.now().time()
            target = "DIM"

            # Priority 1: Lunch
            if is_lunch(now):
                target = "OFF"
                state.mode = "LUNCH"

            # Priority 2: Manual override
            elif state.manual_override:
                target = state.manual_override
                state.mode = "MANUAL"

            # Priority 3: AUTO from camera
            else:
                state.mode = "AUTO"
                if state.person_detected:
                    target = "FULL"
                elif state.last_detection_time > 0:
                    elapsed = asyncio.get_event_loop().time() - state.last_detection_time
                    target = "FULL" if elapsed < state.no_person_timeout_sec else "DIM"
                else:
                    target = "DIM"

            state.target_state = target

            # Apply if changed
            if target != state.current_state and dali.connected:
                await apply_state(target)

            await broadcast()
        except Exception as e:
            log.error(f"Loop error: {e}")
        await asyncio.sleep(2)


async def apply_state(target: str):
    """Send DALI commands to reach the target state — SMOOTH transitions."""
    state.busy = True
    try:
        log.info(f"Applying state: {state.current_state} → {target}")
        target_pct = {"OFF": 0, "DIM": 5, "FULL": 100}[target]
        await dali.go_to_brightness(target_pct)
        state.current_state = target
    finally:
        state.busy = False


# ── Lifecycle ────────────────────────────────────────────────────────────────
@app.on_event("startup")
async def startup():
    log.info("=" * 0)
    log.info("Xitanium DALI Auto-Dim — Starting")
    log.info("=" * 0)
    mode = os.environ.get("DALI_MODE", "single")
    if mode not in ("single", "zones"):
        raise ValueError("DALI_MODE must be single or zones")
    ok = await dali.connect() if mode == "single" else False
    state.plc_connected = ok and not dali.simulated
    # connect the two-driver zone controller (Full DALI mode)
    mok = await dali_multi.connect() if mode == "zones" else False
    log.info(f"DaliMulti connected: {mok} (simulated={dali_multi.simulated})")
    if dali.simulated:
        log.warning("★ Running in SIMULATION mode — no real PLC")
        # Set initial state in simulation too
        await apply_state("DIM")
        log.info("Open: http://localhost:8000  (simulation)")
    elif ok:
        # Initial state = DIM
        await apply_state("DIM")
        log.info("Open: http://localhost:8000")
    else:
        log.warning("PLC offline — UI still works")
    asyncio.create_task(control_loop())


@app.on_event("shutdown")
async def shutdown():
    if dali.connected:
        # On shutdown — instant off is OK (user is closing)
        await dali.turn_off()
        await dali.disconnect()
    if dali_multi.connected:
        await dali_multi.off(0)
        await dali_multi.off(1)
        await dali_multi.disconnect()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)
