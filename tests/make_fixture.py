"""יוצר נתוני דמה: סערה קרה ביום הרביעי, יום גבולי לפניה, ושאר הימים חמים."""
import json
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from snow_alert import config  # noqa: E402

random.seed(7)
START = datetime(2026, 12, 6)
TIMES = [(START + timedelta(hours=h)).strftime("%Y-%m-%dT%H:00") for h in range(24 * config.FORECAST_DAYS)]


def series(bias_t=0.0, bias_p=1.0):
    d = {k: [] for k in config.HOURLY_VARS}
    for ts in TIMES:
        day = (datetime.fromisoformat(ts) - START).days
        hr = int(ts[11:13])
        if day == 3:      # סערה קרה
            t2, rh, t850, fzl = 0.8 + bias_t, 96, -5.5 + bias_t, 850 + 150 * bias_t
            pr = (1.4 * bias_p) if 2 <= hr <= 14 else 0.1
        elif day == 2:    # התקררות, ממטרים גבוליים
            t2, rh, t850, fzl = 3.5 + bias_t, 88, -2.5 + bias_t, 1300
            pr = 0.6 * bias_p if 16 <= hr <= 21 else 0
        else:
            t2, rh, t850, fzl, pr = 10 + bias_t, 60, 4, 2600, 0
        d["temperature_2m"].append(round(t2 + random.uniform(-0.3, 0.3), 1))
        d["relative_humidity_2m"].append(rh)
        d["dew_point_2m"].append(None)
        d["precipitation"].append(round(pr, 1))
        d["snowfall"].append(round(pr * 0.7, 2) if t2 < 1.2 and pr else 0)
        d["freezing_level_height"].append(fzl)
        d["temperature_850hPa"].append(t850)
        d["temperature_500hPa"].append(-30)
        d["wind_speed_10m"].append(20)
        d["wind_direction_10m"].append(290)
    return d


det = {}
for i, mid in enumerate(config.DETERMINISTIC_MODELS):
    det[mid] = {"model_id": mid, "times": TIMES,
                "members": {0: series(bias_t=random.uniform(-0.8, 1.8), bias_p=random.uniform(0.3, 1.3))}}
# מודלים קצרי טווח: ARPEGE ~4 ימים, UKMO/ICON ~7 ימים
for mid, days_len in (("meteofrance_seamless", 4), ("ukmo_seamless", 7), ("icon_seamless", 7)):
    for k, arr in det[mid]["members"][0].items():
        det[mid]["members"][0][k] = arr[:24 * days_len] + [None] * (len(arr) - 24 * days_len)
ens = {}
for mid in config.ENSEMBLE_MODELS:
    ens[mid] = {"model_id": mid, "times": TIMES,
                "members": {m: series(bias_t=random.gauss(0.6, 1.2), bias_p=random.uniform(0, 1.4)) for m in range(21)}}

out = Path(__file__).parent / "fixtures" / "storm.json"
out.parent.mkdir(exist_ok=True)
import time
now = int(time.time())
runs = {n: {"init": now - 3600 * (6 + i), "available": now - 3600 * (2 + i)}
        for i, n in enumerate([v[0] for v in list(config.DETERMINISTIC_MODELS.values()) + list(config.ENSEMBLE_MODELS.values())])}
runs["JMA (יפני)"] = {"init": now - 3600 * 30, "available": now - 3600 * 26}
ims = {"days": {
    "2026-12-06": {"code": 1250, "min": 9, "max": 15, "snow_code": None, "snow_slots": 0, "rain_chance": 0, "created": "2026-12-06 08:00:00"},
    "2026-12-07": {"code": 1220, "min": 8, "max": 13, "snow_code": None, "snow_slots": 0, "rain_chance": 10, "created": "2026-12-06 08:00:00"},
    "2026-12-08": {"code": 1140, "min": 3, "max": 7, "snow_code": 1080, "snow_slots": 2, "rain_chance": 90, "created": "2026-12-06 08:00:00"},
    "2026-12-09": {"code": 1060, "min": 0, "max": 3, "snow_code": 1060, "snow_slots": 6, "rain_chance": 90, "created": "2026-12-06 08:00:00"}},
  "description": "צפוי גשם, ובהרים הגבוהים שלג. עלייה ניכרת בטמפרטורות לקראת סוף השבוע.",
  "warnings": [{"id": "77", "severity": 2, "type": 3, "title": "שלג בהרים הגבוהים",
                "text": "ביום רביעי צפוי שלג בהרי ירושלים מעל 700 מ'. נדרשת זהירות בנסיעה.",
                "from": "2026-12-09 00:00", "to": "2026-12-09 23:00", "snow": True}],
  "error": None}
out.write_text(json.dumps({"det": det, "ens": ens, "runs": runs, "ims": ims, "failed": {}}))
print("wrote", out)
