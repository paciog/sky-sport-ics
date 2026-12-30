# sky-sport-ics

Generates [`calendar/sky-sport.ics`](calendar/sky-sport.ics), a public calendar
of explicitly marked live sports events from every channel listed on
SuperGuidaTV's Sky Sport page. Football events are excluded.

## Schedule and filters

GitHub Actions checks the guide every 12 hours and can also be started with
**Actions → Update sports calendar → Run workflow**. The workflow reads the
channel list, downloads every listed channel's pages for today, tomorrow, and
the day after, then publishes the calendar only if its contents changed. A
failed download or unexpected page structure fails the run without replacing
the last good calendar. The guide is loaded in Chromium and JavaScript extracts
the rendered `<main>` content into the same `url`, `titoloPagina`, and
`htmlPulito` snapshot shape used by the parser.
Individual empty or unavailable channel/day pages are skipped with a warning;
if no schedule page can be read, the run fails and preserves the previous ICS.

Edit `filters.json` to apply OR filters against sport categories inferred from
the event title and channel:

```json
{
  "include_categories": ["basket", "tennis"],
  "exclude_categories": ["calcio"]
}
```

An empty inclusion list allows all categories. When a category appears in both
lists, exclusion wins. Recognized categories include basket, tennis, Formula 1, MotoGP, golf, rugby,
volley, ciclismo, atletica, nuoto, hockey, sci, pugilato, pallamano,
equitazione, triathlon, baseball, surf, and calcio. Football exclusion is the
default.

`exclude_channels` skips named channels entirely. By default this excludes Bike,
Milan TV, Lazio Style Channel, and Sky Sport 251–261 because their guide pages
returned no programme structure in previous runs.

Events are dated in `Europe/Rome` and emitted as UTC ICS timestamps. Changed
times update the existing stable event UID; events are removed after their
scheduled date has passed. The feed URL is:

```text
https://raw.githubusercontent.com/paciog/sky-sport-ics/main/calendar/sky-sport.ics
```

## Running locally

```sh
python3 -m unittest discover -s tests -v
python3 parse_superguidatv.py superguidatv_canale.json
python3 parse_superguidatv.py superguidatv_canaleBasket.json
python3 generate_calendar.py
python3 generate_calendar.py --snapshot superguidatv_canaleBasket.json --output calendar/sky-sport.ics
```

For a local live-guide run, install the pinned browser dependency and Chromium:

```sh
python3 -m pip install -r requirements.txt
python3 -m playwright install chromium
```

`superguidatv_canale.json` is the channel index; individual channel snapshots
such as `superguidatv_canaleBasket.json` contain the programme rows used by the
parser. Live detection requires an explicit “Diretta” marker. Category filters
use inferred sport labels because the guide currently labels programme genres
generically as “Sport”.
