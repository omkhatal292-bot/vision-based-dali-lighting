# Vision-Based DALI Lighting Control

Python/FastAPI backend for occupancy-driven lighting, with a single-light controller and a two-zone controller over Modbus TCP.

## Delivery scope

This repository contains the seven supplied code/configuration files and replacement documentation. The original camera frontend (`templates/index.html` and `static/`) was not supplied. The root page therefore shows a backend notice; **this package does not include a working camera detector**. Detection results must be posted by a separate client. Other computer vision projects and the original ZIP contents are not included.

## Setup (Windows PowerShell)

Requires Python 3.10 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python -m uvicorn app:app --env-file .env --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/docs to inspect and exercise the API.
Dependency pins are retained from the supplied project; this release does not claim they are current or vulnerability-free.

## Configuration

| Setting | Default | Purpose |
|---|---|---|
| DALI_SIMULATION | true | No PLC network connection unless explicitly false |
| DALI_MODE | single | single for Easy Mode; zones for Full DALI mode |
| PLC_HOST | 127.0.0.1 | Set locally to your PLC address |
| CERT_HOST | 127.0.0.1 | Local certificate host |

Only the selected controller connects. The single-light loop uses manual, break-schedule and occupancy state; zones use independent ROI occupancy. Single-light status fields are not zone telemetry.

The supplied single-light defaults are 5 seconds of detection hold, 5% dim level, and a 23:00–23:01 break using the server's local clock. Edit these defaults in app.py if needed. Settings are in memory and reset on restart.

Real hardware requires verified PLC register offsets, DALI addressing and module mode. The multi-driver register mapping in the supplied source is provisional. Brightness is an estimated command value, not measured output; the percentage-to-DALI mapping is not photometrically calibrated. Hardware behavior has not been verified.

## Files

- app.py: HTTP/WebSocket API and single-light control loop
- dali_controller.py: timed single-light commands
- dali_multi.py: addressed DALI commands
- zone_control.py: normalized ROI occupancy mapping
- make_cert.py: optional local development certificate generation
- requirements.txt: supplied dependency pins
- .vscode/launch.json: local debugging
- .env.example: non-secret configuration template

## API

- GET /api/status: single-light state
- POST /api/detect: {"detected": true}
- POST /api/manual: {"mode": "AUTO"} (also FULL, DIM, OFF)
- POST /api/lunch: {"start": "13:00", "end": "13:30"}
- POST /api/zones: {"zones": [{"id": 1, "roi": {"x": 0, "y": 0, "w": 0.5, "h": 1}, "addr": 0}]}
- POST /api/detect_zones: {"persons": [{"cx": 0.2, "cy": 0.5}]}
- WS /ws/state: single-light state updates

## Publishing

Create an empty GitHub repository, extract this folder and upload its **contents**, including .gitignore and .env.example. Do not upload your original archives, .env, keys, logs, or private images. No Git history is included.

The service has no authentication; keep it bound to localhost. Existing limitations include limited zone payload validation, command state not confirmed by hardware feedback, and no stale-camera timeout for zone occupancy. Do not treat it as a production lighting controller.

## Confidentiality cleanup

The installation-specific network address and company name were removed. Configuration now uses environment variables. No credentials or private keys were found in the supplied text files. Private keys generated later are ignored by Git. This review covers only these supplied files; excluded archives and missing assets were not reviewed.

No license has been assigned: confirm your rights to publish the code and choose a license before offering reuse permissions.

