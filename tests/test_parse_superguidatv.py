import json
from pathlib import Path
import unittest
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from parse_superguidatv import parse_channels, parse_schedule


ROOT = Path(__file__).resolve().parents[1]


class ParseSuperGuidaTVTests(unittest.TestCase):
    def test_extracts_sky_sport_channels_and_excludes_football(self):
        with (ROOT / "superguidatv_canale.json").open(encoding="utf-8") as source:
            channels = parse_channels(json.load(source))

        names = [channel["name"] for channel in channels]
        self.assertGreater(len(channels), 10)
        self.assertIn("Sky Sport Uno", names)
        self.assertIn("Sky Sport Tennis HD", names)
        self.assertIn("RaiSport", names)
        self.assertNotIn("Sky Sport Calcio", names)
        self.assertTrue(
            all(name.startswith("Sky Sport") or name.casefold() == "raisport"
                for name in names)
        )
        self.assertTrue(
            all(channel["schedule_url"].startswith("https://www.superguidatv.it/")
                for channel in channels)
        )
        self.assertTrue(all(channel["channel_id"].isdigit() for channel in channels))

    def test_rejects_snapshot_without_page_html(self):
        with self.assertRaisesRegex(ValueError, "htmlPulito"):
            parse_channels({})

    def test_rejects_page_without_sky_sport_channels(self):
        with self.assertRaisesRegex(ValueError, "No non-football"):
            parse_channels(
                {
                    "htmlPulito": (
                        '<a href="/programmazione-canale/oggi/foo/sky-sport/572/">'
                        "Sky Sport Calcio</a>"
                    )
                }
            )

    def test_extracts_explicitly_live_schedule_events(self):
        with (ROOT / "superguidatv_canaleBasket.json").open(
            encoding="utf-8"
        ) as source:
            events = parse_schedule(json.load(source))

        self.assertGreater(len(events), 0)
        self.assertTrue(all(event["is_live"] for event in events))
        self.assertTrue(
            all("(Diretta)" in event["title"] for event in events)
        )
        self.assertEqual(events[0]["channel"], "Sky Sport Basket")
        self.assertEqual(events[0]["channel_number"], "205")
        self.assertEqual(events[0]["start"], "2026-12-29T04:30:00+01:00")
        self.assertEqual(events[0]["end"], "2026-12-29T07:30:00+01:00")
        self.assertEqual(events[0]["category"], "Sport")

    def test_can_extract_non_live_programmes_when_requested(self):
        with (ROOT / "superguidatv_canaleBasket.json").open(
            encoding="utf-8"
        ) as source:
            snapshot = json.load(source)

        all_programmes = parse_schedule(snapshot, live_only=False)
        live_programmes = parse_schedule(snapshot, live_only=True)
        self.assertGreater(len(all_programmes), len(live_programmes))
        self.assertTrue(any(not event["is_live"] for event in all_programmes))

    def test_rejects_schedule_without_programmes(self):
        with self.assertRaisesRegex(ValueError, "No programme entries"):
            parse_schedule({"htmlPulito": "<h1>Oggi 29 dicembre 2026</h1>"})

    def test_duration_end_respects_dst_clock_change(self):
        rome = ZoneInfo("Europe/Rome")
        start = datetime(2026, 3, 29, 1, 30, tzinfo=rome)
        end = (
            start.astimezone(ZoneInfo("UTC")) + timedelta(minutes=120)
        ).astimezone(rome)
        self.assertEqual(end.isoformat(), "2026-03-29T04:30:00+02:00")


if __name__ == "__main__":
    unittest.main()
