# sky-sport-ics

Generates [`calendar/sky-sport.ics`](calendar/sky-sport.ics), a public calendar of explicitly
marked live sporting events from the Sky Sport channel list and RaiSport on
SuperGuidaTV. Sky Sport Calcio and events identified as football are excluded.

## Schedule and filters

GitHub Actions checks the guide every two hours and can also be started with
**Actions → Update sports calendar → Run workflow**. The workflow reads the
channel list, downloads each selected channel's pages for today, tomorrow, and
the day after, then publishes the calendar only if its contents changed. A
failed download or unexpected page structure fails the run without replacing
the last good calendar. On calendar-generation failure, the workflow emails the
configured recipient with a direct link to the failed run.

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

`superguidatv_canale.json` is the channel index; individual channel snapshots
such as `superguidatv_canaleBasket.json` contain the programme rows used by the
parser. Live detection requires an explicit “Diretta” marker. Category filters
use inferred sport labels because the guide currently labels programme genres
generically as “Sport”.

## Email alert setup

The failure notification uses Gmail SMTP over implicit TLS. Add these GitHub
Actions secrets under **Settings → Secrets and variables → Actions**:

- `SMTP_USERNAME`: the Gmail address used to send the alert.
- `SMTP_PASSWORD`: a Google App Password for that account.
- `MAIL_TO`: the recipient address (use the primary email for the `paciog`
  account if that address is accessible to you).

The sender address comes from `SMTP_USERNAME`; neither the recipient nor
credentials are committed to the repository. If a secret is missing or Gmail
rejects the message, the failed workflow run includes the notification error
in its log.
