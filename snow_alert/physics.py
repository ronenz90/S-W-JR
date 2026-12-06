"""פיזיקה של סוג משקעים: האם המשקעים בירושלים ייפלו כשלג.

הקריטריונים המקובלים לשלג בירושלים (~800 מ'):
  * טמפ' רטובה (wet-bulb) בגובה הקרקע  ≤ ~0.5-1°C
  * טמפ' במפלס 850 הקטו-פסקל (~1500 מ')  ≤ ‎-3 עד ‎-5°C
  * גובה האפס (freezing level) עד ~250 מ' מעל העיר
  * בנוסף נדרשים משקעים – בדרך כלל באפיק קר עם אוויר פולארי וזרימה מערבית/צפון-מערבית.
"""
import math


def logistic(x: float) -> float:
    if x > 40:
        return 1.0
    if x < -40:
        return 0.0
    return 1.0 / (1.0 + math.exp(-x))


def rh_from_dewpoint(t, td):
    if t is None or td is None:
        return None
    a, b = 17.625, 243.04
    return max(1.0, min(100.0, 100 * math.exp(a * td / (b + td)) / math.exp(a * t / (b + t))))


def wet_bulb(t, rh):
    """Stull (2011) – מדויק בטווח ‎±0.3°C בתנאים רלוונטיים."""
    if t is None or rh is None:
        return None
    rh = max(5.0, min(100.0, rh))
    return (t * math.atan(0.151977 * math.sqrt(rh + 8.313659))
            + math.atan(t + rh) - math.atan(rh - 1.676331)
            + 0.00391838 * rh ** 1.5 * math.atan(0.023101 * rh) - 4.686035)


def snow_type_probability(t2, rh, td, t850, fzl, snowfall, elevation):
    """הסתברות שמשקעים (אם ירדו) יהיו שלג/שלג מעורב. מחזיר (p, tw)."""
    if rh is None:
        rh = rh_from_dewpoint(t2, td)
    tw = wet_bulb(t2, rh) if rh is not None else t2
    parts = []  # (weight, prob)
    if tw is not None:
        parts.append((0.5, logistic((0.9 - tw) / 0.35)))
    if t850 is not None:
        parts.append((0.3, logistic((-3.0 - t850) / 0.9)))
    if fzl is not None:
        parts.append((0.2, logistic((elevation + 250 - fzl) / 120)))
    if not parts:
        return 0.0, tw
    p = sum(w * x for w, x in parts) / sum(w for w, _ in parts)
    # בלם פיזיקלי: אם הקרקע חמה מדי – אין שלג, גם אם למעלה קר
    if tw is not None and tw > 2.5:
        p = min(p, 0.03)
    # המודל עצמו מוריד שלג – מחזק
    if snowfall is not None and snowfall >= 0.1:
        p = max(p, 0.7)
    return p, tw


def precip_probability(precip_mm):
    """כמה 'ממשיים' המשקעים בשעה זו (0.5 מ"מ/שעה ≈ 63%)."""
    if not precip_mm or precip_mm <= 0.05:
        return 0.0
    return 1.0 - math.exp(-precip_mm / 0.5)
