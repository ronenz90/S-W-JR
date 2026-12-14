"""ערוצי התרעה: Telegram, ntfy (פוש לטלפון), Discord, אימייל, ו-GitHub Issue.
כל ערוץ פעיל רק אם הוגדרו לו Secrets מתאימים."""
import json
import os
import smtplib
import urllib.request
from datetime import datetime
from email.mime.text import MIMEText

from . import config

HEB_DAYS = ["שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת", "ראשון"]


def day_name(date_str, lead):
    if lead == 0:
        return "היום"
    if lead == 1:
        return "מחר"
    d = datetime.fromisoformat(date_str)
    return f"יום {HEB_DAYS[d.weekday()]} {d.day}/{d.month}"


def dashboard_url():
    if os.getenv("DASHBOARD_URL"):
        return os.getenv("DASHBOARD_URL")
    repo = os.getenv("GITHUB_REPOSITORY")
    if repo and "/" in repo:
        owner, name = repo.split("/", 1)
        return f"https://{owner.lower()}.github.io/{name}/"
    return ""


# ---------- החלטה מתי להתריע ----------

def decide(days, state):
    """מחזיר (kind, changed_days, new_state). kind ∈ {None,'up','down','clear'}"""
    by_date = dict(state.get("by_date", {}))
    today = days[0]["date"] if days else ""
    by_date = {k: v for k, v in by_date.items() if k >= today}
    ups, downs = [], []
    for d in days:
        prev = by_date.get(d["date"], 0)
        cur = d["level_index"]
        if cur >= config.ALERT_MIN_LEVEL and cur > prev:
            ups.append(d)
            by_date[d["date"]] = cur
        elif prev >= config.ALERT_MIN_LEVEL and cur <= prev - 2:
            downs.append(d)
            by_date[d["date"]] = cur
    active_before = state.get("active", False)
    active_now = any(d["level_index"] >= config.ALERT_MIN_LEVEL for d in days)
    kind = None
    if ups:
        kind = "up"
    elif active_before and not active_now:
        kind = "clear"
    elif downs:
        kind = "down"
    new_state = {**state, "by_date": by_date, "active": active_now}
    return kind, (ups or downs), new_state


def build_message(kind, days, changed, ims_warnings=None):
    head = {
        "up": "❄️ התרעת שלג – ירושלים",
        "down": "🔽 עדכון: הסיכוי לשלג בירושלים ירד",
        "clear": "✅ ביטול: אין עוד סיכוי ממשי לשלג בירושלים",
        "test": "🧪 הודעת בדיקה – מערכת השלג",
        "ims": "⚠️ אזהרת שלג מהשירות המטאורולוגי – אזור ירושלים",
    }[kind]
    lines = [head, ""]
    changed_dates = {d["date"] for d in changed}
    for d in days:
        mark = "👉 " if d["date"] in changed_dates else ""
        extra = ""
        if d.get("snow_cm_estimate"):
            extra = f" | הצטברות משוערת ~{d['snow_cm_estimate']} ס\"מ"
        ims = (d.get("ims") or {}).get("snow_label")
        if ims:
            extra += f" | שמ\"ט: {ims}"
        if d.get("long_range"):
            extra += " | טווח ארוך"
        lines.append(f"{mark}{day_name(d['date'], d['lead_days'])}: {d['probability']:.0f}% – {d['label']}"
                     f" ({d['agreement']}, {d['models_supporting']} מודלים){extra}")
    for w in ims_warnings or []:
        lines += ["", f"⚠️ אזהרת שמ\"ט: {w.get('title') or ''}", (w.get("text") or "")[:600]]
    url = dashboard_url()
    if url:
        lines += ["", f"לוח מלא: {url}"]
    lines += ["", "המערכת אינה תחליף לתחזית השירות המטאורולוגי (ims.gov.il)."]
    return "\n".join(lines)


# ---------- ערוצים ----------

def _post(url, payload, headers=None, raw=False):
    body = payload if raw else json.dumps(payload).encode()
    h = {"Content-Type": "application/json", "User-Agent": "jerusalem-snow-alert"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=body, headers=h, method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode() or "{}") if not raw else r.read()


def send_telegram(text):
    tok, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not (tok and chat):
        return None
    for c in [x.strip() for x in chat.split(",") if x.strip()]:
        _post(f"https://api.telegram.org/bot{tok}/sendMessage",
              {"chat_id": c, "text": text, "disable_web_page_preview": True})
    return "telegram"


def send_ntfy(text, kind):
    topic = os.getenv("NTFY_TOPIC")
    if not topic:
        return None
    server = os.getenv("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
    prio = {"up": "high", "test": "default"}.get(kind, "default")
    req = urllib.request.Request(f"{server}/{topic}", data=text.encode(), method="POST",
                                 headers={"Title": "Jerusalem Snow Alert", "Priority": prio, "Tags": "snowflake"})
    urllib.request.urlopen(req, timeout=30).read()
    return "ntfy"


def send_discord(text):
    url = os.getenv("DISCORD_WEBHOOK_URL")
    if not url:
        return None
    _post(url, {"content": text[:1900]})
    return "discord"


def send_email(text, subject):
    host, to = os.getenv("SMTP_HOST"), os.getenv("ALERT_EMAIL_TO")
    if not (host and to):
        return None
    user, pw = os.getenv("SMTP_USER"), os.getenv("SMTP_PASS")
    msg = MIMEText(text, "plain", "utf-8")
    msg["Subject"], msg["From"], msg["To"] = subject, user or "snow-alert@localhost", to
    with smtplib.SMTP(host, int(os.getenv("SMTP_PORT", "587")), timeout=30) as s:
        s.starttls()
        if user:
            s.login(user, pw)
        s.sendmail(msg["From"], [x.strip() for x in to.split(",")], msg.as_string())
    return "email"


def github_issue(text, kind, state):
    """פותח Issue כשנפתח אירוע, מגיב בעדכונים וסוגר בביטול. צופי הריפו מקבלים מייל אוטומטית."""
    tok, repo = os.getenv("GITHUB_TOKEN"), os.getenv("GITHUB_REPOSITORY")
    if not (tok and repo) or os.getenv("DISABLE_GITHUB_ISSUES") == "1":
        return None
    api = f"https://api.github.com/repos/{repo}"
    h = {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"}
    num = state.get("issue_number")
    if kind in ("up", "ims") and not num:
        title = f"❄️ אירוע שלג אפשרי בירושלים – {datetime.now().strftime('%d/%m/%Y')}"
        res = _post(f"{api}/issues", {"title": title, "body": text, "labels": ["snow-alert"]}, h)
        state["issue_number"] = res.get("number")
    elif num:
        _post(f"{api}/issues/{num}/comments", {"body": text}, h)
        if kind == "clear":
            req = urllib.request.Request(f"{api}/issues/{num}", method="PATCH",
                                         data=json.dumps({"state": "closed"}).encode(),
                                         headers={**h, "Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=30).read()
            state["issue_number"] = None
    return "github-issue"


def dispatch(kind, text, state):
    sent, errors = [], []
    subject = text.splitlines()[0]
    for fn in (lambda: send_telegram(text), lambda: send_ntfy(text, kind),
               lambda: send_discord(text), lambda: send_email(text, subject),
               lambda: github_issue(text, kind, state) if kind != "test" else None):
        try:
            r = fn()
            if r:
                sent.append(r)
        except Exception as e:  # noqa: BLE001
            errors.append(str(e)[:200])
    return sent, errors
