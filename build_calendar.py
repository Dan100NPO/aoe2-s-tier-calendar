#!/usr/bin/env python3
"""Build an ICS calendar of S-Tier Age of Empires II tournaments from Liquipedia.

Uses only Liquipedia's MediaWiki API (per https://liquipedia.net/api-terms-of-use):
  * 1 x action=parse   (renders the S-Tier tournament list)
  * 1 x action=query   (fetches wikitext of up to 50 tournament pages in one call)
with an identifying User-Agent, gzip, and pauses between calls.

Events are all-day. When match times are published on the tournament page, the
event spans the Melbourne-local dates of the first and last match. Otherwise the
dates listed on Liquipedia are used as-is (they update automatically later).

Data from Liquipedia (https://liquipedia.net/ageofempires), licensed CC BY-SA 3.0.
"""

import datetime as dt
import gzip
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

API = "https://liquipedia.net/ageofempires/api.php"
WIKI = "https://liquipedia.net/ageofempires/"
REPO_URL = os.environ.get("REPO_URL", "https://github.com/Dan100NPO/aoe2-s-tier-calendar")
USER_AGENT = f"AoE2-S-Tier-Calendar/1.0 (+{REPO_URL})"
LOCAL_TZ = ZoneInfo(os.environ.get("CAL_TZ", "Australia/Melbourne"))
KEEP_PAST_DAYS = 120  # keep recently finished events so results/VODs stay reachable
OUT_DIR = os.environ.get("OUT_DIR", "docs")

# Timezone abbreviations as used in Liquipedia's {{abbr/XXX}} templates.
TZ_OFFSETS = {
    "UTC": 0, "GMT": 0, "WET": 0, "BST": 1, "WEST": 1, "CET": 1, "CEST": 2,
    "EET": 2, "EEST": 3, "MSK": 3, "GST": 4, "PKT": 5, "IST": 5.5, "ICT": 7,
    "WIB": 7, "SGT": 8, "PHT": 8, "HKT": 8, "AWST": 8, "KST": 9, "JST": 9,
    "ACST": 9.5, "ACDT": 10.5, "AEST": 10, "AEDT": 11, "NZST": 12, "NZDT": 13,
    "BRT": -3, "ART": -3, "CLT": -4, "CLST": -3, "EDT": -4, "EST": -5,
    "CDT": -5, "CST": -6, "MDT": -6, "MST": -7, "PDT": -7, "PST": -8,
}
MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], 1)}


def api_call(params, post=False):
    params = {**params, "format": "json", "formatversion": "2"}
    data = urllib.parse.urlencode(params).encode()
    if post:
        req = urllib.request.Request(API, data=data)
    else:
        req = urllib.request.Request(API + "?" + data.decode())
    req.add_header("User-Agent", USER_AGENT)
    req.add_header("Accept-Encoding", "gzip")
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                out = json.loads(raw)
                if "error" in out:
                    raise RuntimeError(out["error"])
                return out
        except Exception as exc:  # noqa: BLE001
            if attempt == 3:
                raise
            wait = 30 * (attempt + 1)
            print(f"API call failed ({exc}); retrying in {wait}s", file=sys.stderr)
            time.sleep(wait)


def list_tournaments(today):
    """Return [(page_title, display_name, prize, location)] for S-Tier AoE2 events."""
    years = [today.year - 1, today.year, today.year + 1]
    text = "\n".join(
        f"{{{{TournamentsList|year={y}|tier=1|game=Age of Empires II|tiertype=none}}}}"
        for y in years)
    out = api_call({"action": "parse", "prop": "text", "contentmodel": "wikitext",
                    "disablelimitreport": "1", "text": text}, post=True)
    page = out["parse"]["text"]
    rows = re.findall(r'<tr class="table2&#95;&#95;row--body">(.*?)</tr>', page, re.S)
    result = []
    for row in rows:
        m = re.search(r'class="column&#95;&#95;tournament"[^>]*>\s*<a href="/ageofempires/([^"]+)"[^>]*>(.*?)</a>', row, re.S)
        if not m:
            continue
        title = urllib.parse.unquote(m.group(1)).replace("_", " ")
        name = html.unescape(re.sub(r"<[^>]+>", "", m.group(2))).strip()
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        clean = [html.unescape(re.sub(r"<[^>]+>", " ", c)).replace("\xa0", " ") for c in cells]
        clean = [re.sub(r"\s+", " ", c).strip() for c in clean]
        prize = next((c for c in clean if c.startswith("$")), "")
        location = clean[6] if len(clean) > 6 else ""
        result.append((title, name, prize, location))
    # de-duplicate, keep order
    seen, uniq = set(), []
    for r in result:
        if r[0] not in seen:
            seen.add(r[0])
            uniq.append(r)
    return uniq


