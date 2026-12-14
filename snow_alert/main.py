"""נקודת הכניסה: שליפה → חישוב → שמירה → התרעה.

    python -m snow_alert.main                 # ריצה רגילה
    python -m snow_alert.main --test-alert    # שליחת הודעת בדיקה לכל הערוצים
    python -m snow_alert.main --dry-run       # בלי לשלוח התרעות
    python -m snow_alert.main --offline tests/fixtures/storm.json
"""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import alerts, config, fetch, scoring

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "data"
STATE = ROOT / "data" / "state.json"


def _load(p, default):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def _save(p, obj):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def _members_int(raw):
    for d in raw.values():
        d["members"] = {int(k): v for k, v in d["members"].items()}
    return raw


def run(args):
    tz = ZoneInfo(config.LOCATION["timezone"])
    now_local = (args.now or datetime.now(tz).strftime("%Y-%m-%dT%H:%M"))

    if args.offline:
        fx = _load(args.offline, {})
        det, ens, failed = _members_int(fx["det"]), _members_int(fx["ens"]), fx.get("failed", {})
        runs_raw = fx.get("runs", {})
        ims = fx.get("ims")
    else:
        det, ens, failed = fetch.fetch_all()
        try:
            runs_raw = fetch.fetch_model_runs()
        except Exception:  # noqa: BLE001
            runs_raw = {}
        ims = fetch.fetch_ims()

    if not det and not ens:
        raise SystemExit("לא התקבלו נתונים מאף מודל: " + json.dumps(failed, ensure_ascii=False))

    days = scoring.combine(det, ens, now_local)
    days_high = scoring.combine(det, ens, now_local, offset_m=config.HIGH_ELEVATION_OFFSET_M)
    high_map = {d["date"]: d["probability"] for d in days_high}
    for d in days:
        d["probability_high_neighborhoods"] = high_map.get(d["date"])

    _apply_ims(days, ims)

    max_day = max(days, key=lambda d: d["probability"]) if days else None
    latest = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
        "generated_at_local": now_local,
        "location": config.LOCATION,
        "high_offset_m": config.HIGH_ELEVATION_OFFSET_M,
        "max_probability": max_day["probability"] if max_day else 0,
        "max_date": max_day["date"] if max_day else None,
        "models_ok": {
            "deterministic": [config.DETERMINISTIC_MODELS[m][0] for m in det],
            "ensembles": [f"{config.ENSEMBLE_MODELS[m][0]}" for m in ens],
            "ensemble_members_total": sum(len(d["members"]) for d in ens.values()),
        },
        "models_failed": failed,
        "model_runs": _runs_local(runs_raw, tz),
        "ims": None if not ims else {
            "description": ims.get("description"),
            "warnings": ims.get("warnings", []),
            "error": ims.get("error"),
            "created": max((v["created"] for v in ims.get("days", {}).values() if v.get("created")), default=None),
            "page_url": config.IMS["page_url"],
            "ai_page_url": config.IMS["ai_page_url"],
        },
        "levels": [{"min": t, "key": k, "label": l, "color": c} for t, k, l, c in config.LEVELS],
        "days": days,
    }
    _save(OUT / "latest.json", latest)

    # היסטוריה – איך התחזית לכל תאריך השתנתה לאורך הזמן
    hist = _load(OUT / "history.json", [])
    hist.append({"t": now_local, "p": {d["date"]: d["probability"] for d in days}})
    _save(OUT / "history.json", hist[-config.HISTORY_MAX_RUNS:])

    # התרעות
    state = _load(STATE, {})
    sent, errors, kind = [], [], None
    if args.test_alert:
        kind = "test"
        sent, errors = alerts.dispatch("test", alerts.build_message("test", days, []), state)
    else:
        kind, changed, state = alerts.decide(days, state)
        snow_warn = [w for w in (ims or {}).get("warnings", []) if w.get("snow")]
        new_warn = [w for w in snow_warn if w["id"] not in state.get("ims_warned", [])]
        if new_warn and not kind:
            kind = "ims"
        state["ims_warned"] = [w["id"] for w in snow_warn]
        if kind:
            msg = alerts.build_message(kind, days, changed, snow_warn)
            if args.dry_run:
                print(msg)
            else:
                sent, errors = alerts.dispatch(kind, msg, state)
    state["last_run"] = now_local
    if not args.dry_run:
        _save(STATE, state)

    _summary(latest, kind, sent, errors)
    return latest


def _apply_ims(days, ims):
    """מצמיד לכל יום את תחזית השמ"ט, ואם החזאים צופים שלג – מרים את האחוז לרצפה."""
    if not ims:
        return
    for d in days:
        it = ims.get("days", {}).get(d["date"])
        if not it:
            continue
        sc = it.get("snow_code")
        d["ims"] = {**it, "snow_label": config.IMS_SNOW_CODES.get(sc)}
        floor = config.IMS_SNOW_FLOOR.get(sc)
        if floor and d["probability"] < floor:
            d["probability_models"] = d["probability"]
            d["probability"] = float(floor)
            d["probability_high_neighborhoods"] = max(d.get("probability_high_neighborhoods") or 0, floor)
            d["ims_floor_applied"] = True
            idx, key, label, color = scoring.level_for(d["probability"])
            d.update(level_index=idx, level=key, label=label, color=color)


def _runs_local(runs_raw, tz):
    """ממיר זמני unix לשעון ישראל + מסמן ריצה ישנה (מעל 24 שעות)."""
    out, now = {}, datetime.now(timezone.utc).timestamp()
    for name, r in runs_raw.items():
        def loc(ts):
            return datetime.fromtimestamp(ts, tz).strftime("%Y-%m-%dT%H:%M") if ts else None
        init = datetime.fromtimestamp(r["init"], timezone.utc)
        out[name] = {
            "run": f"{init.strftime('%H')}Z",
            "init_local": loc(r["init"]),
            "available_local": loc(r.get("available")),
            "stale": now - r["init"] > 24 * 3600,
        }
    return out


def _summary(latest, kind, sent, errors):
    lines = [f"## ❄️ סיכוי לשלג בירושלים – {latest['generated_at_local']}", "",
             "| יום | סיכוי | שכונות גבוהות | דרגה | הסכמה | מודלים תומכים | T850 מינ' | משקעים | שלג משוער |",
             "|---|---|---|---|---|---|---|---|---|"]
    for d in latest["days"]:
        lines.append(f"| {d['date']} | **{d['probability']}%** | {d['probability_high_neighborhoods']}% | {d['label']} | "
                     f"{d['agreement']} | {d['models_supporting']} | {d['median_min_t850']}°C | "
                     f"{d['median_precip_mm']} מ\"מ | {d['snow_cm_estimate']} ס\"מ |")
    lines += ["", f"מודלים שהצליחו: {len(latest['models_ok']['deterministic'])} דטרמיניסטיים, "
                  f"{len(latest['models_ok']['ensembles'])} אנסמבלים "
                  f"({latest['models_ok']['ensemble_members_total']} חברים)"]
    if latest["models_failed"]:
        lines.append("נכשלו: " + ", ".join(latest["models_failed"]))
    lines.append(f"התרעה: {kind or 'אין'} {sent or ''} {errors or ''}")
    text = "\n".join(lines)
    print(text)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", help="קובץ JSON עם נתוני מודלים (לבדיקות)")
    ap.add_argument("--test-alert", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--now", help="זמן מקומי לסימולציה YYYY-MM-DDTHH:MM")
    run(ap.parse_args())


if __name__ == "__main__":
    main()
