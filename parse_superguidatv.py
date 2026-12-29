#!/usr/bin/env python3
"""Extract channel schedule links from SuperGuidaTV's Sky Sport list."""

import argparse
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo


BASE_URL = "https://www.superguidatv.it"
CHANNEL_PATH_PREFIX = "/programmazione-canale/"
CHANNEL_PATH_PATTERN = re.compile(
    r"^/programmazione-canale/[^?#]*/sky-sport/(\d+)/?$"
)
ITALIAN_MONTHS = {
    "gennaio": 1,
    "febbraio": 2,
    "marzo": 3,
    "aprile": 4,
    "maggio": 5,
    "giugno": 6,
    "luglio": 7,
    "agosto": 8,
    "settembre": 9,
    "ottobre": 10,
    "novembre": 11,
    "dicembre": 12,
}
ROME = ZoneInfo("Europe/Rome")


class SchedulePageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.heading = []
        self.channel_name = None
        self.channel_image_alt = None
        self.channel_number = None
        self.programs = []
        self.has_schedule_container = False
        self._in_heading = False
        self._paragraph = None
        self._program = None
        self._program_span_depth = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "h1":
            self._in_heading = True
        elif tag == "div" and "epg-channel-list" in attrs.get("class", ""):
            self.has_schedule_container = True
        elif tag == "img" and self.channel_name is None:
            alt = attrs.get("alt", "")
            if alt and self.channel_image_alt is None:
                self.channel_image_alt = alt
        elif tag == "p":
            self._paragraph = []
        elif tag == "span":
            if attrs.get("data-epg-type") == "hidden-link":
                self._program = {
                    "source_id": attrs.get("data-id"),
                    "slug": attrs.get("data-slug"),
                    "paragraphs": [],
                }
                self._program_span_depth = 1
            elif self._program is not None:
                self._program_span_depth += 1

    def handle_data(self, data):
        if self._in_heading:
            self.heading.append(data)
        if self._paragraph is not None:
            self._paragraph.append(data)

    def handle_endtag(self, tag):
        if tag == "h1":
            self._in_heading = False
            heading = " ".join(self.heading)
            match = re.search(r"\bin onda su\s+(.+?),\s+", heading, re.IGNORECASE)
            if match:
                self.channel_name = match.group(1).strip()
        elif tag == "p" and self._paragraph is not None:
            text = " ".join("".join(self._paragraph).split())
            if self._program is not None:
                self._program["paragraphs"].append(text)
            else:
                match = re.search(r"Canale numero\s+(\d+)", text, re.IGNORECASE)
                if match:
                    self.channel_number = match.group(1)
            self._paragraph = None
        elif tag == "span" and self._program is not None:
            self._program_span_depth -= 1
            if self._program_span_depth == 0:
                self.programs.append(self._program)
                self._program = None


class ChannelLinkParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.channels = []
        self._href = None
        self._text = []

    def handle_starttag(self, tag, attrs):
        if tag != "a" or self._href is not None:
            return
        href = dict(attrs).get("href", "")
        if href.startswith(CHANNEL_PATH_PREFIX):
            self._href = href
            self._text = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag != "a" or self._href is None:
            return
        self.channels.append((self._href, " ".join("".join(self._text).split())))
        self._href = None
        self._text = []


def parse_channels(snapshot):
    """Return Sky Sport channel records from a captured page JSON object."""
    if not isinstance(snapshot, dict):
        raise ValueError("The snapshot root must be a JSON object")
    html = snapshot.get("htmlPulito")
    if not isinstance(html, str) or not html.strip():
        raise ValueError("Snapshot is missing non-empty 'htmlPulito'")

    parser = ChannelLinkParser()
    parser.feed(html)
    parser.close()

    channels = []
    seen_urls = set()
    for href, name in parser.channels:
        match = CHANNEL_PATH_PATTERN.match(urlparse(href).path)
        if not match or not name:
            continue

        url = urljoin(BASE_URL, href)
        if url in seen_urls:
            continue
        seen_urls.add(url)
        channels.append(
            {
                "name": name,
                "channel_id": match.group(1),
                "schedule_url": url,
            }
        )

    if not channels:
        raise ValueError("No channel schedule links found in snapshot")
    return channels


