"""Builds Oasis's list of things that come and go: pop-up stores, and Dutch markets, festivals,
fairs, funfairs and concerts.

Usage: build_events.py OUT_DIR [PREVIOUS_DIR] [--feed FILE] [--offline]
Writes OUT_DIR/events.json: {"v":1,"built":ISO,"popups":[...],"events":[...]}, and OUT_DIR/state.json
with where each pop-up is and when its page was last seen. PREVIOUS_DIR has the last published copy.

Pop-ups come from popups.json, which people edit by hand. Every one needs its own source (the page of
the shop, the organiser or a news article), never a line copied from someone else's list. On each run:
- it goes when its last day is over;
- its page is opened (when robots.txt allows it) and has to still say `proof`;
- without a last day it goes when that hasn't worked for KEEP_UNSEEN days;
- it goes when the page itself is gone (404 or 410) GONE_RUNS runs in a row.

Events come from the NDW, the Dutch national road traffic database (CC0): towns report there which
streets close for an event. So it has the place and the days, but not the programme. Its hours are those
of the closed street, often from early in the morning, and are left out. Its free text can name people:
only titles that pass `title` below are used.

The big cities hardly report there. Their events come from the permits they publish (permits.py).

Events in other countries are in files of their own, one per square of the map (abroad.py).
"""
import datetime as dt, gzip, json, math, os, re, sys, time, urllib.error, urllib.parse, urllib.request, urllib.robotparser
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo
import abroad
from permits import overlap, permits

FEED = "https://opendata.ndw.nu/planningsfeed_wegwerkzaamheden_en_evenementen.xml.gz"
AGENT = "oasis-data/1.0 (+https://github.com/thedutchdesigner/oasis-data)"
HERE = os.path.dirname(os.path.abspath(__file__))
AMSTERDAM = ZoneInfo("Europe/Amsterdam")
KEEP_UNSEEN, GONE_RUNS = 30, 3
AHEAD = 60            # days
LONGEST = 21          # days: longer than this is a street that stays closed, not an event
MOST_DAYS = 12        # upcoming days listed per event
FEWEST_EVENTS = 20    # fewer than this and something is wrong with the feed
KINDS = {"market": "Market", "festival": "Festival", "fair": "Street fair", "funfair": "Funfair", "concert": "Concert"}


def fetch(url, timeout=60):
    request = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept-Language": "nl,de,en;q=0.8"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


# --- Pop-ups

def geocode(address, country):
    """Latitude and longitude from the official address registers (Kadaster and swisstopo). None when unsure."""
    street = re.sub(r"\W", "", address.split(",")[0]).lower()
    if country == "nl":
        query = urllib.parse.urlencode({"q": address, "fq": "type:adres", "rows": 1})
        docs = json.loads(fetch("https://api.pdok.nl/bzk/locatieserver/search/v3_1/free?" + query))["response"]["docs"]
        if docs and re.sub(r"\W", "", docs[0]["weergavenaam"]).lower().startswith(street):
            lon, lat = docs[0]["centroide_ll"][6:-1].split()
            return round(float(lat), 6), round(float(lon), 6)
    elif country == "ch":
        query = urllib.parse.urlencode({"searchText": address, "type": "locations", "origins": "address", "limit": 1, "sr": 4326})
        found = json.loads(fetch("https://api3.geo.admin.ch/rest/services/api/SearchServer?" + query))["results"]
        if found and re.sub(r"\W", "", re.sub("<.*?>", "", found[0]["attrs"]["label"])).lower().startswith(street):
            return round(found[0]["attrs"]["lat"], 6), round(found[0]["attrs"]["lon"], 6)
    return None


ROBOTS = {}

def may_open(url):
    parts = urllib.parse.urlsplit(url)
    root = f"{parts.scheme}://{parts.netloc}"
    if root not in ROBOTS:
        rules = urllib.robotparser.RobotFileParser()
        try:
            rules.parse(fetch(root + "/robots.txt", 20).decode("utf-8", "replace").splitlines())
        except urllib.error.HTTPError as error:
            rules.allow_all = error.code in (404, 410)
            rules.disallow_all = not rules.allow_all
        except Exception:
            rules.disallow_all = True
        ROBOTS[root] = rules
    return ROBOTS[root].can_fetch(AGENT, url)


def plain(text):
    return re.sub(r"\s+", " ", text.replace("&nbsp;", " ")).lower()


def look(url, proof):
    """"seen", "gone" (the page doesn't exist any more) or "unknown"."""
    try:
        if not may_open(url):
            return "unknown"
        return "seen" if plain(proof) in plain(fetch(url, 30).decode("utf-8", "replace")) else "unknown"
    except urllib.error.HTTPError as error:
        return "gone" if error.code in (404, 410) else "unknown"
    except Exception:
        return "unknown"


