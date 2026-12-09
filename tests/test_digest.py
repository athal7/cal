"""Tests for cal.digest selection, formatting, and digest replacement."""

import json
import sqlite3
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from cal.digest import (
    CORE_DATA_EPOCH,
    DIGEST_PREFIX,
    digest_list,
    digest_title,
    existing_digests,
    format_notes,
    store_events,
    target_calendar,
)


LOCAL_TZ = timezone(timedelta(hours=-8))


def _event(title, start_date, all_day=False):
    return {"title": title, "start_date": start_date, "all_day": all_day}


class TestSelection(unittest.TestCase):
    """Config markers pick the calendar to read and the list to write."""

    def test_target_calendar_uses_family_scheduler_marker(self):
        entries = {"work": {"name": "Work"}, "feeds": {"name": "Family Feeds", "family_scheduler_target": True}}
        self.assertEqual(target_calendar(entries), "Family Feeds")

    def test_target_calendar_absent(self):
        self.assertIsNone(target_calendar({"work": {"name": "Work"}}))

    def test_digest_list_uses_family_digest_marker(self):
        reminders = {"personal": {"name": "Personal", "family_digest_reminders": True},
                     "work": {"name": "Work"}}
        self.assertEqual(digest_list(reminders), "Personal")

    def test_digest_list_absent(self):
        self.assertIsNone(digest_list({"personal": {"name": "Personal"}}))

    def test_digest_list_ignores_non_dict_entries(self):
        self.assertIsNone(digest_list({"personal": "Personal"}))


class TestFormatting(unittest.TestCase):
    """Digest title and note lines."""

    def test_title_spans_seven_days(self):
        start = date(2026, 12, 13)
        self.assertEqual(digest_title(start, start + timedelta(days=6)), "Family events: Dec 13–Dec 19")

    def test_timed_event_shows_time(self):
        notes = format_notes([_event("Story Time", "2026-12-15T18:30:00-08:00")], LOCAL_TZ)
        self.assertEqual(notes, "Tue Dec 15 18:30 — Story Time")

    def test_all_day_event_omits_time(self):
        notes = format_notes([_event("Winter Fair", "2026-12-19T00:00:00-08:00", all_day=True)], LOCAL_TZ)
        self.assertEqual(notes, "Sat Dec 19 — Winter Fair")

    def test_events_sorted_by_start(self):
        events = [
            _event("Later", "2026-12-16T10:00:00-08:00"),
            _event("Earlier", "2026-12-14T10:00:00-08:00"),
        ]
        self.assertEqual(
            format_notes(events, LOCAL_TZ).splitlines(),
            ["Mon Dec 14 10:00 — Earlier", "Wed Dec 16 10:00 — Later"],
        )

    def test_utc_start_converted_to_local(self):
        notes = format_notes([_event("Class", "2026-12-15T02:00:00Z")], LOCAL_TZ)
        self.assertEqual(notes, "Mon Dec 14 18:00 — Class")


class TestStoreFallback(unittest.TestCase):
    """Reading the Calendar SQLite store when ical is denied."""

    def _store(self, directory, items, calendar_title="Family Feeds"):
        path = Path(directory) / "Calendar.sqlitedb"
        con = sqlite3.connect(path)
        con.execute("create table Calendar (ROWID integer primary key, title text)")
        con.execute(
            "create table CalendarItem (calendar_id integer, summary text,"
            " start_date real, all_day integer, hidden integer)"
        )
        con.execute("insert into Calendar values (45, ?)", (calendar_title,))
        con.executemany("insert into CalendarItem values (?, ?, ?, ?, ?)", items)
        con.commit()
        con.close()
        return path

    def _epoch(self, when):
        return (when - CORE_DATA_EPOCH).total_seconds()

    def test_reads_events_in_window(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._store(directory, [
                (45, "Story Time", self._epoch(datetime(2026, 12, 15, 18, 30, tzinfo=LOCAL_TZ)), 0, 0),
            ])
            with patch("cal.digest.STORE", path):
                events = store_events("Family Feeds", date(2026, 12, 13), date(2026, 12, 20), LOCAL_TZ)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["title"], "Story Time")
        self.assertFalse(events[0]["all_day"])
        self.assertEqual(format_notes(events, LOCAL_TZ), "Tue Dec 15 18:30 — Story Time")

    def test_hidden_and_out_of_window_excluded(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._store(directory, [
                (45, "Hidden", self._epoch(datetime(2026, 12, 15, 10, 0, tzinfo=LOCAL_TZ)), 0, 1),
                (45, "Past", self._epoch(datetime(2026, 12, 1, 10, 0, tzinfo=LOCAL_TZ)), 0, 0),
                (45, "Kept", self._epoch(datetime(2026, 12, 15, 10, 0, tzinfo=LOCAL_TZ)), 0, 0),
            ])
            with patch("cal.digest.STORE", path):
                events = store_events("Family Feeds", date(2026, 12, 13), date(2026, 12, 20), LOCAL_TZ)
        self.assertEqual([e["title"] for e in events], ["Kept"])

    def test_unknown_calendar_yields_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._store(directory, [])
            with patch("cal.digest.STORE", path):
                self.assertEqual(store_events("Nope", date(2026, 12, 13), date(2026, 12, 20), LOCAL_TZ), [])

    def test_unreadable_store_logs_and_yields_nothing(self):
        """A LaunchAgent cannot read the store; that must not raise."""
        with tempfile.TemporaryDirectory() as directory:
            path = self._store(directory, [])
            path.chmod(0o000)
            with patch("cal.digest.STORE", path), patch("cal.digest.log") as logger:
                self.assertEqual(store_events("Family Feeds", date(2026, 12, 13), date(2026, 12, 20), LOCAL_TZ), [])
            self.assertIn("No Calendar access", logger.call_args[0][0])
            path.chmod(0o600)

    def test_missing_store_yields_nothing(self):
        with patch("cal.digest.STORE", Path("/nonexistent/Calendar.sqlitedb")):
            self.assertEqual(store_events("Family Feeds", date(2026, 12, 13), date(2026, 12, 20), LOCAL_TZ), [])


class TestExistingDigests(unittest.TestCase):
    """Only prior digests in the target list are replaced."""

    def _run(self, items, list_name="Personal"):
        with patch("cal.digest.remindctl") as remindctl:
            remindctl.return_value.stdout = json.dumps(items)
            return existing_digests(list_name)

    def test_matches_prefix_and_list(self):
        items = [
            {"id": "A", "title": f"{DIGEST_PREFIX} Dec 13–19", "listName": "Personal"},
            {"id": "B", "title": f"{DIGEST_PREFIX} Dec 6–12", "listName": "Personal"},
        ]
        self.assertEqual([i["id"] for i in self._run(items)], ["A", "B"])

    def test_other_list_ignored(self):
        items = [{"id": "A", "title": f"{DIGEST_PREFIX} Dec 13–19", "listName": "Work"}]
        self.assertEqual(self._run(items), [])

    def test_unrelated_reminder_ignored(self):
        items = [{"id": "A", "title": "Buy milk", "listName": "Personal"}]
        self.assertEqual(self._run(items), [])

    def test_unparseable_output_yields_nothing(self):
        with patch("cal.digest.remindctl") as remindctl:
            remindctl.return_value.stdout = "not json"
            self.assertEqual(existing_digests("Personal"), [])


if __name__ == "__main__":
    unittest.main()
