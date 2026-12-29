import json
from datetime import datetime, timedelta
from pathlib import Path
import unittest
from zoneinfo import ZoneInfo

from parse_superguidatv import parse_channels, parse_schedule


ROOT = Path(__file__).resolve().parents[1]


class ParseSuperGuidaTVTests(unittest.TestCase):
    def test_extracts_all_channel_links_from_the_sky_sport_list(self):
        with (ROOT / "superguidatv_canale.json").open(encoding="utf-8") as source:
            channels = parse_channels(json.load(source))

        names = [channel["name"] for channel in channels]
        self.assertEqual(len(channels), 35)
        self.assertIn("Sky Sport Uno", names)
        self.assertIn("Sky Sport Tennis HD", names)
        self.assertIn("RaiSport", names)
        self.assertIn("Sky Sport Calcio", names)
        self.assertIn("Eurosport HD", names)
        self.assertIn("SuperTennis HD", names)
        self.assertIn("Equtv", names)
        self.assertTrue(
            all(channel["schedule_url"].startswith("https://www.superguidatv.it/")
                for channel in channels)
        )
        self.assertTrue(all(channel["channel_id"].isdigit() for channel in channels))

    def test_rejects_snapshot_without_page_html(self):
        with self.assertRaisesRegex(ValueError, "htmlPulito"):
            parse_channels({})

    def test_rejects_page_without_channel_schedule_links(self):
        with self.assertRaisesRegex(ValueError, "No channel schedule links"):
            parse_channels(
                {
                    "htmlPulito": (
                        '<a href="/canali/sky-sport/">Sky Sport</a>'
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

    def test_extracts_channel_name_from_schedule_heading(self):
        with (ROOT / "superguidatv_canaleBasket.json").open(
            encoding="utf-8"
        ) as source:
            snapshot = json.load(source)
        snapshot["htmlPulito"] = snapshot["htmlPulito"].replace(
            "Sky Sport Basket", "Eurosport HD"
        )

        events = parse_schedule(snapshot)

        self.assertTrue(events)
        self.assertEqual(events[0]["channel"], "Eurosport HD")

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
        snapshot = {
            "htmlPulito": (
                "<h1>Programmazione in onda su SuperTennis HD, "
                "martedì 29 dicembre 2026</h1>"
            )
        }
        with self.assertRaisesRegex(ValueError, "schedule container"):
            parse_schedule(snapshot)

    def test_accepts_valid_empty_schedule_page(self):
        snapshot = {
            "htmlPulito": (
                '<h1>Programmazione in onda su SuperTennis HD, '
                'martedì 29 dicembre 2026</h1>'
                '<div class="sgtv-group/epg-channel-list"></div>'
            )
        }
        self.assertEqual(parse_schedule(snapshot), [])

    def test_duration_end_respects_dst_clock_change(self):
        rome = ZoneInfo("Europe/Rome")
        start = datetime(2026, 3, 29, 1, 30, tzinfo=rome)
        end = (
            start.astimezone(ZoneInfo("UTC")) + timedelta(minutes=120)
        ).astimezone(rome)
        self.assertEqual(end.isoformat(), "2026-03-29T04:30:00+02:00")


if __name__ == "__main__":
    unittest.main()