def popups(entries, state, today, offline=False):
    out, new_state = [], {}
    for p in entries:
        end = dt.date.fromisoformat(p["end"]) if "end" in p else None
        start = dt.date.fromisoformat(p["start"]) if "start" in p else None
        if end and end < today:
            continue
        old = state.get(p["id"], {})
        # Moved or corrected by hand: look it up again.
        at = [p["lat"], p["lon"]] if "lat" in p else old.get("at") if old.get("address") == p["address"] else None
        if at is None and not offline:
            try:
                at = geocode(p["address"], p["country"])
                time.sleep(0.3)
            except Exception as error:
                print("  address lookup failed:", p["id"], error)
        checked, gone = max(p["checked"], old.get("checked", "")), old.get("gone", 0)
        result = "unknown" if offline else look(p["url"], p["proof"])
        if result == "seen":
            checked, gone = today.isoformat(), 0
        elif result == "gone":
            gone += 1
        else:
            gone = 0
        new_state[p["id"]] = {"address": p["address"], "at": at, "checked": checked, "gone": gone}
        unseen = (today - dt.date.fromisoformat(checked)).days
        reason = ("no position" if at is None else "page is gone" if gone >= GONE_RUNS
                  else f"not seen for {unseen} days" if end is None and unseen > KEEP_UNSEEN
                  else "starts later" if start and (start - today).days > AHEAD else None)
        print(f"  {p['id']:18} {result:8} checked {checked}  {'LEFT OUT: ' + reason if reason else 'ok'}")
        if reason:
            continue
        row = {k: p[k] for k in ("id", "name", "what", "address", "start", "end", "hours", "url", "fee") if k in p}
        out.append({**row, "lat": at[0], "lon": at[1], "checked": checked})
    return out, new_state


# --- Dutch events

TRAFFIC = re.compile(r"\bweg\b|gevolgen|rijstro|verkeer|beperk|afgeslo|afslui|parkeer|omleid|doorgang|toegang|extra info|bereikbaar|fietspad"
                     r"|stremming|drukte|bezoekers|hinder|vergunning|melding|onderhoud|opbouw|afbouw", re.I)
PRIVATE = re.compile(r"@|https?:|www\.|\bcontact|\bdhr\b|\bmevr\b|\bmw\b|\btel\b|\d{5,}|06[- ]?\d", re.I)

def title(kind, town, texts):
    """The event's own name, when a town filled one in: "Kermis Prinsenbeek 2027"."""
    for role, text in texts:
        text = re.sub(r"\s+", " ", text).strip(" .")
        if role == "warning" and 6 <= len(text) <= 60 and "," not in text and not TRAFFIC.search(text) and not PRIVATE.search(text) \
                and not re.match(r"wekelijkse|snuffelmarkt$|markt$|kermis$|braderie$|festival$|concert$", text, re.I):
            return text
    return f"{KINDS[kind]} in {town}"


def town_name(source):
    name = re.sub(r"^(gemeente|provincie)\s+", "", source, flags=re.I).strip()
    return {"'s-Gravenhage": "Den Haag"}.get(name, name)


def event_days(start, end):
    """First and last day, without the evening of setting up and the night of clearing away."""
    start, end = start.astimezone(AMSTERDAM), end.astimezone(AMSTERDAM)
    first, last = start.date(), end.date()
    if start.hour >= 20 and (end - start).total_seconds() > 6 * 3600 and first < last:
        first += dt.timedelta(days=1)
    if end.hour < 6 and last > first:
        last -= dt.timedelta(days=1)
    return first, last


def is_stall(days, today):
    """There four days a week or more: one stall with a fixed spot, which some towns file as a market."""
    soon = (today + dt.timedelta(days=14)).isoformat()
    return sum(first == last and first < soon for first, last in days) >= 8


def tag(element):
    return element.tag.rsplit("}", 1)[-1]


def when(text):
    return dt.datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", text).replace("Z", "+00:00"))


