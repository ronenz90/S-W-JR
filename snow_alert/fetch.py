"""שליפת נתונים מ-Open-Meteo (שמאגד את המודלים של ECMWF, NOAA, DWD, UKMO, Météo-France, ECCC, JMA)."""
import json
import re
import time
import urllib.parse
import urllib.request

from . import config

UA = "jerusalem-snow-alert (github actions)"


def _get(url: str, params: dict, retries: int = 3) -> dict:
    q = urllib.parse.urlencode(params, safe=",")
    full = f"{url}?{q}"
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(full, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                data = json.loads(r.read().decode())
            if data.get("error"):
                raise RuntimeError(data.get("reason", "api error"))
            return data
        except Exception as e:  # noqa: BLE001
            last = e
            # שגיאת פרמטר (מודל/משתנה לא נתמך) – אין טעם לנסות שוב
            if "400" in str(e) or "Cannot" in str(e):
                break
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(str(last))


def _base_params(variables, elevation):
    loc = config.LOCATION
    return {
        "latitude": loc["latitude"],
        "longitude": loc["longitude"],
        "elevation": elevation,
        "timezone": loc["timezone"],
        "forecast_days": config.FORECAST_DAYS,
        "hourly": ",".join(variables),
    }


def parse_members(hourly: dict, variables) -> tuple[list, dict]:
    """מחזיר (times, {member_index: {var: [values]}}). חבר 0 = control / ריצה דטרמיניסטית."""
    times = hourly.get("time", [])
    members: dict[int, dict] = {}
    for key, values in hourly.items():
        if key == "time":
            continue
        var = next((v for v in sorted(variables, key=len, reverse=True)
                    if key == v or key.startswith(v + "_")), None)
        if var is None:
            continue
        rest = key[len(var):]
        m = re.match(r"^(?:_member(\d{2}))?(?:_.+)?$", rest)
        if not m:
            continue
        idx = int(m.group(1)) if m.group(1) else 0
        members.setdefault(idx, {})[var] = values
    return times, members


def _fetch_model(url, model_id, alts, variables, elevation):
    errors = []
    for mid in [model_id, *alts]:
        params = _base_params(variables, elevation)
        params["models"] = mid
        try:
            data = _get(url, params)
            times, members = parse_members(data.get("hourly", {}), variables)
            if not times or not members:
                raise RuntimeError("empty response")
            # מסננים חברים שאין להם בכלל טמפרטורה/משקעים
            members = {k: v for k, v in members.items()
                       if any(x is not None for x in v.get("temperature_2m", []))}
            if not members:
                raise RuntimeError("no valid data")
            return {"model_id": mid, "times": times, "members": members}
        except Exception as e:  # noqa: BLE001
            errors.append(f"{mid}: {e}")
    raise RuntimeError("; ".join(errors))


def _fetch_meta(domains):
    """בודק את כל התיקיות האפשריות של המודל ומחזיר את meta.json של הריצה העדכנית ביותר
    (חלק מהתיקיות הן גרסאות ישנות שהפסיקו להתעדכן)."""
    best = None
    for dom in domains:
        for host in config.META_HOSTS:
            try:
                req = urllib.request.Request(f"{host}/data/{dom}/static/meta.json", headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=20) as r:
                    m = json.loads(r.read().decode())
            except Exception:  # noqa: BLE001
                continue
            if m.get("last_run_initialisation_time"):
                if not best or m["last_run_initialisation_time"] > best["last_run_initialisation_time"]:
                    best = m
                break
    return best


def fetch_model_runs():
    """{שם תצוגה: {"init": unix, "available": unix}} לכל מודל שהצלחנו לקרוא."""
    out = {}
    for table, models in ((config.META_DOMAINS, config.DETERMINISTIC_MODELS),
                          (config.META_DOMAINS_ENSEMBLE, config.ENSEMBLE_MODELS)):
        for mid, (name, _w, _a) in models.items():
            m = _fetch_meta(table.get(mid, []))
            if m:
                out[name] = {
                    "init": m["last_run_initialisation_time"],
                    "available": m.get("last_run_availability_time") or m.get("last_run_modification_time"),
                }
    return out


def fetch_all(elevation=None):
    elevation = elevation or config.LOCATION["elevation"]
    det, ens, failed = {}, {}, {}
    for mid, (name, _w, alts) in config.DETERMINISTIC_MODELS.items():
        try:
            det[mid] = _fetch_model(config.FORECAST_URL, mid, alts, config.HOURLY_VARS, elevation)
        except Exception as e:  # noqa: BLE001
            failed[name] = str(e)[:300]
        time.sleep(0.5)
    for mid, (name, _w, alts) in config.ENSEMBLE_MODELS.items():
        try:
            ens[mid] = _fetch_model(config.ENSEMBLE_URL, mid, alts, config.ENSEMBLE_VARS, elevation)
        except Exception as e:  # noqa: BLE001
            failed[name] = str(e)[:300]
        time.sleep(0.5)
    return det, ens, failed