def fetch_wikitext(titles):
    pages = {}
    for i in range(0, len(titles), 50):
        if i:
            time.sleep(3)
        chunk = titles[i:i + 50]
        out = api_call({"action": "query", "prop": "revisions", "rvprop": "content",
                        "rvslots": "main", "redirects": "1",
                        "titles": "|".join(chunk)})
        q = out.get("query", {})
        alias = {}
        for n in q.get("normalized", []):
            alias[n["to"]] = n["from"]
        for r in q.get("redirects", []):
            alias[r["to"]] = alias.get(r["from"], r["from"])
        for p in q.get("pages", []):
            if "revisions" not in p:
                continue
            content = p["revisions"][0]["slots"]["main"]["content"]
            orig = p["title"]
            while orig in alias:
                orig = alias[orig]
            pages[orig.replace("_", " ")] = (p["title"], content)
    return pages


def infobox(text):
    m = re.search(r"\{\{\s*Infobox league(.*?)\n\}\}", text, re.S | re.I)
    body = m.group(1) if m else ""
    fields = {}
    for k, v in re.findall(r"\|\s*([a-z0-9_]+)\s*=([^|\n]*)", body):
        fields[k.strip()] = v.strip()
    return fields


def parse_date(s):
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s or "")
    if not m or "??" in s:
        return None
    try:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


MATCH_RE = re.compile(
    r"\|\s*date\s*=\s*([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})\s*-\s*(\d{1,2}):(\d{2})\s*\{\{\s*abbr/([A-Za-z]+)\s*\}\}")


def match_times(text):
    times = []
    for mon, day, year, hh, mm, tz in MATCH_RE.findall(text):
        month = MONTHS.get(mon.lower())
        off = TZ_OFFSETS.get(tz.upper())
        if not month or off is None:
            continue
        try:
            naive = dt.datetime(int(year), month, int(day), int(hh), int(mm))
        except ValueError:
            continue
        utc = naive - dt.timedelta(hours=off)
        times.append(utc.replace(tzinfo=dt.timezone.utc))
    return times


def watch_links(info, page_title):
    links = []
    for key in sorted(info):
        val = info[key]
        if not val:
            continue
        base = re.sub(r"\d+$", "", key)
        if base == "twitch":
            links.append(("Twitch", f"https://www.twitch.tv/{val}"))
        elif base == "youtube":
            v = val if not val.startswith("http") else val
            links.append(("YouTube", v if v.startswith("http") else f"https://www.youtube.com/{v}"))
        elif base in ("kick", "afreeca", "bilibili", "huya", "douyu"):
            url = val if val.startswith("http") else {
                "kick": "https://kick.com/", "afreeca": "https://play.afreecatv.com/",
                "bilibili": "https://live.bilibili.com/", "huya": "https://www.huya.com/",
                "douyu": "https://www.douyu.com/"}[base] + val
            links.append((base.capitalize(), url))
    return links


def ics_escape(s):
    return (s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
             .replace("\r", "").replace("\n", "\\n"))


def fold(line):
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return line
    parts, cur = [], b""
    for ch in line:
        b = ch.encode("utf-8")
        limit = 75 if not parts else 74
        if len(cur) + len(b) > limit:
            parts.append(cur.decode("utf-8"))
            cur = b""
        cur += b
    parts.append(cur.decode("utf-8"))
    return "\r\n ".join(parts)


