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


# ---------- השירות המטאורולוגי ----------

def _get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (jerusalem-snow-alert)",
                                               "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def parse_ims_forecast(raw):
    """{date: {code, min, max, snow_code, snow_hours, rain_chance, created}}"""
    data = raw.get("data", raw) or {}
    out, desc = {}, None
    for date, day in data.items():
        if not isinstance(day, dict) or len(date) != 10:
            continue
        daily = day.get("daily") or {}
        hourly = day.get("hourly") or {}
        codes = []
        rain_ch, created = [], []
        for h in hourly.values():
            try:
                codes.append(int(h.get("weather_code")))
            except (TypeError, ValueError):
                pass
            try:
                rain_ch.append(int(h.get("rain_chance")))
            except (TypeError, ValueError):
                pass
            if h.get("created"):
                created.append(h["created"])
        try:
            dcode = int(daily.get("weather_code"))
        except (TypeError, ValueError):
            dcode = None
        snow_codes = [c for c in [dcode, *codes] if c in config.IMS_SNOW_CODES]
        # הקוד "החמור" ביותר מבין קודי השלג
        order = list(config.IMS_SNOW_FLOOR)  # כבד → קל
        snow_code = min(snow_codes, key=order.index) if snow_codes else None
        def _i(x):
            try:
                return int(x)
            except (TypeError, ValueError):
                return None
        out[date] = {
            "code": dcode,
            "min": _i(daily.get("minimum_temperature")),
            "max": _i(daily.get("maximum_temperature")),
            "snow_code": snow_code,
            "snow_slots": sum(c in config.IMS_SNOW_CODES for c in codes),
            "rain_chance": max(rain_ch) if rain_ch else None,
            "created": max(created) if created else None,
        }
        if desc is None:
            desc = ((day.get("country") or {}).get("description") or "").strip() or None
    return out, desc


def parse_ims_warnings(raw, region_id):
    data = (raw.get("data", raw) or {}).get("full_warnings_data") or {}
    seen, out = set(), []
    for per_day in data.values():
        if not isinstance(per_day, dict):
            continue
        for a in (per_day.get("r-" + str(region_id)) or {}).values():
            key = a.get("alert_id") or a.get("wid")
            if key in seen:
                continue
            seen.add(key)
            text = (a.get("text_full") or a.get("text") or a.get("full_he") or "").strip()
            title = (a.get("full_he") or a.get("text") or "").strip()
            # קהלי יעד: 18 = ציבור, 17 = תעופה, 36 = ספנות, 50 = חקלאות
            g = a.get("groups") or []
            g = list(g.values()) if isinstance(g, dict) else (g if isinstance(g, list) else [g])
            gids = {str(x).replace("g-", "") for x in g}
            if gids:
                public = "18" in gids
            else:
                public = not any(k in text + title for k in ("רום טיסה", "מרום טיסה", "FL0", "FL1"))
            if not public:
                continue
            out.append({
                "id": str(key),
                "severity": a.get("severity_id"),
                "type": a.get("warning_type_id"),
                "title": title,
                "text": text,
                "from": a.get("valid_from"),
                "to": a.get("valid_to"),
                "snow": "שלג" in text or "שלג" in (a.get("full_he") or ""),
            })
    return out


def fetch_ims():
    """מחזיר {"days":..., "description":..., "warnings":[...], "error":...}"""
    if not config.IMS.get("enabled"):
        return None
    res = {"days": {}, "description": None, "warnings": [], "error": None}
    try:
        raw = _get_json(config.IMS["forecast_url"].format(lid=config.IMS["location_id"]))
        res["days"], res["description"] = parse_ims_forecast(raw)
    except Exception as e:  # noqa: BLE001
        res["error"] = f"forecast: {e}"[:200]
    try:
        res["warnings"] = parse_ims_warnings(_get_json(config.IMS["warnings_url"]), config.IMS["region_id"])
    except Exception as e:  # noqa: BLE001
        res["error"] = ((res["error"] or "") + f" warnings: {e}")[:300]
    return res