def dutch_events(stream, today):
    horizon, out, seen = today + dt.timedelta(days=AHEAD), [], set()
    for _, situation in ET.iterparse(stream):
        if tag(situation) != "situation":
            continue
        for record in situation:
            if tag(record) != "situationRecord" or not any(v.endswith("PublicEvent") for v in record.attrib.values()):
                continue
            def all_of(name, inside=record):
                return [e for e in inside.iter() if tag(e) == name]
            def text_of(name, inside=record):
                return next((e.text for e in all_of(name, inside) if e.text), None)
            kind = text_of("publicEventType")
            lat, lon = text_of("latitude"), text_of("longitude")
            source = next((v.text for s in all_of("sourceName") for v in all_of("value", s) if v.text), None)
            if kind not in KINDS or not lat or not lon or not source or situation.get("id") in seen:
                continue
            cause = " ".join(v.text or "" for c in all_of("causeDescription") for v in all_of("value", c))
            if re.search("kraam", cause, re.I):  # one food stall
                continue
            spans = [(text_of("startOfPeriod", p), text_of("endOfPeriod", p)) for p in all_of("validPeriod")]
            spans = [s for s in spans if all(s)] or [(text_of("overallStartTime"), text_of("overallEndTime"))]
            days = set()
            for a, b in spans:
                if not a or not b:
                    continue
                first, last = event_days(when(a), when(b))
                if today <= last and first <= horizon and (last - first).days <= LONGEST:
                    days.add((first.isoformat(), last.isoformat()))
            if not days or (kind == "market" and is_stall(days, today)):
                continue
            texts = [(text_of("commentType", c), v.text or "") for c in all_of("generalPublicComment") for v in all_of("value", c)]
            town = town_name(source)
            seen.add(situation.get("id"))
            out.append({"id": situation.get("id"), "kind": kind, "name": title(kind, town, texts), "town": town,
                        "lat": round(float(lat), 5), "lon": round(float(lon), 5), "days": sorted(days)[:MOST_DAYS]})
        situation.clear()
    return without_doubles(out)


def without_doubles(events):
    """One street fair can close several streets, each with its own line."""
    kept = []
    for e in sorted(events, key=lambda e: (e["days"], e["id"])):
        def same(k):
            near = math.hypot((k["lat"] - e["lat"]) * 111_320, (k["lon"] - e["lon"]) * 111_320 * math.cos(math.radians(e["lat"])))
            return k["kind"] == e["kind"] and k["days"][0] == e["days"][0] and (near < 400 or (near < 2_000 and k["name"] == e["name"]))
        if not any(same(k) for k in kept):
            kept.append(e)
    return kept


def together(permitted, closed):
    """City permits and closed streets in one list. The permit knows the event's name, so it wins."""
    def is_known(e):
        return any(math.hypot((p["lat"] - e["lat"]) * 111_320, (p["lon"] - e["lon"]) * 111_320 * math.cos(math.radians(e["lat"]))) < 400
                   and overlap(p["days"], e["days"]) for p in permitted)
    return permitted + [e for e in closed if not is_known(e)]


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    offline, feed = "--offline" in sys.argv, None
    if "--feed" in sys.argv:
        feed = sys.argv[sys.argv.index("--feed") + 1]
        args.remove(feed)
    out_dir, previous = args[0], args[1] if len(args) > 1 else None
    os.makedirs(out_dir, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc)
    today = now.astimezone(AMSTERDAM).date()

    def before(name, default):
        path = previous and os.path.join(previous, name)
        if path and os.path.exists(path):
            with open(path) as fh:
                return json.load(fh)
        return default

    with open(os.path.join(HERE, "popups.json")) as fh:
        entries = json.load(fh)
    assert len({p["id"] for p in entries}) == len(entries), "two pop-ups with the same id"
    print("Pop-ups:")
    known = before("state.json", {})
    if not known.get("permits"):  # the first run: what was read on 28 December 2026, so it doesn't have to read 2,400 notices
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "first_permits.json")) as fh:
            known["permits"] = json.load(fh)
    shops, state = popups(entries, known, today, offline)
    print("City permits:")
    permitted, state["permits"] = ([], known.get("permits", {})) if offline else permits(known.get("permits", {}), today, AHEAD, fetch, PRIVATE)

    try:
        if feed is None:
            feed = os.path.join(out_dir, "feed.tmp")
            with open(feed, "wb") as fh:
                fh.write(fetch(FEED, 300))
        with gzip.open(feed) as stream:
            events = dutch_events(stream, today)
        if len(events) < FEWEST_EVENTS:
            raise ValueError(f"only {len(events)} events")
    except Exception as error:
        # The app drops days that are over by itself, so the last good list stays useful.
        print("NDW feed failed, keeping the last list:", error)
        events = [e for e in before("events.json", {}).get("events", []) if "permit" not in e]
        if not events:
            raise
    finally:
        temporary = os.path.join(out_dir, "feed.tmp")
        if os.path.exists(temporary):
            os.remove(temporary)

    events = together(permitted, events)
    built = now.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    print("Other countries:")
    squares = [] if offline else abroad.write(out_dir, previous, today, built, fetch)
    for name, content in (("events.json", {"v": 1, "built": built, "popups": shops, "events": events, "squares": squares}), ("state.json", state)):
        with open(os.path.join(out_dir, name), "w") as fh:
            json.dump(content, fh, ensure_ascii=False, separators=(",", ":"))
    print(len(shops), "pop-ups,", len(events), "events of which", len(permitted), "from permits,", os.path.getsize(os.path.join(out_dir, "events.json")) // 1000, "kB")


if __name__ == "__main__":
    main()
