"""הגדרות המערכת – מיקום, מודלים, משקלות וספי התרעה."""

LOCATION = {
    "name": "ירושלים",
    "latitude": 31.7780,
    "longitude": 35.2170,
    "elevation": 800,          # מטר – מרכז העיר / גבעת רם
    "timezone": "Asia/Jerusalem",
}

# תרחיש "שכונות גבוהות" (גילה, רמות, הר חומה, ארמון הנציב ~850-900 מ')
HIGH_ELEVATION_OFFSET_M = 100

FORECAST_DAYS = 10              # היום + 9 ימים קדימה
LONG_RANGE_FROM_DAY = 6         # מיום זה והלאה – "טווח ארוך", אמינות נמוכה
# חלק מהמודלים לא מגיעים ל-10 ימים (ARPEGE ~4, UKMO/ICON ~7). בימים הרחוקים הם פשוט לא נכללים בשקלול.

HOURLY_VARS = [
    "temperature_2m",
    "relative_humidity_2m",
    "dew_point_2m",
    "precipitation",
    "snowfall",
    "freezing_level_height",
    "temperature_850hPa",
    "temperature_500hPa",
    "wind_speed_10m",
    "wind_direction_10m",
    "cloud_cover",
]

ENSEMBLE_VARS = [
    "temperature_2m",
    "relative_humidity_2m",
    "dew_point_2m",
    "precipitation",
    "snowfall",
    "freezing_level_height",
    "temperature_850hPa",
]

# מודלים דטרמיניסטיים (api.open-meteo.com).  id -> (שם תצוגה, משקל, חלופות id)
DETERMINISTIC_MODELS = {
    "ecmwf_ifs":            ("ECMWF IFS HRES (אירופי)", 1.6, ["ecmwf_ifs025"]),
    "ecmwf_aifs025_single": ("ECMWF AIFS (AI)",         1.1, ["ecmwf_aifs025"]),
    "ukmo_seamless":        ("UKMO (בריטי)",            1.3, ["ukmo_global_deterministic_10km"]),
    "icon_seamless":        ("DWD ICON (גרמני)",        1.1, ["icon_global"]),
    "gfs_seamless":         ("NOAA GFS (אמריקאי)",      1.0, ["gfs_global"]),
    "meteofrance_seamless": ("Météo-France ARPEGE",     1.0, ["meteofrance_arpege_world"]),
    "gem_seamless":         ("ECCC GEM (קנדי)",         0.8, ["gem_global"]),
    "jma_seamless":         ("JMA (יפני)",              0.7, ["jma_gsm"]),
}

# אנסמבלים (ensemble-api.open-meteo.com).  id -> (שם, משקל, חלופות)
ENSEMBLE_MODELS = {
    "ecmwf_ifs025":              ("ECMWF ENS · 51 חברים",   1.6, ["ecmwf_ifs025_ensemble"]),
    "ecmwf_aifs025":             ("ECMWF AIFS ENS",          1.1, ["ecmwf_aifs025_ensemble"]),
    "ukmo_global_ensemble_20km": ("UKMO MOGREPS-G",          1.2, []),
    "icon_seamless":             ("DWD ICON-EPS",            1.0, ["icon_seamless_eps", "icon_global"]),
    "gfs025":                    ("NOAA GEFS · 31 חברים",    1.0, ["ncep_gefs025"]),
    "gem_global":                ("ECCC GEPS",               0.8, ["gem_global_ensemble"]),
}

# שמות התיקיות של כל מודל במטא-דאטה של Open-Meteo (מועד ריצה ועדכון אחרון)
META_DOMAINS = {
    "ecmwf_ifs": ["ecmwf_ifs", "ecmwf_ifs025"],
    "ecmwf_aifs025_single": ["ecmwf_aifs025_single"],
    "ukmo_seamless": ["ukmo_global_deterministic_10km"],
    "icon_seamless": ["dwd_icon", "dwd_icon_global_native"],
    "gfs_seamless": ["ncep_gfs025", "ncep_gfs013"],
    "meteofrance_seamless": ["meteofrance_arpege_world025"],
    "gem_seamless": ["cmc_gem_gdps_15km", "cmc_gem_gdps"],
    "jma_seamless": ["jma_gsm"],
}
META_DOMAINS_ENSEMBLE = {
    "ecmwf_ifs025": ["ecmwf_ifs025_ensemble"],
    "ecmwf_aifs025": ["ecmwf_aifs025_ensemble"],
    "ukmo_global_ensemble_20km": ["ukmo_global_ensemble_20km"],
    "icon_seamless": ["dwd_icon_eps", "dwd_icon_global_eps_native"],
    "gfs025": ["ncep_gefs025", "ncep_gefs05"],
    "gem_global": ["cmc_gem_geps"],
}
META_HOSTS = ["https://api.open-meteo.com", "https://ensemble-api.open-meteo.com"]

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ENSEMBLE_URL = "https://ensemble-api.open-meteo.com/v1/ensemble"

# משקל האנסמבל עולה עם טווח החיזוי (ביום 0 הדטרמיניסטי חזק יותר)
def ensemble_weight(lead_day: int) -> float:
    return min(0.8, 0.4 + 0.08 * lead_day)

# דרגות סיכון (אחוז מינימלי, מפתח, תווית, צבע)
LEVELS = [
    (0,  "none",     "אין סיכוי ממשי",   "#9aa5b1"),
    (5,  "low",      "סיכוי נמוך",        "#5fa8d3"),
    (15, "watch",    "מעקב",              "#3a86ff"),
    (30, "possible", "אפשרי",             "#f4a261"),
    (50, "likely",   "סביר",              "#e76f51"),
    (70, "high",     "סבירות גבוהה",      "#d62828"),
]

# מאיזו דרגה (אינדקס ב-LEVELS) נשלחת התרעה
ALERT_MIN_LEVEL = 2          # "מעקב" ומעלה = 15%
HISTORY_MAX_RUNS = 480       # ~60 יום בריצה כל 3 שעות


# ---------- השירות המטאורולוגי (שמ"ט) ----------
# תחזית העיר הרשמית (כולל קודי שלג) והאזהרות לאזור ירושלים
IMS = {
    "enabled": True,
    "forecast_url": "https://ims.gov.il/he/full_forecast_data/{lid}",
    "warnings_url": "https://ims.gov.il/he/warnings",
    "location_id": 1,        # ירושלים
    "region_id": "118",      # אזור האזהרות של ירושלים
    "page_url": "https://ims.gov.il/he/city/1",
    "ai_page_url": "https://ims.gov.il/he/AIForecast",
}
IMS_SNOW_CODES = {1520: "שלג כבד", 1060: "שלג", 1070: "שלג קל", 1080: "שלג מעורב בגשם"}
# כשהחזאים של השמ"ט צופים שלג – האחוז שלנו לא יירד מתחת לרצפה הזו
IMS_SNOW_FLOOR = {1520: 70, 1060: 60, 1070: 40, 1080: 35}
