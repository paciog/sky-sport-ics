#!/usr/bin/env python3
"""Fetch SuperGuidaTV schedules and generate a live sports ICS calendar."""

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from parse_superguidatv import BASE_URL, ROME, parse_channels, parse_schedule


INDEX_URL = "https://www.superguidatv.it/canali/sky-sport/"
USER_AGENT = "sky-sport-ics/1.0 (+https://github.com/paciog/sky-sport-ics)"
SCHEDULE_DAYS = ("oggi", "domani", "dopodomani")
REQUEST_TIMEOUT = 30
REQUEST_DELAY_SECONDS = 0.15
SPORT_PATTERNS = {
    "basket": r"\b(basket|nba|wnba|euroleague|eurocup|acb|lba)\b",
    "tennis": r"\b(tennis|atp|wta|roland garros|wimbledon|us open|australian open)\b",
    "formula 1": r"\b(formula 1|formula one|f1)\b",
    "motogp": r"\b(motogp|moto2|moto3|superbike)\b",
    "golf": r"\b(golf|pga tour|ryder cup)\b",
    "rugby": r"\b(rugby|sei nazioni|six nations)\b",
    "volley": r"\b(volley|volleyball|pallavolo)\b",
    "ciclismo": r"\b(ciclismo|giro d'italia|tour de france|vuelta)\b",
    "atletica": r"\b(atletica|maratona|diamond league)\b",
    "nuoto": r"\b(nuoto|swimming|tuffi)\b",
    "hockey": r"\b(hockey|nhl)\b",
    "sci": r"\b(sci|sci alpino|sci di fondo|snowboard)\b",
    "pugilato": r"\b(pugilato|boxe|boxing)\b",
    "pallamano": r"\b(pallamano|handball)\b",
    "equitazione": r"\b(equitazione|ippica|equestrian)\b",
    "triathlon": r"\b(triathlon)\b",
    "baseball": r"\b(baseball|mlb)\b",
    "surf": r"\b(surf|surfing)\b",
    "calcio": (
        r"\b(calcio|soccer|uefa|premier league|la liga|bundesliga|ligue 1|"
        r"coppa italia|europa league|conference league|champions league|"
        r"serie\s+[abc](?!\s+basket))\b"
    ),
}
CHANNEL_SPORTS = {
    "sky sport basket": "basket",
    "sky sport tennis hd": "tennis",
    "sky sport f1 hd": "formula 1",
    "sky sport motogp": "motogp",
    "sky sport golf": "golf",
    "sky sport calcio": "calcio",
    "milan tv": "calcio",
    "inter tv hd": "calcio",
    "lazio style channel": "calcio",
}


def fetch_snapshot(url):
    request = Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT) as response:
            content = response.read()
    except (HTTPError, URLError, TimeoutError) as exc:
        raise RuntimeError(f"Could not fetch schedule page {url}: {exc}") from exc
    try:
        page = content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RuntimeError(f"Invalid UTF-8 response from {url}") from exc
    try:
        snapshot = json.loads(page)
    except json.JSONDecodeError:
        snapshot = {"url": url, "htmlPulito": page}
    if isinstance(snapshot, dict) and isinstance(snapshot.get("htmlPulito"), str):
        snapshot.setdefault("url", url)
        return snapshot
    if isinstance(snapshot, dict) and isinstance(snapshot.get("html"), str):
        return {"url": snapshot.get("url", url), "htmlPulito": snapshot["html"]}
    raise RuntimeError(f"Unexpected page response from {url}")


def schedule_url_for_day(url, day_name):
    parsed = re.sub(
        r"(/programmazione-canale/)[^/]+(/)",
        lambda match: f"{match.group(1)}{day_name}{match.group(2)}",
        url,
        count=1,
    )
    if parsed == url and f"/{day_name}/" not in url:
        raise ValueError(f"Could not set schedule day in channel URL: {url}")
    return parsed


def infer_categories(event):
    title = " ".join(
        (event["title"], event.get("source_slug", "") or "")
    ).casefold()
    channel = event["channel"].casefold()
    categories = set()

    for category, pattern in SPORT_PATTERNS.items():
        if re.search(pattern, title, re.IGNORECASE):
            if category == "calcio" and "basket" in title:
                continue
            categories.add(category)

    channel_category = CHANNEL_SPORTS.get(channel)
    if channel_category:
        categories.add(channel_category)

    if not categories:
        categories.add("sport")
    return categories


def _normalized_terms(values):
    if not isinstance(values, list) or any(not isinstance(value, str) for value in values):
        raise ValueError("Category filters must be JSON arrays of strings")
    return {value.strip().casefold() for value in values if value.strip()}


def event_matches_filters(event, config):
    excluded = _normalized_terms(config.get("exclude_categories", []))
    included = _normalized_terms(config.get("include_categories", []))
    categories = infer_categories(event)

    if categories & excluded:
        return False
    return not included or bool(categories & included)


