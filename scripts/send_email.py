#!/usr/bin/env python3
"""Send health briefing email via Gmail SMTP.

Requires GMAIL_APP_PASSWORD in .env.local.
Generate one at: https://myaccount.google.com/apppasswords

Usage:
  python scripts/send_email.py --date 2026-05-25
  python scripts/send_email.py  # sends latest briefing
"""
from __future__ import annotations
import argparse
import os
import smtplib
import sqlite3
import sys
from datetime import datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "health.db"
GMAIL_USER = os.environ.get("GMAIL_USER", "")
SENT_LOG = ROOT / "logs" / ".emails_sent"


def _already_sent(date: str) -> bool:
    """Check if an email was already sent for this briefing date."""
    if not SENT_LOG.exists():
        return False
    return date in SENT_LOG.read_text().splitlines()


def _mark_sent(date: str):
    """Record that an email was sent for this date."""
    SENT_LOG.parent.mkdir(parents=True, exist_ok=True)
    sent = set(SENT_LOG.read_text().splitlines()) if SENT_LOG.exists() else set()
    sent.add(date)
    SENT_LOG.write_text("\n".join(sorted(sent)) + "\n")


def _load_env():
    env_file = ROOT / ".env.local"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def get_briefing(date: str | None = None) -> dict | None:
    conn = sqlite3.connect(str(DB))
    conn.row_factory = sqlite3.Row
    if date:
        row = conn.execute("SELECT * FROM briefings WHERE date = ?", (date,)).fetchone()
    else:
        row = conn.execute("SELECT * FROM briefings ORDER BY date DESC LIMIT 1").fetchone()
    conn.close()
    return dict(row) if row else None