def build():
    now_local = dt.datetime.now(LOCAL_TZ)
    today = now_local.date()
    listing = list_tournaments(today)
    print(f"Found {len(listing)} S-Tier AoE2 tournaments in listing")
    time.sleep(3)
    pages = fetch_wikitext([t[0] for t in listing])

    events = []
    for title, name, prize, location in listing:
        resolved_title, text = pages.get(title, (title, ""))
        info = infobox(text)
        sdate = parse_date(info.get("sdate")) or parse_date(info.get("date"))
        edate = parse_date(info.get("edate")) or sdate
        times = match_times(text)
        if times:
            first_utc, last_utc = min(times), max(times)
            start = first_utc.astimezone(LOCAL_TZ).date()
            end = last_utc.astimezone(LOCAL_TZ).date()
            # Later matches may not have times yet: extend to the listed end date,
            # shifted by the same day offset the last timed match had in Melbourne.
            if edate:
                shift = end - last_utc.date()
                end = max(end, edate + shift)
            dates_note = ("Dates are in Melbourne time, based on scheduled match times "
                          f"(first match {min(times).astimezone(LOCAL_TZ):%a %d %b %H:%M}, "
                          f"last match {max(times).astimezone(LOCAL_TZ):%a %d %b %H:%M} Melbourne time).")
        elif sdate:
            start, end = sdate, edate or sdate
            dates_note = ("Match times not published yet: dates are as listed on Liquipedia "
                          "(event-local). They'll switch to Melbourne time automatically once the schedule is out.")
        else:
            continue
        if end < start:
            end = start
        if end < today - dt.timedelta(days=KEEP_PAST_DAYS):
            continue

        url = WIKI + urllib.parse.quote(resolved_title.replace(" ", "_"), safe="/:")
        links = watch_links(info, resolved_title)
        desc = []
        if prize:
            desc.append(f"Prize pool: {prize}")
        if info.get("format"):
            desc.append(f"Format: {info['format']}")
        if info.get("type"):
            desc.append(f"Type: {info['type']}")
        desc.append("")
        if links:
            desc.append("Watch:")
            desc += [f"• {label}: {link}" for label, link in links]
        else:
            desc.append("Watch: stream links not announced yet — check Liquipedia.")
        desc.append(f"Schedule, brackets & VODs: {url}")
        if info.get("web"):
            desc.append(f"Official site: {info['web']}")
        desc += ["", dates_note, "", "Data: Liquipedia (CC BY-SA 3.0)."]

        loc = ", ".join(x for x in (info.get("venue"), info.get("city"), info.get("country")) if x)
        if not loc:
            loc = location
        if info.get("type", "").lower() == "online" and not loc:
            loc = "Online"

        events.append({
            "uid": hashlib.sha1(resolved_title.encode()).hexdigest()[:16] + "@aoe2-s-tier-calendar",
            "summary": f"AoE2: {name}",
            "start": start, "end": end, "url": url,
            "location": loc, "description": "\n".join(desc),
        })

    events.sort(key=lambda e: e["start"])
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0",
        "PRODID:-//aoe2-s-tier-calendar//Liquipedia//EN",
        "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
        "X-WR-CALNAME:AoE2 S-Tier Tournaments",
        "X-WR-CALDESC:S-Tier Age of Empires II tournaments from Liquipedia (CC BY-SA 3.0)",
        f"X-WR-TIMEZONE:{LOCAL_TZ.key}",
        "REFRESH-INTERVAL;VALUE=DURATION:PT12H", "X-PUBLISHED-TTL:PT12H",
    ]
    for e in events:
        lines += [
            "BEGIN:VEVENT",
            f"UID:{e['uid']}",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{e['start']:%Y%m%d}",
            f"DTEND;VALUE=DATE:{(e['end'] + dt.timedelta(days=1)):%Y%m%d}",
            f"SUMMARY:{ics_escape(e['summary'])}",
            f"LOCATION:{ics_escape(e['location'])}",
            f"URL:{e['url']}",
            f"DESCRIPTION:{ics_escape(e['description'])}",
            "TRANSP:TRANSPARENT",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    body = "\r\n".join(fold(l) for l in lines) + "\r\n"

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, "aoe2-s-tier.ics")
    # Only rewrite when content (ignoring DTSTAMP) changed, to avoid noise commits.
    old = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
    strip = lambda s: re.sub(r"DTSTAMP:\d{8}T\d{6}Z", "", s)
    if strip(old) != strip(body):
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(body)
        print(f"Wrote {len(events)} events to {path}")
    else:
        print("No changes")
    for e in events:
        print(f"  {e['start']} → {e['end']}  {e['summary']}")


if __name__ == "__main__":
    build()
