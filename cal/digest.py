"""
family-digest - One weekly reminder summarizing upcoming family events.

Reads the calendar marked family_scheduler_target=true and files a single
reminder listing the next seven days into the list marked
family_digest_reminders=true, replacing the previous digest. Mirrored feed
events stay on the calendar; this is the low-noise view of them.

Requires: ical, remindctl
"""

import json
import sqlite3
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from cal.util import calendar_entries, config_data, ical, local_tz, log, to_local

WINDOW_DAYS = 7
DIGEST_PREFIX = "Family events:"

# Fallback source when ical is TCC-denied (it fails silently under launchd).
STORE = Path.home() / "Library/Group Containers/group.com.apple.calendar/Calendar.sqlitedb"
CORE_DATA_EPOCH = datetime(2001, 1, 1, tzinfo=timezone.utc)

TAG = "family-digest"


def remindctl(*args):
    return subprocess.run(["remindctl", *args], capture_output=True, text=True)


def target_calendar(cal_entries):
    """Name of the calendar family-scheduler writes into."""
    entry = next((v for v in cal_entries.values() if v.get("family_scheduler_target")), None)
    return entry["name"] if entry else None


def digest_list(reminders_config):
    """Name of the reminders list that receives the digest."""
    return next(
        (v["name"] for v in reminders_config.values()
         if isinstance(v, dict) and v.get("family_digest_reminders")),
        None
    )


def store_events(calendar, start, end, tz):
    """Read events from the Calendar SQLite store, read-only.

    ical exits non-zero and yields nothing when Calendar access is denied, so a
    scheduled run can look like an empty week. The store needs no permission.
    """
    if not STORE.exists():
        return []
    start_dt = datetime.combine(start, datetime.min.time(), tzinfo=tz)
    end_dt = datetime.combine(end, datetime.min.time(), tzinfo=tz)
    try:
        con = sqlite3.connect(f"file:{STORE}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        # A LaunchAgent has no Calendar (TCC) permission, so this is the usual
        # outcome there; say so plainly instead of raising a nightly traceback.
        log(f"No Calendar access ({exc}) and ical returned nothing — cannot read {STORE}", TAG)
        return []
    con.row_factory = sqlite3.Row
    try:
        row = con.execute(
            "select ROWID from Calendar where title=? order by ROWID", (calendar,)
        ).fetchone()
        if row is None:
            return []
        rows = con.execute(
            "select summary, start_date, all_day from CalendarItem"
            " where calendar_id=? and hidden=0 and start_date>=? and start_date<?"
            " order by start_date",
            (
                row["ROWID"],
                (start_dt - CORE_DATA_EPOCH).total_seconds(),
                (end_dt - CORE_DATA_EPOCH).total_seconds(),
            ),
        ).fetchall()
    finally:
        con.close()
    return [
        {
            "title": r["summary"] or "",
            "start_date": (CORE_DATA_EPOCH + timedelta(seconds=r["start_date"])).astimezone(tz).isoformat(),
            "all_day": bool(r["all_day"]),
        }
        for r in rows
    ]


def format_notes(events, tz):
    """One line per event: 'Mon Dec 9 18:00 — Title', date only when all-day."""
    lines = []
    for event in sorted(events, key=lambda e: e["start_date"]):
        start = to_local(event["start_date"], tz)
        stamp = start.strftime("%a %b %-d") if event.get("all_day") else start.strftime("%a %b %-d %H:%M")
        lines.append(f"{stamp} — {event.get('title', '').strip()}")
    return "\n".join(lines)


def digest_title(start, end):
    return f"{DIGEST_PREFIX} {start.strftime('%b %-d')}–{end.strftime('%b %-d')}"


def existing_digests(list_name):
    """Prior digests in the target list, so a rerun replaces rather than stacks."""
    result = remindctl("show", "all", "--json")
    try:
        items = json.loads(result.stdout or "[]")
    except json.JSONDecodeError:
        return []
    return [
        item for item in items
        if item.get("listName") == list_name
        and str(item.get("title", "")).startswith(DIGEST_PREFIX)
    ]


def main():
    dry_run = "--dry-run" in sys.argv[2:]

    data = config_data()
    cal_entries = calendar_entries(data.get("calendars", {}))
    calendar = target_calendar(cal_entries)
    if not calendar:
        log("No calendar with family_scheduler_target=true configured, skipping", TAG)
        return

    reminder_list = digest_list(data.get("reminders", {}))
    if not reminder_list:
        log("No reminders list with family_digest_reminders=true configured, skipping", TAG)
        return

    tz = local_tz()
    start = date.today()
    end = start + timedelta(days=WINDOW_DAYS)
    events = ical("list", "-c", calendar, "--from", str(start), "--to", str(end), "-o", "json")
    if not events:
        events = store_events(calendar, start, end, tz)
        if events:
            log(f"ical returned nothing; read {len(events)} event(s) from the Calendar store", TAG)
    if not events:
        log(f"No events in {calendar} for the next {WINDOW_DAYS} days, skipping", TAG)
        return

    title = digest_title(start, end - timedelta(days=1))
    notes = format_notes(events, tz)

    if dry_run:
        log(f"[dry-run] list={reminder_list} title={title}", TAG)
        print(notes, flush=True)
        return

    for old in existing_digests(reminder_list):
        log(f"Replacing previous digest: {old.get('title')}", TAG)
        remindctl("delete", str(old.get("id", "")), "-f", "--no-input")

    log(f"Adding reminder: {title} ({len(events)} event(s))", TAG)
    remindctl("add", title, "--list", reminder_list, "--notes", notes,
              "--due", str(start), "--quiet")
    log(f"Done — filed 1 digest with {len(events)} event(s)", TAG)
