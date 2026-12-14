"""חישוב ושקלול: הסתברות יומית לשלג מכל מודל, ואז שקלול כלל המודלים והאנסמבלים."""
from datetime import datetime
from statistics import mean, pstdev

from . import config
from .physics import precip_probability, rh_from_dewpoint, snow_type_probability

LAPSE = 0.0065  # °C למטר


def _v(arr, i):
    try:
        return arr[i]
    except (IndexError, TypeError):
        return None


def score_member(times, data, now_local: str, offset_m: int = 0):
    """מחשב לכל תאריך מדד שלג (0..1) ונתוני עזר, עבור ריצה/חבר אנסמבל אחד."""
    elev = config.LOCATION["elevation"] + offset_m
    hours_by_day: dict[str, list] = {}
    for i, ts in enumerate(times):
        if ts[:13] < now_local[:13] and ts[:10] == now_local[:10]:
            continue  # שעות שכבר עברו היום
        t2 = _v(data.get("temperature_2m"), i)
        if t2 is None:
            continue
        rh = _v(data.get("relative_humidity_2m"), i)
        td = _v(data.get("dew_point_2m"), i)
        if rh is None:
            rh = rh_from_dewpoint(t2, td)
        t2_adj = t2 - LAPSE * offset_m
        t850 = _v(data.get("temperature_850hPa"), i)
        fzl = _v(data.get("freezing_level_height"), i)
        pr = _v(data.get("precipitation"), i) or 0.0
        sf = _v(data.get("snowfall"), i) if offset_m == 0 else None
        p_type, tw = snow_type_probability(t2_adj, rh, None, t850, fzl, sf, elev)
        p_pr = precip_probability(pr)
        hours_by_day.setdefault(ts[:10], []).append({
            "score": p_type * p_pr, "p_type": p_type, "t2": t2_adj, "tw": tw,
            "t850": t850, "pr": pr, "hour": int(ts[11:13]),
            "cloud": _v(data.get("cloud_cover"), i),
        })

    out = {}
    for day, hrs in hours_by_day.items():
        scores = [h["score"] for h in hrs]
        roll = [mean(scores[max(0, k - 2):k + 1]) for k in range(len(scores))] or [0]
        t850s = [h["t850"] for h in hrs if h["t850"] is not None]
        tws = [h["tw"] for h in hrs if h["tw"] is not None]
        out[day] = {
            "score": max(roll),
            "min_t2": min(h["t2"] for h in hrs),
            "max_t2": max(h["t2"] for h in hrs),
            "cloud": _avg([h["cloud"] for h in hrs if h["cloud"] is not None and 7 <= h["hour"] <= 17]
                          or [h["cloud"] for h in hrs if h["cloud"] is not None]),
            "min_tw": min(tws) if tws else None,
            "min_t850": min(t850s) if t850s else None,
            "precip": sum(h["pr"] for h in hrs),
            # הערכת הצטברות: ~0.8 ס"מ שלג לכל מ"מ משקעים בשעות "שלגיות"
            "snow_cm": sum(h["pr"] * 0.8 for h in hrs if h["p_type"] >= 0.5),
            "cold850": bool(t850s) and min(t850s) <= -4.0,
        }
    return out


def _wmean(pairs):
    pairs = [(w, x) for w, x in pairs if x is not None]
    if not pairs:
        return None
    return sum(w * x for w, x in pairs) / sum(w for w, _ in pairs)


def level_for(pct):
    lvl_idx = 0
    for i, (thr, *_r) in enumerate(config.LEVELS):
        if pct >= thr:
            lvl_idx = i
    thr, key, label, color = config.LEVELS[lvl_idx]
    return lvl_idx, key, label, color