def _date_from_heading(heading):
    match = re.search(
        r"\b(\d{1,2})\s+([a-zà-ÿ]+)\s+(\d{4})\b", heading, re.IGNORECASE
    )
    if not match or match.group(2).casefold() not in ITALIAN_MONTHS:
        raise ValueError("Could not determine schedule date from page heading")
    day, month_name, year = match.groups()
    return datetime(
        int(year), ITALIAN_MONTHS[month_name.casefold()], int(day), tzinfo=ROME
    ).date()


def parse_schedule(snapshot, live_only=True):
    """Parse programme entries from one channel/day schedule-page snapshot."""
    if not isinstance(snapshot, dict):
        raise ValueError("The snapshot root must be a JSON object")
    html = snapshot.get("htmlPulito")
    if not isinstance(html, str) or not html.strip():
        raise ValueError("Snapshot is missing non-empty 'htmlPulito'")

    parser = SchedulePageParser()
    parser.feed(html)
    parser.close()
    channel_name = parser.channel_name or parser.channel_image_alt
    if not channel_name:
        raise ValueError("Could not determine channel name from schedule page")
    scheduled_date = _date_from_heading(" ".join(parser.heading))
    if not parser.programs:
        if parser.has_schedule_container:
            return []
        raise ValueError("No programme entries or schedule container found")
    source_url = snapshot.get("url", "")
    events = []

    for program in parser.programs:
        paragraphs = program["paragraphs"]
        if len(paragraphs) < 3:
            raise ValueError(
                f"Programme {program.get('source_id')!r} has incomplete fields"
            )
        time_match = re.fullmatch(r"(\d{1,2}):(\d{2})", paragraphs[0])
        duration_match = re.search(r"\((\d+)\s*['’]\)", paragraphs[2])
        if not time_match or not duration_match:
            raise ValueError(
                f"Could not parse time or duration for programme "
                f"{program.get('source_id')!r}"
            )

        hour, minute = map(int, time_match.groups())
        start = datetime(
            scheduled_date.year,
            scheduled_date.month,
            scheduled_date.day,
            hour,
            minute,
            tzinfo=ROME,
        )
        duration = int(duration_match.group(1))
        end = (
            start.astimezone(timezone.utc) + timedelta(minutes=duration)
        ).astimezone(ROME)
        title = paragraphs[1]
        is_live = bool(
            re.search(r"\bdiretta\b", title, re.IGNORECASE)
            or re.search(r"\bdiretta\b", program.get("slug") or "", re.IGNORECASE)
        )
        if live_only and not is_live:
            continue

        events.append(
            {
                "source_id": program.get("source_id"),
                "source_slug": program.get("slug"),
                "channel": channel_name,
                "channel_number": parser.channel_number,
                "title": title,
                "category": re.sub(r"\s*\(\d+\s*['’]\)\s*$", "", paragraphs[2]),
                "duration_minutes": duration,
                "start": start.isoformat(),
                "end": end.isoformat(),
                "is_live": is_live,
                "schedule_url": source_url,
            }
        )
    return events


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "snapshot",
        nargs="?",
        type=Path,
        default=Path("superguidatv_canale.json"),
        help="SuperGuidaTV channel-index or channel-schedule snapshot JSON",
    )
    cli.add_argument("-o", "--output", type=Path, help="Write JSON to this file")
    cli.add_argument(
        "--all-programs",
        action="store_true",
        help="Include programmes not explicitly marked as live",
    )
    args = cli.parse_args()

    with args.snapshot.open(encoding="utf-8") as source:
        snapshot = json.load(source)
    if "programmazione-canale/" in snapshot.get("url", ""):
        result_data = parse_schedule(snapshot, live_only=not args.all_programs)
    else:
        result_data = parse_channels(snapshot)
    result = json.dumps(result_data, ensure_ascii=False, indent=2) + "\n"

    if args.output:
        args.output.write_text(result, encoding="utf-8")
    else:
        print(result, end="")


if __name__ == "__main__":
    main()