def get_recovery_summary(briefing_date: str) -> dict:
    """Get recovery metrics for the email header cards.

    briefing_date is the morning you read it (today).
    Recovery and sleep are both from today (measured upon waking).
    """
    conn = sqlite3.connect(str(DB))
    conn.row_factory = sqlite3.Row
    # Recovery is measured this morning — stored under briefing_date
    recovery = conn.execute("SELECT score, hrv_ms, rhr_bpm FROM recovery WHERE date = ?", (briefing_date,)).fetchone()
    # Sleep from last night — Whoop typically stores under briefing_date
    sleep = conn.execute("SELECT total_ms, awake_ms FROM sleep WHERE is_nap = 0 AND date = ?", (briefing_date,)).fetchone()
    if not sleep:
        analysis_date = (datetime.strptime(briefing_date, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
        sleep = conn.execute("SELECT total_ms, awake_ms FROM sleep WHERE is_nap = 0 AND date = ?", (analysis_date,)).fetchone()
    conn.close()

    result = {"score": None, "hrv": None, "rhr": None, "sleep_hours": None}
    if recovery:
        result["score"] = recovery["score"]
        result["hrv"] = round(recovery["hrv_ms"]) if recovery["hrv_ms"] else None
        result["rhr"] = round(recovery["rhr_bpm"]) if recovery["rhr_bpm"] else None
    if sleep and sleep["total_ms"]:
        awake = sleep["awake_ms"] or 0
        result["sleep_hours"] = round((sleep["total_ms"] - awake) / 3600000, 1)
    return result


def _apply_bold(text: str) -> str:
    """Replace **text** with <strong> tags."""
    while "**" in text:
        text = text.replace("**", "<strong>", 1).replace("**", "</strong>", 1)
    return text


def md_to_html(md: str) -> str:
    """Convert markdown briefing to clean newsletter-style HTML (light theme)."""
    lines = md.split("\n")
    html_parts: list[str] = []
    in_list = False
    section_open = False

    for line in lines:
        stripped = line.strip()

        # Skip the "# Morning Briefing" title line — handled by the email header
        if stripped.startswith("# "):
            continue

        if stripped.startswith("## "):
            if in_list:
                html_parts.append("</ul>")
                in_list = False
            if section_open:
                html_parts.append("</div>")
            heading = stripped[3:]
            section_open = True
            html_parts.append(
                f'<div style="padding:24px 0 8px;">'
                f'<h2 style="font-size:20px;font-weight:700;color:#1a1a2e;margin:0 0 14px;'
                f'padding-bottom:8px;border-bottom:2px solid #1e3a5f;">{heading}</h2>'
            )
        elif stripped.startswith("---"):
            if in_list:
                html_parts.append("</ul>")
                in_list = False
            if section_open:
                html_parts.append("</div>")
                section_open = False
        elif stripped.startswith("- ") or stripped.startswith("* "):
            if not in_list:
                html_parts.append(
                    '<ul style="font-size:16px;line-height:1.8;color:#333;'
                    'padding-left:20px;margin:8px 0;">'
                )
                in_list = True
            content = _apply_bold(stripped[2:])
            html_parts.append(f'<li style="margin-bottom:6px;">{content}</li>')
        elif stripped:
            if in_list:
                html_parts.append("</ul>")
                in_list = False
            content = _apply_bold(stripped)
            # Numbered items get a subtle callout card
            if len(stripped) > 2 and stripped[0].isdigit() and stripped[1] == ".":
                html_parts.append(
                    f'<div style="background:#f0f4f8;border-left:3px solid #1e3a5f;'
                    f'border-radius:4px;padding:14px 18px;margin:12px 0;'
                    f'font-size:16px;line-height:1.7;color:#333;">{content}</div>'
                )
            else:
                html_parts.append(
                    f'<p style="font-size:16px;line-height:1.7;color:#333;margin:10px 0;">'
                    f'{content}</p>'
                )

    if in_list:
        html_parts.append("</ul>")
    if section_open:
        html_parts.append("</div>")

    return "\n".join(html_parts)


def recovery_color(score: int | None) -> str:
    if score is None:
        return "#999"
    if score >= 67:
        return "#16a34a"
    if score >= 34:
        return "#d97706"
    return "#dc2626"


def _metric_card(label: str, value: str, unit: str, color: str = "#1a1a2e") -> str:
    """Build one metric card for the header row."""
    return (
        f'<td style="background:#f8f8fc;border:1px solid #e8e8f0;border-radius:8px;'
        f'padding:16px 12px;text-align:center;width:25%;">'
        f'<div style="font-size:12px;font-weight:600;letter-spacing:0.06em;'
        f'text-transform:uppercase;color:#888;margin-bottom:6px;">{label}</div>'
        f'<div style="font-size:30px;font-weight:700;color:{color};line-height:1;">{value}'
        f'<span style="font-size:13px;font-weight:400;color:#888;margin-left:2px;">'
        f'{unit}</span></div></td>'
    )


def build_email(briefing: dict, summary: dict) -> MIMEMultipart:
    date = briefing["date"]
    score = summary.get("score")
    color = recovery_color(score)

    # Short display without year: "5/26"
    d = datetime.strptime(date, "%Y-%m-%d")
    short_date = f"{d.month}/{d.day}"
    # Day of week
    day_name = d.strftime("%A")
    subject = f"Whoop Briefing - {short_date}"

    # Build metric cards row
    cards = []
    if score is not None:
        cards.append(_metric_card("Recovery", str(score), "%", color))
    if summary.get("hrv"):
        cards.append(_metric_card("HRV", str(summary["hrv"]), "ms"))
    if summary.get("rhr"):
        cards.append(_metric_card("RHR", str(summary["rhr"]), "bpm"))
    if summary.get("sleep_hours"):
        cards.append(_metric_card("Sleep", str(summary["sleep_hours"]), "h"))

    metrics_row = ""
    if cards:
        metrics_row = (
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="8" '
            'style="margin:0;"><tr>' + "".join(cards) + "</tr></table>"
        )

    body_html = md_to_html(briefing["content"])

    html = f"""\
<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"></head>
<body style="margin:0;padding:0;background:#f0f0f5;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif;">
<div style="max-width:600px;margin:0 auto;background:#ffffff;border-radius:0;overflow:hidden;">

<!-- Header -->
<div style="background:#0f1b2d;padding:28px 32px;">
  <div style="font-size:13px;font-weight:600;letter-spacing:0.1em;text-transform:uppercase;color:rgba(255,255,255,0.7);margin-bottom:2px;">Whoop Briefing</div>
  <div style="font-size:26px;font-weight:700;color:#ffffff;">{day_name}, {short_date}</div>
</div>

<!-- Metrics -->
<div style="padding:20px 24px 12px;">
{metrics_row}
</div>

<!-- Divider -->
<div style="padding:0 32px;"><div style="border-top:1px solid #e8e8f0;"></div></div>

<!-- Body -->
<div style="padding:0 32px 32px;">
{body_html}
</div>

<!-- Footer -->
<div style="background:#f8f8fc;padding:18px 32px;text-align:center;border-top:1px solid #e8e8f0;">
  <div style="font-size:12px;color:#999;line-height:1.5;">
    <a href="http://whoop.local" style="color:#1e3a5f;text-decoration:none;font-weight:600;">whoop.local</a>
  </div>
</div>

</div>
</body>
</html>"""

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = GMAIL_USER
    msg["To"] = GMAIL_USER
    msg.attach(MIMEText(briefing["content"], "plain"))
    msg.attach(MIMEText(html, "html"))
    return msg


def send_email(briefing: dict, summary: dict) -> bool:
    """Send the daily briefing. Returns True only if delivery succeeded.

    A network/SMTP failure returns False (so the caller does NOT mark the date as
    sent and the 15-min pipeline retries next cycle). Only a genuine config error
    (missing password) exits non-zero. This prevents an offline morning from
    silently flagging a brief as 'sent' when it never reached the inbox.
    """
    _load_env()
    app_password = os.environ.get("GMAIL_APP_PASSWORD")
    if not app_password:
        print("Error: GMAIL_APP_PASSWORD not set in .env.local", file=sys.stderr)
        print("Generate one at: https://myaccount.google.com/apppasswords", file=sys.stderr)
        sys.exit(1)

    msg = build_email(briefing, summary)

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as server:
            server.login(GMAIL_USER, app_password)
            server.send_message(msg)
    except (smtplib.SMTPException, OSError) as e:
        print(f"Briefing email FAILED for {briefing['date']}: {e}", file=sys.stderr)
        return False

    print(f"Briefing email sent for {briefing['date']}", file=sys.stderr)
    return True


def get_weekly_review(week_start: str | None = None) -> dict | None:
    conn = sqlite3.connect(str(DB))
    conn.row_factory = sqlite3.Row
    if week_start:
        row = conn.execute("SELECT * FROM weekly_reviews WHERE week_start = ?", (week_start,)).fetchone()
    else:
        row = conn.execute("SELECT * FROM weekly_reviews ORDER BY week_start DESC LIMIT 1").fetchone()
    conn.close()
    return dict(row) if row else None


MARATHON_PLAN = Path(__file__).resolve().parent / "marathon_plan.json"


def marathon_plan_block(week_end: str) -> tuple[str, str]:
    """Remaining marathon plan as (html, plain text), rendered from marathon_plan.json.

    Deterministic, no model involved. The review covers the week ending `week_end`,
    so the plan shows every week that ends after it: the week now starting, then the
    rest. Returns ("", "") once the race week has passed or the file is missing.
    """
    import json
    try:
        plan = json.loads(MARATHON_PLAN.read_text())
    except (OSError, ValueError):
        return "", ""
    weeks = [w for w in plan.get("weeks", []) if w["end"] > week_end]
    if not weeks:
        return "", ""

    def span(w):
        s = datetime.strptime(w["start"], "%Y-%m-%d")
        e = datetime.strptime(w["end"], "%Y-%m-%d")
        return f"{s.month}/{s.day} - {e.month}/{e.day}"

    race = datetime.strptime(plan["race_date"], "%Y-%m-%d")
    days_out = (race - datetime.strptime(week_end, "%Y-%m-%d")).days - 1
    title = f"{plan['race']}: {days_out} days out"

    rows, text = [], [f"MARATHON PLAN ({title})"]
    for i, w in enumerate(weeks):
        this = i == 0
        bg = "#fff8e6" if this else "#ffffff"
        label = "THIS WEEK" if this else f"Week {w['n']}"
        rows.append(f"""
<tr style="background:{bg};">
  <td style="padding:10px 12px;border-top:1px solid #e8e8f0;vertical-align:top;white-space:nowrap;">
    <div style="font-size:11px;font-weight:700;letter-spacing:0.06em;color:{'#b45309' if this else '#888'};">{label}</div>
    <div style="font-size:13px;color:#0f1b2d;">{span(w)}</div>
  </td>
  <td style="padding:10px 12px;border-top:1px solid #e8e8f0;vertical-align:top;">
    <div style="font-size:{'17' if this else '15'}px;font-weight:700;color:#0f1b2d;">Long run: {w['long']}</div>
    <div style="font-size:13px;color:#444;line-height:1.5;">{w['z2']} &middot; {w['quality']}</div>
    <div style="font-size:12px;color:#777;line-height:1.5;margin-top:3px;">{w['notes']}</div>
  </td>
</tr>""")
        text.append(f"{label} ({span(w)}): long run {w['long']} | {w['z2']} | {w['quality']} | {w['notes']}")

    standing = "".join(f"<li>{n}</li>" for n in plan.get("standing_notes", []))
    text.extend(f"- {n}" for n in plan.get("standing_notes", []))
    html = f"""
<div style="margin:16px 32px;border:1px solid #e8e8f0;border-radius:6px;overflow:hidden;">
  <div style="background:#1e3a5f;padding:10px 14px;font-size:11px;font-weight:600;letter-spacing:0.08em;text-transform:uppercase;color:#ffffff;">Marathon plan &middot; {title}</div>
  <table style="width:100%;border-collapse:collapse;">{''.join(rows)}</table>
  <ul style="margin:0;padding:10px 14px 12px 30px;border-top:1px solid #e8e8f0;font-size:12px;color:#666;line-height:1.6;">{standing}</ul>
</div>"""
    return html, "\n".join(text)


def build_weekly_email(review: dict) -> MIMEMultipart:
    monday = datetime.strptime(review["week_start"], "%Y-%m-%d")
    sunday = datetime.strptime(review["week_end"], "%Y-%m-%d")
    plan_html, plan_text = marathon_plan_block(review["week_end"])
    range_str = f"{monday.month}/{monday.day} - {sunday.month}/{sunday.day}"
    subject = f"Weekly Review - {range_str}"

    body_html = md_to_html(review["content"])

    # Focus callout
    focus_html = ""
    if review.get("next_week_focus"):
        focus_html = f"""
<div style="margin:16px 32px;padding:16px 20px;background:#f0f4f8;border-left:4px solid #1e3a5f;border-radius:4px;">
  <div style="font-size:11px;font-weight:600;letter-spacing:0.08em;text-transform:uppercase;color:#1e3a5f;margin-bottom:6px;">Next Week's Focus</div>
  <div style="font-size:15px;color:#0f1b2d;line-height:1.5;">{_apply_bold(review['next_week_focus'])}</div>
</div>"""

    html = f"""\
<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"></head>
<body style="margin:0;padding:0;background:#f0f0f5;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif;">
<div style="max-width:600px;margin:0 auto;background:#ffffff;overflow:hidden;">

<!-- Header -->
<div style="background:#0f1b2d;padding:28px 32px;">
  <div style="font-size:13px;font-weight:600;letter-spacing:0.1em;text-transform:uppercase;color:rgba(255,255,255,0.7);margin-bottom:2px;">Weekly Review</div>
  <div style="font-size:26px;font-weight:700;color:#ffffff;">{range_str}</div>
</div>
{focus_html}
{plan_html}
<!-- Body -->
<div style="padding:8px 32px 32px;">
{body_html}
</div>

<!-- Footer -->
<div style="background:#f8f8fc;padding:18px 32px;text-align:center;border-top:1px solid #e8e8f0;">
  <div style="font-size:12px;color:#999;line-height:1.5;">
    <a href="http://health.local" style="color:#1e3a5f;text-decoration:none;font-weight:600;">health.local</a>
  </div>
</div>

</div>
</body>
</html>"""

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = GMAIL_USER
    msg["To"] = GMAIL_USER
    plain = (plan_text + "\n\n" if plan_text else "") + review["content"]
    msg.attach(MIMEText(plain, "plain"))
    msg.attach(MIMEText(html, "html"))
    return msg


def send_weekly_email(review: dict) -> bool:
    """Send the weekly review. Returns True only if delivery succeeded (see send_email)."""
    _load_env()
    app_password = os.environ.get("GMAIL_APP_PASSWORD")
    if not app_password:
        print("Error: GMAIL_APP_PASSWORD not set in .env.local", file=sys.stderr)
        sys.exit(1)

    msg = build_weekly_email(review)
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as server:
            server.login(GMAIL_USER, app_password)
            server.send_message(msg)
    except (smtplib.SMTPException, OSError) as e:
        print(f"Weekly review email FAILED for {review['week_start']}: {e}", file=sys.stderr)
        return False

    print(f"Weekly review email sent for {review['week_start']}", file=sys.stderr)
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", help="Date of briefing to send")
    parser.add_argument("--force", action="store_true", help="Send even if already sent")
    parser.add_argument("--weekly", action="store_true", help="Send the weekly review instead of daily briefing")
    parser.add_argument("--week-start", help="Monday of the weekly review to send (with --weekly)")
    args = parser.parse_args()

    _load_env()

    if args.weekly:
        review = get_weekly_review(args.week_start)
        if not review:
            print("No weekly review found", file=sys.stderr)
            sys.exit(1)
        sent_key = f"weekly-{review['week_start']}"
        if _already_sent(sent_key) and not args.force:
            print(f"Weekly review already sent for {review['week_start']}. Use --force to resend.", file=sys.stderr)
            return
        # Mark as sent ONLY after a confirmed delivery — never before.
        if send_weekly_email(review):
            _mark_sent(sent_key)
        else:
            sys.exit(1)
        return

    briefing = get_briefing(args.date)
    if not briefing:
        print("No briefing found", file=sys.stderr)
        sys.exit(1)

    if _already_sent(briefing["date"]) and not args.force:
        print(f"Email already sent for {briefing['date']}. Use --force to resend.", file=sys.stderr)
        return

    summary = get_recovery_summary(briefing["date"])
    # Mark as sent ONLY after a confirmed delivery — never before. On failure,
    # exit non-zero so the pipeline logs a warning and the 15-min cycle retries.
    if send_email(briefing, summary):
        _mark_sent(briefing["date"])
    else:
        sys.exit(1)


if __name__ == "__main__":
    main()