def combine(det_raw, ens_raw, now_local: str, offset_m: int = 0):
    """מחזיר רשימת ימים עם הסתברות משוקללת וכל הפירוט."""
    det_scores = {}   # model -> {day: stats}
    for mid, d in det_raw.items():
        det_scores[mid] = score_member(d["times"], d["members"].get(0) or next(iter(d["members"].values())),
                                       now_local, offset_m)
    ens_scores = {}   # model -> {day: {prob, n, cold850_frac, snow_cm}}
    for mid, d in ens_raw.items():
        per_member = [score_member(d["times"], m, now_local, offset_m) for m in d["members"].values()]
        days = sorted({k for pm in per_member for k in pm})
        ens_scores[mid] = {}
        for day in days:
            vals = [pm[day] for pm in per_member if day in pm]
            if not vals:
                continue
            ens_scores[mid][day] = {
                "prob": mean(v["score"] for v in vals),
                "event_frac": sum(v["score"] >= 0.5 for v in vals) / len(vals),
                "cold850_frac": sum(v["cold850"] for v in vals) / len(vals),
                "members": len(vals),
                "snow_cm": mean(v["snow_cm"] for v in vals),
            }

    all_days = sorted({k for s in list(det_scores.values()) + list(ens_scores.values()) for k in s})
    today = now_local[:10]
    result = []
    for day in all_days:
        lead = (datetime.fromisoformat(day) - datetime.fromisoformat(today)).days
        if lead < 0 or lead >= config.FORECAST_DAYS:
            continue
        det_pairs, det_detail = [], {}
        for mid, s in det_scores.items():
            if day in s:
                name, w, _ = config.DETERMINISTIC_MODELS[mid]
                det_pairs.append((w, s[day]["score"]))
                det_detail[name] = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in s[day].items()}
        ens_pairs, cold_pairs, ens_detail = [], [], {}
        for mid, s in ens_scores.items():
            if day in s:
                name, w, _ = config.ENSEMBLE_MODELS[mid]
                ens_pairs.append((w, s[day]["prob"]))
                cold_pairs.append((w, s[day]["cold850_frac"]))
                ens_detail[name] = {k: (round(v, 3) if isinstance(v, float) else v) for k, v in s[day].items()}

        p_det, p_ens = _wmean(det_pairs), _wmean(ens_pairs)
        if p_det is not None and p_ens is not None:
            we = config.ensemble_weight(lead)
            p = we * p_ens + (1 - we) * p_det
        else:
            p = p_det if p_det is not None else (p_ens or 0.0)

        det_vals = [x for _, x in det_pairs]
        spread = pstdev(det_vals) if len(det_vals) > 1 else None
        n_yes = sum(x >= 0.3 for x in det_vals)
        if spread is None:
            agreement = "לא ידוע"
        elif p < 0.05:
            agreement = "הסכמה – אין שלג"
        elif spread < 0.12:
            agreement = "הסכמה גבוהה"
        elif spread < 0.25:
            agreement = "הסכמה בינונית"
        else:
            agreement = "פיזור גדול בין המודלים"

        stats_src = [s[day] for s in det_scores.values() if day in s]
        pct = round(100 * p, 1)
        idx, key, label, color = level_for(pct)
        result.append({
            "date": day,
            "lead_days": lead,
            "long_range": lead >= config.LONG_RANGE_FROM_DAY,
            "models_count": len(det_pairs) + len(ens_pairs),
            "probability": pct,
            "p_deterministic": None if p_det is None else round(100 * p_det, 1),
            "p_ensemble": None if p_ens is None else round(100 * p_ens, 1),
            "cold_air_850_probability": None if not cold_pairs else round(100 * _wmean(cold_pairs), 1),
            "level_index": idx, "level": key, "label": label, "color": color,
            "agreement": agreement,
            "models_supporting": f"{n_yes}/{len(det_vals)}",
            "min_t2": _r(min((s["min_t2"] for s in stats_src), default=None)),
            "median_min_t2": _r(_median([s["min_t2"] for s in stats_src])),
            "median_max_t2": _r(_median([s["max_t2"] for s in stats_src])),
            "cloud_cover": _r(_median([s["cloud"] for s in stats_src if s.get("cloud") is not None]), 0),
            "median_min_t850": _r(_median([s["min_t850"] for s in stats_src if s["min_t850"] is not None])),
            "median_precip_mm": _r(_median([s["precip"] for s in stats_src])),
            "snow_cm_estimate": _r(_median([s["snow_cm"] for s in stats_src])),
            "deterministic": det_detail,
            "ensembles": ens_detail,
        })
    return result


def _avg(xs):
    return sum(xs) / len(xs) if xs else None


def _median(xs):
    xs = sorted(xs)
    if not xs:
        return None
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def _r(x, nd=1):
    return None if x is None else round(x, nd)
