"""
zone_control.py — Maps camera ROI zones to DALI drivers.

Each zone: a normalised ROI {x,y,w,h} (0..1) + a DALI short address.
Person centre inside a zone's ROI -> that zone's driver ON, else OFF.

The two drivers are switched independently via dali_multi.DaliMulti.
"""

import logging

log = logging.getLogger("zones")

# default zones — overwritten from the UI via /api/zones
ZONES = {
    1: {"roi": {"x": 0.05, "y": 0.15, "w": 0.40, "h": 0.70}, "addr": 0, "name": "Xitanium"},
    2: {"roi": {"x": 0.55, "y": 0.15, "w": 0.40, "h": 0.70}, "addr": 1, "name": "Helvar"},
}

ON_PCT  = 100     # level when a person is present
OFF_PCT = 0       # level when empty (set to 50 for "dim" instead of off)

_last = {}        # last occupancy per zone -> only write on change


def point_in_roi(px, py, roi) -> bool:
    return (roi["x"] <= px <= roi["x"] + roi["w"] and
            roi["y"] <= py <= roi["y"] + roi["h"])


def set_zone_roi(zid, roi, addr=None, name=None):
    zid = int(zid)
    if zid not in ZONES:
        ZONES[zid] = {"roi": roi, "addr": addr if addr is not None else 0,
                      "name": name or f"Zone {zid}"}
    else:
        ZONES[zid]["roi"] = roi
        if addr is not None: ZONES[zid]["addr"] = addr
        if name: ZONES[zid]["name"] = name


async def update_zones(person_centres, dali_multi):
    """
    person_centres: [{"cx":0.3,"cy":0.5}, ...] normalised
    dali_multi: a connected DaliMulti instance
    Returns {zone_id: occupied_bool}
    """
    occ = {}
    for zid, z in ZONES.items():
        occupied = any(point_in_roi(b["cx"], b["cy"], z["roi"]) for b in person_centres)
        occ[zid] = occupied
        if _last.get(zid) != occupied:
            if dali_multi and dali_multi.connected:
                await dali_multi.set_level(z["addr"], ON_PCT if occupied else OFF_PCT)
            _last[zid] = occupied
            log.info(f"Zone {zid} ({z['name']}) -> {'ON' if occupied else 'OFF'}")
    return occ
