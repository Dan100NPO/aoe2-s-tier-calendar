# AoE2 S-Tier Tournament Calendar

An auto-updating calendar feed of **S-Tier Age of Empires II tournaments**, built daily from [Liquipedia](https://liquipedia.net/ageofempires/Age_of_Empires_II/S-Tier_Tournaments).

**Subscribe URL:** `https://raw.githubusercontent.com/Dan100NPO/aoe2-s-tier-calendar/main/docs/aoe2-s-tier.ics`

- All-day events spanning each tournament's dates in **Melbourne time** (based on scheduled match times once they're published; Liquipedia's listed dates before that).
- Each event includes the prize pool, format, stream links (Twitch/YouTube) and a link to the Liquipedia page for brackets and VODs.
- A GitHub Action runs `build_calendar.py` daily and commits the feed to `docs/`. It makes two Liquipedia API calls per run, within the [API terms of use](https://liquipedia.net/api-terms-of-use).

To use another timezone, set `CAL_TZ` (e.g. `Europe/London`) in the workflow.

Tournament data © Liquipedia contributors, licensed [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/).
