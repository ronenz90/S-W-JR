import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from snow_alert import alerts, config  # noqa: E402
from snow_alert.fetch import parse_members  # noqa: E402
from snow_alert.physics import snow_type_probability, wet_bulb  # noqa: E402


def test_wet_bulb_reasonable():
    assert abs(wet_bulb(20, 50) - 13.7) < 0.5
    assert wet_bulb(2, 100) == wet_bulb(2, 100)
    assert abs(wet_bulb(2, 100) - 2) < 0.4


def test_snow_type():
    cold, _ = snow_type_probability(0.5, 95, None, -5.5, 850, None, 800)
    warm, _ = snow_type_probability(6, 80, None, -1, 1800, None, 800)
    marginal, _ = snow_type_probability(2.0, 90, None, -3, 1100, None, 800)
    assert cold > 0.85 and warm < 0.05 and 0.2 < marginal < 0.8


def test_parse_ensemble_keys():
    hourly = {
        "time": ["a", "b"],
        "temperature_2m": [1, 2],
        "temperature_2m_member01": [3, 4],
        "temperature_850hPa_member01": [-5, -6],
        "precipitation_member12_gfs025": [0.1, 0.2],
        "temperature_2m_ecmwf_ifs": [9, 9],
    }
    times, m = parse_members(hourly, config.ENSEMBLE_VARS)
    assert times == ["a", "b"]
    assert m[1]["temperature_2m"] == [3, 4]
    assert m[1]["temperature_850hPa"] == [-5, -6]
    assert m[12]["precipitation"] == [0.1, 0.2]
    assert m[0]["temperature_2m"] in ([1, 2], [9, 9])


def _day(date, lvl, lead=0):
    return {"date": date, "level_index": lvl, "lead_days": lead, "probability": lvl * 15,
            "label": "x", "agreement": "y", "models_supporting": "1/1", "snow_cm_estimate": 0}


def test_alert_hysteresis():
    s = {}
    k, ch, s = alerts.decide([_day("2026-12-06", 1), _day("2026-12-07", 3)], s)
    assert k == "up" and ch[0]["date"] == "2026-12-07"
    k, ch, s = alerts.decide([_day("2026-12-06", 1), _day("2026-12-07", 3)], s)
    assert k is None                     # אין ספאם כשאין שינוי
    k, ch, s = alerts.decide([_day("2026-12-06", 1), _day("2026-12-07", 4)], s)
    assert k == "up"
    k, ch, s = alerts.decide([_day("2026-12-06", 1), _day("2026-12-07", 2)], s)
    assert k == "down"
    k, ch, s = alerts.decide([_day("2026-12-06", 0), _day("2026-12-07", 1)], s)
    assert k == "clear"


def test_ims_parsing():
    from snow_alert.fetch import parse_ims_forecast, parse_ims_warnings
    raw = {"data": {
        "2026-12-16": {"daily": {"weather_code": "1140", "minimum_temperature": "2", "maximum_temperature": "6"},
                       "hourly": {"03:00": {"weather_code": "1070", "rain_chance": "80", "created": "2026-12-14 10:00:00"},
                                  "06:00": {"weather_code": "1060", "rain_chance": "90", "created": "2026-12-14 10:00:00"}},
                       "country": {"description": "גשם ושלג בהרים"}},
        "2026-12-17": {"daily": {"weather_code": "1250"}, "hourly": {}}}}
    days, desc = parse_ims_forecast(raw)
    assert days["2026-12-16"]["snow_code"] == 1060 and days["2026-12-16"]["min"] == 2
    assert days["2026-12-17"]["snow_code"] is None and desc == "גשם ושלג בהרים"
    w = parse_ims_warnings({"data": {"full_warnings_data": {"2026-12-16": {"r-118": {"5": {
        "alert_id": 5, "full_he": "שלג בהרים", "text": "צפוי שלג בירושלים"}}}}}}, "118")
    assert w and w[0]["snow"]
    aviation = parse_ims_warnings({"data": {"full_warnings_data": {"d": {"r-118": {
        "1": {"alert_id": 1, "full_he": "התקרחות", "text": "x", "groups": [17]},
        "2": {"alert_id": 2, "full_he": "התקרחות מרום טיסה 070", "text": "y"},
        "3": {"alert_id": 3, "full_he": "רוחות חזקות", "text": "z", "groups": ["18", "17"]}}}}}}, "118")
    assert [x["id"] for x in aviation] == ["3"]
