import unittest
from datetime import datetime, timezone
from pathlib import Path
import json
from email.message import EmailMessage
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
from send_failure_email import send_failure_email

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
                {"include_categories": [], "exclude_categories": []},
                now=datetime(2026, 12, 29, 12, tzinfo=timezone.utc),
                fetch=fetch,
                delay=0,
            )

        schedule_urls = requested_urls[1:]
        self.assertEqual(len(channels), 35)
        self.assertEqual(len(schedule_urls), 35 * 3)
        self.assertEqual(events, [])
        for channel in channels:
            channel_urls = [
                url for url in schedule_urls if f"/{channel['channel_id']}/" in url
            ]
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

    def test_fetch_accepts_plain_html_and_json_snapshots(self):
        html_response = type("Response", (), {
            "__enter__": lambda self: self,
            "__exit__": lambda self, *_args: None,
            "read": lambda self: b"<h1>schedule</h1>",
        })()
        json_response = type("Response", (), {
            "__enter__": lambda self: self,
            "__exit__": lambda self, *_args: None,
            "read": lambda self: b'{"htmlPulito":"<h1>schedule</h1>"}',
        })()

        with patch("generate_calendar.urlopen", return_value=html_response):
            html_snapshot = fetch_snapshot("https://example.test/page")
        with patch("generate_calendar.urlopen", return_value=json_response):
            json_snapshot = fetch_snapshot("https://example.test/page")

        self.assertEqual(html_snapshot["htmlPulito"], "<h1>schedule</h1>")
        self.assertEqual(json_snapshot["htmlPulito"], "<h1>schedule</h1>")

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

    def test_failure_email_uses_credentials_and_run_url(self):
        environment = {
            "SMTP_HOST": "smtp.gmail.com",
            "SMTP_PORT": "465",
            "SMTP_USERNAME": "calendar@example.test",
            "SMTP_PASSWORD": "test-password",
            "MAIL_FROM": "calendar@example.test",
            "MAIL_TO": "owner@example.test",
            "GITHUB_REPOSITORY": "paciog/sky-sport-ics",
            "GITHUB_SERVER_URL": "https://github.com",
            "GITHUB_RUN_ID": "12345",
            "GITHUB_RUN_ATTEMPT": "2",
        }
        with (
            patch.dict("os.environ", environment, clear=True),
            patch("send_failure_email.smtplib.SMTP_SSL") as smtp,
        ):
            send_failure_email()

        args, kwargs = smtp.call_args
        self.assertEqual(args, ("smtp.gmail.com", 465))
        self.assertEqual(kwargs["timeout"], 30)
        client = smtp.return_value.__enter__.return_value
        client.login.assert_called_once_with(
            "calendar@example.test", "test-password"
        )
        sent_message = client.send_message.call_args.args[0]
        self.assertIsInstance(sent_message, EmailMessage)
        self.assertEqual(sent_message["To"], "owner@example.test")
        self.assertIn(
            "https://github.com/paciog/sky-sport-ics/actions/runs/12345/attempts/2",
            sent_message.get_content(),
        )

    def test_failure_email_requires_credentials(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaisesRegex(ValueError, "SMTP_HOST"):
                send_failure_email()


if __name__ == "__main__":
    unittest.main()
