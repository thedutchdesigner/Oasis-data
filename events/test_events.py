"""Checks of the rules in build_events.py that go wrong quietly. Run: python3 events/test_events.py"""
import datetime as dt, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_events as b

day = dt.date.fromisoformat
utc = lambda text: b.when(text)

# The evening of setting up and the night of clearing away don't count.
assert b.event_days(utc("2027-06-29T22:01:00Z"), utc("2027-07-07T10:00:00Z")) == (day("2027-06-30"), day("2027-07-07"))
assert b.event_days(utc("2026-12-31T19:00:00Z"), utc("2027-01-01T03:00:00Z")) == (day("2027-01-01"), day("2027-01-01"))
assert b.event_days(utc("2027-01-30T13:00:00Z"), utc("2027-01-30T23:30:00Z")) == (day("2027-01-30"), day("2027-01-30"))

# Only an event's own name is used, never traffic notes or people.
assert b.title("funfair", "Breda", [("internalNote", "Markt."), ("warning", "Kermis Prinsenbeek 2027.")]) == "Kermis Prinsenbeek 2027"
for text in ["Weg dicht in beide richtingen", "Contact dhr. Jansen", "Bel 0612345678", "x@y.nl", "Extra info: iets"]:
    assert b.title("market", "Ede", [("warning", text)]) == "Market in Ede", text

# Pop-ups: over, not seen for too long, page gone three times.
today = day("2027-02-10")
shop = {"id": "a", "name": "A", "what": "Hats", "address": "Straat 1, Ede", "country": "nl", "url": "https://example.com", "proof": "x",
        "lat": 52.0, "lon": 5.6, "checked": "2027-02-01"}
def shown(answer="unknown", state=None, **change):
    b.look = lambda url, proof: answer
    rows, new = b.popups([{**shop, **change}], state or {}, today)
    return len(rows), new.get("a")
assert shown()[0] == 1
assert shown(end="2027-02-09")[0] == 0 and shown(end="2027-02-10")[0] == 1
assert shown(checked="2027-01-01")[0] == 0 and shown(checked="2027-01-01", end="2027-03-01")[0] == 1
assert shown("seen", checked="2027-01-01") == (1, {"address": shop["address"], "at": [52.0, 5.6], "checked": "2027-02-10", "gone": 0})
assert shown("gone", {"a": {"address": shop["address"], "gone": 1}})[0] == 1
assert shown("gone", {"a": {"address": shop["address"], "gone": 2}})[0] == 0
assert shown(start="2027-06-01")[0] == 0

# One fair over several streets is one event; four or more days a week is a stall.
row = {"id": "1", "kind": "fair", "name": "Street fair in Ede", "town": "Ede", "lat": 52.0, "lon": 5.6, "days": [("2027-02-12", "2027-02-12")]}
assert len(b.without_doubles([row, {**row, "id": "2", "lat": 52.001}, {**row, "id": "3", "lat": 52.1}])) == 2
week = lambda step, n: {((today + dt.timedelta(days=i * step)).isoformat(),) * 2 for i in range(n)}
assert b.is_stall(week(1, 14), today) and not b.is_stall(week(7, 5), today)
print("ok")
