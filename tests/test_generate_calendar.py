import unittest
from datetime import datetime, timezone
from pathlib import Path
import json
from unittest.mock import patch
from io import BytesIO

from generate_calendar import (
    _existing_events,
    collect_live_events,
    event_matches_filters,
    fold_ical_line,
    generate_ics,
    infer_categories,
    fetch_snapshot,
    prepare_events,
)

ROOT = Path(__file__).resolve().parents[1]


class GenerateCalendarTests(unittest.TestCase):
    def setUp(self):
        self.event = {
            "uid": "stable-event@sky-sport-ics",
            "source_id": "stable-event",
            "source_slug": "denver-nuggets-minnesota-diretta-nba",
            "channel": "Sky Sport Basket",
            "channel_number": "205",
            "title": "Denver Nuggets - Minnesota (Diretta)",
            "category": "Sport",
            "start": "2026-12-29T04:30:00+01:00",
            "end": "2026-12-29T07:30:00+01:00",
            "schedule_url": "https://www.superguidatv.it/programmazione-canale/",
        }

    def test_category_filters_use_or_and_exclusion_wins(self):
        self.assertEqual(infer_categories(self.event), {"basket"})
        self.assertTrue(
            event_matches_filters(
                self.event,
                {"include_categories": ["tennis", "basket"], "exclude_categories": []},
            )
        )
        self.assertFalse(
            event_matches_filters(
                self.event,
                {"include_categories": ["basket"], "exclude_categories": ["basket"]},
            )
        )
        football = dict(
            self.event,
            channel="RaiSport",
            title="Inter - Juventus Serie A (Diretta)",
            source_slug="inter-juventus-calcio",
        )
        self.assertFalse(
            event_matches_filters(
                football,
                {"include_categories": [], "exclude_categories": ["calcio"]},
            )
        )

    def test_ics_escapes_text_and_preserves_unchanged_dtstamp(self):
        self.event["title"] = "NBA, playoff; live"
        first_time = datetime(2026, 12, 29, 12, tzinfo=timezone.utc)
        first_calendar = generate_ics([self.event], now=first_time)
        self.assertIn(r"SUMMARY:NBA\, playoff\; live", first_calendar)

        later_time = datetime(2026, 12, 29, 14, tzinfo=timezone.utc)
        unchanged = generate_ics(
            [self.event], existing_calendar=first_calendar, now=later_time
        )
        first_stamp = _existing_events(first_calendar)[self.event["uid"]][1]
        unchanged_stamp = _existing_events(unchanged)[self.event["uid"]][1]
        self.assertEqual(first_stamp, unchanged_stamp)

        updated_event = dict(self.event, start="2026-12-29T05:00:00+01:00")
        updated = generate_ics(
            [updated_event], existing_calendar=first_calendar, now=later_time
        )
        self.assertNotEqual(
            first_stamp, _existing_events(updated)[self.event["uid"]][1]
        )

    def test_generate_ics_removes_events_missing_from_current_palinsesto(self):
        first_calendar = generate_ics(
            [self.event],
            now=datetime(2026, 12, 29, 12, tzinfo=timezone.utc),
        )
        updated_calendar = generate_ics(
            [],
            existing_calendar=first_calendar,
            now=datetime(2026, 12, 30, 12, tzinfo=timezone.utc),
        )
        self.assertEqual(_existing_events(updated_calendar), {})
        self.assertNotIn("BEGIN:VEVENT", updated_calendar)

    def test_ical_lines_fold_at_utf8_octet_limit(self):
        line = fold_ical_line("SUMMARY:" + "è" * 50)
        self.assertTrue(all(len(part.encode("utf-8")) <= 75 for part in line.split("\r\n")))
        self.assertEqual(
            "".join(part[1:] if index else part for index, part in enumerate(line.split("\r\n"))),
            "SUMMARY:" + "è" * 50,
        )

    def test_calendar_has_utc_times_and_stable_uid(self):
        calendar = generate_ics(
            [self.event],
            now=datetime(2026, 12, 29, 12, tzinfo=timezone.utc),
        )
        self.assertIn("UID:stable-event@sky-sport-ics", calendar)
        self.assertIn("DTSTART:20261229T033000Z", calendar)
        self.assertIn("DTEND:20261229T063000Z", calendar)
        self.assertIn("X-WR-CALNAME:Sport in TV", calendar)
        self.assertIn("X-WR-TIMEZONE:Europe/Rome", calendar)

    def test_prepare_events_filters_by_date_and_assigns_stable_uid(self):
        today = datetime(2026, 12, 29).date()
        prepared = prepare_events(
            [self.event],
            {"include_categories": ["basket"], "exclude_categories": ["calcio"]},
            today,
        )
        self.assertEqual(len(prepared), 1)
        first_uid = prepared[0]["uid"]
        second_uid = prepare_events(
            [dict(self.event)],
            {"include_categories": ["basket"], "exclude_categories": ["calcio"]},
            today,
        )[0]["uid"]
        self.assertEqual(first_uid, second_uid)

    def test_collects_deduplicated_live_events_from_available_days(self):
        with (ROOT / "superguidatv_canaleBasket.json").open(
            encoding="utf-8"
        ) as source:
            schedule_snapshot = json.load(source)
        requested_urls = []

        def fetch(url):
            requested_urls.append(url)
            return schedule_snapshot

        with patch(
            "generate_calendar.parse_channels",
            return_value=[
                {
                    "name": "Sky Sport Basket",
                    "channel_id": "40",
                    "schedule_url": (
                        "https://www.superguidatv.it/programmazione-canale/"
                        "oggi/guida-programmi-tv-sky-sport-basket/sky-sport/40/"
                    ),
                }
            ],
        ):
            events = collect_live_events(
                {"include_categories": ["basket"], "exclude_categories": ["calcio"]},
                now=datetime(2026, 12, 29, 12, tzinfo=timezone.utc),
                fetch=fetch,
                delay=0,
            )

        self.assertEqual(len(events), 5)
        self.assertEqual(len({event["uid"] for event in events}), len(events))
        self.assertEqual(len(requested_urls), 4)
        self.assertIn("/domani/", requested_urls[2])
        self.assertIn("/dopodomani/", requested_urls[3])

    def test_fetches_today_tomorrow_and_day_after_for_every_listed_channel(self):
        with (ROOT / "superguidatv_canale.json").open(
            encoding="utf-8"
        ) as source:
            index_snapshot = json.load(source)
        with (ROOT / "filters.json").open(encoding="utf-8") as source:
            config = json.load(source)
        self.assertEqual(
            config["exclude_channels"],
            [
                "Bike",
                "Milan TV",
                "Lazio Style Channel",
                *(f"Sky Sport {channel}" for channel in range(251, 262)),
            ],
        )
        from parse_superguidatv import parse_channels

        channels = parse_channels(index_snapshot)
        requested_urls = []

        def fetch(url):
            requested_urls.append(url)
            return index_snapshot if url.endswith("/canali/sky-sport/") else {}

        with (
            patch("generate_calendar.parse_schedule", return_value=[]),
            patch("generate_calendar.time.sleep"),
        ):
            events = collect_live_events(
                config,
                now=datetime(2026, 12, 29, 12, tzinfo=timezone.utc),
                fetch=fetch,
                delay=0,
            )

        schedule_urls = requested_urls[1:]
        self.assertEqual(len(channels), 35)
        self.assertEqual(len(schedule_urls), 21 * 3)
        self.assertEqual(events, [])
        excluded = {name.casefold() for name in config["exclude_channels"]}
        for channel in channels:
            channel_urls = [
                url for url in schedule_urls if f"/{channel['channel_id']}/" in url
            ]
            if channel["name"].casefold() in excluded:
                self.assertEqual(channel_urls, [])
                continue
            self.assertEqual(len(channel_urls), 3)
            self.assertEqual(
                [url.split("/programmazione-canale/")[1].split("/")[0]
                 for url in channel_urls],
                ["oggi", "domani", "dopodomani"],
            )

    def test_collect_drops_events_after_their_scheduled_date(self):
        stale_event = dict(
            self.event,
            start="2026-12-29T04:30:00+01:00",
            end="2026-12-29T07:30:00+01:00",
        )
        channels = [
            {
                "name": "Sky Sport Basket",
                "channel_id": "40",
                "schedule_url": (
                    "https://www.superguidatv.it/programmazione-canale/"
                    "oggi/guide/sky-sport/40/"
                ),
            }
        ]
        with (
            patch("generate_calendar.parse_channels", return_value=channels),
            patch("generate_calendar.parse_schedule", return_value=[stale_event]),
        ):
            events = collect_live_events(
                {"include_categories": [], "exclude_categories": []},
                now=datetime(2026, 12, 30, 1, tzinfo=timezone.utc),
                fetch=lambda _url: {},
                delay=0,
            )
        self.assertEqual(events, [])

    def test_skips_failed_schedule_pages_when_other_pages_are_readable(self):
        channels = [
            {
                "name": "Sky Sport Basket",
                "channel_id": "40",
                "schedule_url": (
                    "https://www.superguidatv.it/programmazione-canale/"
                    "oggi/guida-programmi-tv-sky-sport-basket/sky-sport/40/"
                ),
            }
        ]
        with (
            patch("generate_calendar.parse_channels", return_value=channels),
            patch(
                "generate_calendar.parse_schedule",
                side_effect=[
                    ValueError("empty/unavailable page"),
                    [self.event],
                    RuntimeError("request timed out"),
                ],
            ),
            patch("generate_calendar.time.sleep"),
        ):
            events = collect_live_events(
                {"include_categories": [], "exclude_categories": []},
                now=datetime(2026, 12, 29, 12, tzinfo=timezone.utc),
                fetch=lambda _url: {},
                delay=0,
            )
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["title"], self.event["title"])

    def test_fails_when_no_schedule_page_can_be_read(self):
        channels = [
            {
                "name": "Sky Sport Basket",
                "channel_id": "40",
                "schedule_url": (
                    "https://www.superguidatv.it/programmazione-canale/"
                    "oggi/guida-programmi-tv-sky-sport-basket/sky-sport/40/"
                ),
            }
        ]
        with (
            patch("generate_calendar.parse_channels", return_value=channels),
            patch("generate_calendar.time.sleep"),
        ):
            def fail_schedule_fetch(url):
                if url.endswith("/canali/sky-sport/"):
                    return {}
                raise RuntimeError("request failed")

            with self.assertRaisesRegex(RuntimeError, "keeping the existing"):
                collect_live_events(
                    {"include_categories": [], "exclude_categories": []},
                    now=datetime(2026, 12, 29, 12, tzinfo=timezone.utc),
                    fetch=fail_schedule_fetch,
                    delay=0,
                )

    def test_fetch_snapshot_runs_javascript_on_rendered_page(self):
        class Response:
            ok = True
            status = 200

        class Locator:
            def wait_for(self, **_kwargs):
                return None

            @property
            def first(self):
                return self

        class Page:
            def __init__(self):
                self.goto_url = None
                self.evaluated_script = None

            def goto(self, url, **kwargs):
                self.goto_url = (url, kwargs)
                return Response()

            def locator(self, selector):
                self.selector = selector
                return Locator()

            def evaluate(self, script):
                self.evaluated_script = script
                return {
                    "url": "https://www.superguidatv.it/example/",
                    "titoloPagina": "Rendered test page",
                    "htmlPulito": "<section>rendered</section>",
                }

        page = Page()
        snapshot = fetch_snapshot("https://www.superguidatv.it/example/", page)
        self.assertEqual(snapshot["titoloPagina"], "Rendered test page")
        self.assertEqual(snapshot["htmlPulito"], "<section>rendered</section>")
        self.assertEqual(page.goto_url[0], "https://www.superguidatv.it/example/")
        self.assertEqual(page.selector, "h1")
        self.assertIn("document.querySelector('main')", page.evaluated_script)

    def test_snapshot_mode_produces_a_calendar_file(self):
        import subprocess
        import sys
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "first.ics"
            result = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "generate_calendar.py"),
                    "--snapshot",
                    str(ROOT / "superguidatv_canaleBasket.json"),
                    "--output",
                    str(output),
                ],
                cwd=ROOT,
                text=True,
                capture_output=True,
                check=True,
            )
            calendar = output.read_text(encoding="utf-8")

        self.assertIn("Generated 5 live events", result.stdout)
        self.assertIn("BEGIN:VCALENDAR", calendar)
        self.assertIn("BEGIN:VEVENT", calendar)
        self.assertIn("END:VCALENDAR", calendar)

    def test_default_output_is_in_google_calendar_folder(self):
        from generate_calendar import main
        import tempfile

        import os

        original_directory = Path.cwd()
        with tempfile.TemporaryDirectory() as tmp:
            try:
                os.chdir(tmp)
                Path("filters.json").write_text(
                    '{"include_categories":[],"exclude_categories":["calcio"]}',
                    encoding="utf-8",
                )
                with patch(
                    "sys.argv",
                    [
                        "generate_calendar.py",
                        "--snapshot",
                        str(ROOT / "superguidatv_canaleBasket.json"),
                    ],
                ):
                    main()
                output = Path("calendar/sky-sport.ics")
                self.assertTrue(output.exists())
                self.assertIn(
                    "BEGIN:VCALENDAR", output.read_text(encoding="utf-8")
                )
            finally:
                os.chdir(original_directory)

if __name__ == "__main__":
    unittest.main()