def prepare_events(events, config, today):
    events_by_id = {}
    for event in events:
        start = datetime.fromisoformat(event["start"])
        if not today <= start.date() <= today + timedelta(days=2):
            continue
        if not event_matches_filters(event, config):
            continue
        source_id = event.get("source_id")
        if source_id:
            uid_source = f"{source_id}-{event.get('channel_number') or event['channel']}"
        else:
            uid_source = f"{event['channel']}|{event['start']}|{event['title']}"
        event["uid"] = hashlib.sha256(uid_source.encode("utf-8")).hexdigest() + "@sky-sport-ics"
        events_by_id[event["uid"]] = event
    return sorted(events_by_id.values(), key=lambda event: (event["start"], event["uid"]))


def collect_live_events(config, now=None, fetch=fetch_snapshot, delay=REQUEST_DELAY_SECONDS):
    now = (now or datetime.now(ROME)).astimezone(ROME)
    channels = parse_channels(fetch(INDEX_URL))
    all_events = []
    request_count = 0

    for channel in channels:
        for day_name in SCHEDULE_DAYS:
            url = schedule_url_for_day(channel["schedule_url"], day_name)
            if request_count:
                time.sleep(delay)
            snapshot = fetch(url)
            request_count += 1
            all_events.extend(parse_schedule(snapshot, live_only=True))
    return prepare_events(all_events, config, now.date())


def escape_ical(value):
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace("\r", "\\n")
        .replace(";", "\\;")
        .replace(",", "\\,")
    )


def fold_ical_line(line, limit=75):
    folded = []
    current = ""
    current_bytes = 0
    for character in line:
        encoded = character.encode("utf-8")
        if current_bytes + len(encoded) > limit:
            folded.append(current)
            current = " "
            current_bytes = 1
        current += character
        current_bytes += len(encoded)
    folded.append(current)
    return "\r\n".join(folded)


def _utc_ical(value):
    parsed = datetime.fromisoformat(value)
    return parsed.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _unfold_ical_lines(calendar):
    lines = []
    for line in calendar.splitlines():
        if line.startswith((" ", "\t")) and lines:
            lines[-1] += line[1:]
        else:
            lines.append(line)
    return lines


def _existing_events(calendar):
    events = {}
    event = None
    for line in _unfold_ical_lines(calendar):
        if line == "BEGIN:VEVENT":
            event = {}
        elif line == "END:VEVENT" and event is not None:
            uid = event.get("UID")
            if uid:
                signature = tuple(
                    event.get(name, "")
                    for name in ("DTSTART", "DTEND", "SUMMARY", "DESCRIPTION", "URL")
                )
                events[uid] = (signature, event.get("DTSTAMP"))
            event = None
        elif event is not None and ":" in line:
            name, value = line.split(":", 1)
            event[name.split(";", 1)[0]] = value
    return events


def generate_ics(events, existing_calendar="", now=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    stamp = now.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    previous = _existing_events(existing_calendar)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//paciog//sky-sport-ics//IT",
        "CALSCALE:GREGORIAN",
        "X-WR-CALNAME:Sport in TV",
        "X-WR-TIMEZONE:Europe/Rome",
    ]

    for event in events:
        description = (
            f"Diretta sportiva su {event['channel']} "
            f"(categoria: {', '.join(sorted(infer_categories(event)))})"
        )
        properties = {
            "UID": event["uid"],
            "DTSTART": _utc_ical(event["start"]),
            "DTEND": _utc_ical(event["end"]),
            "SUMMARY": escape_ical(event["title"]),
            "DESCRIPTION": escape_ical(description),
            "URL": escape_ical(event["schedule_url"]),
        }
        signature = tuple(
            properties[name]
            for name in ("DTSTART", "DTEND", "SUMMARY", "DESCRIPTION", "URL")
        )
        old = previous.get(properties["UID"])
        properties["DTSTAMP"] = (
            old[1] if old and old[0] == signature and old[1] else stamp
        )
        lines.extend(["BEGIN:VEVENT", f"UID:{properties['UID']}"])
        lines.extend(
            f"{name}:{properties[name]}"
            for name in ("DTSTAMP", "DTSTART", "DTEND", "SUMMARY", "DESCRIPTION", "URL")
        )
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(fold_ical_line(line) for line in lines) + "\r\n"


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--config", type=Path, default=Path("filters.json"))
    cli.add_argument("--output", type=Path, default=Path("calendar/sky-sport.ics"))
    cli.add_argument(
        "--snapshot",
        type=Path,
        help="Generate from one saved channel schedule instead of fetching the live guide",
    )
    args = cli.parse_args()

    with args.config.open(encoding="utf-8") as source:
        config = json.load(source)
    if not isinstance(config, dict):
        raise ValueError("Filter configuration must be a JSON object")
    if args.snapshot:
        with args.snapshot.open(encoding="utf-8") as source:
            events = prepare_events(
                parse_schedule(json.load(source), live_only=True),
                config,
                datetime.now(ROME).date(),
            )
    else:
        events = collect_live_events(config)

    previous = args.output.read_text(encoding="utf-8") if args.output.exists() else ""
    calendar = generate_ics(events, existing_calendar=previous)
    if calendar != previous:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        temporary_output = args.output.with_name(args.output.name + ".tmp")
        temporary_output.write_text(calendar, encoding="utf-8", newline="")
        temporary_output.replace(args.output)
    print(f"Generated {len(events)} live events in {args.output}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Calendar update failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
