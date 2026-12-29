"""Checks of the rules in build_events.py that go wrong quietly. Run: python3 events/test_events.py"""
import datetime as dt, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_events as b, permits as p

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

# City permits: every city writes them in its own way.
amsterdam = ("Verleend: het houden van evenement Upload_Stoffenbeurs ter hoogte van Plein 1 in Amsterdam Datum van: {} Datum t/m: {} Tijd van: 10:00 "
             "Tijd tot: {} Bezoekers drukste moment: {} Activiteiten: {} Verzonden naar aanvrager op: 12-10-2026 Kenmerk gemeente: Z/26/1 Het besluit")
granted = "Besluit evenementenvergunning Verleend ter hoogte van Plein 1"
def read(first="31-12-2026", last="31-12-2026", end="16.30", visitors=250, about="Stoffen", title=granted):
    return p.read("Amsterdam", title, amsterdam.format(first, last, end, visitors, about))
def wanted(e): return p.is_wanted(e, b.PRIVATE)
e = read()
assert (e["name"], e["days"], e["time"], e["status"], e["case"]) == ("Stoffenbeurs", [(day("2026-12-31"),) * 2], ["10:00", "16:30"], "granted", "Z/26/1") and wanted(e)
assert read(last="01-01-2027", end="01:00")["days"] == [(day("2026-12-31"),) * 2]  # the night after
assert not wanted(read(last="30-12-2027")) and not wanted(read(visitors=20)) and not wanted(read(about="Diner voor genodigden"))
assert read(title="Besluit evenementenvergunning Geweigerd ter hoogte van Plein 1")["status"] == "off"
e = p.read("Rotterdam", "Kerstmarkt", "Bijzonderheden Verleend het houden van een evenement bij Plein te Rotterdam Datum: zaterdag 12 december 2026 van 12:00 uur "
           "tot 18:00 uur zondag 13 december 2026 van 12:00 uur tot 18:00 uur Kenmerk: 1-AVR26 Voor")
assert (e["days"], e["status"]) == ([(day("2026-12-12"), day("2026-12-13"))], "granted")
e = p.read("Utrecht", "", "zaaknummer: GU-1 Algemene kenmerken van het evenement: Naam evenement: Lichtjesavond Locatie: Park te Utrecht Data en tijden evenement : "
           "Van 31 januari 2027 18:00 uur tot 31 januari 2027 20:00 uur Opbouw op 30 januari 2027")
assert (e["name"], e["days"], e["time"], e["status"]) == ("Lichtjesavond", [(day("2027-01-31"),) * 2], ["18:00", "20:00"], "applied")
def hague(line): return p.read("'s-Gravenhage", "", f"Algemene informatie {line} Ons kenmerk: VTH1 Stadsdeel")
assert hague("Wijnfestival van 9 tot en met 11 april 2027")["days"] == [(day("2027-04-09"), day("2027-04-11"))]
assert hague("B - Winterfeest op 28 december 2026 tot en met 3 januari 2027")["days"] == [(day("2026-12-28"), day("2027-01-03"))]
assert p.hours("12:00 uur tot 18:00 uur 13 december van 12:00 uur tot 18:00") == (["12:00", "18:00"], 2) and p.hours("10:00 tot 12:00, 13:00 tot 15:00")[0] is None
several = "zaaknummer: GU-1 Naam evenement: Feestweek Locatie: Park Data en tijden evenement Van 4 juli 2027 12:00 uur tot 6 juli 2027 18:00 uur Opbouw"
assert p.read("Utrecht", "", several)["time"] is None  # the first and the last hour
e = p.read("Utrecht", "", several.replace("4 juli 2027 12:00", "31 december 2026 17:00").replace("6 juli 2027 18:00", "1 januari 2027 01:00"))
assert (e["days"], e["time"]) == ([(day("2026-12-31"),) * 2], ["17:00", "01:00"])
assert p.tidy("KD - nieuwjaarsduik sloterplas amsterdam") == "Nieuwjaarsduik sloterplas Amsterdam" and p.tidy("CHINESE NEW YEAR 2027") == "Chinese New Year 2027"
assert hague("Wijnfestival op 9 april 2027")["name"] == "Wijnfestival" and hague("Zonder datum") is None
assert not wanted(hague("Straatfeest Lindestraat op 9 april 2027")) and not wanted(hague("Bruiloft op 9 april 2027"))
assert read(about="De tuin gratis bekijken")["free"] and not read(about="Live muziek en gratis drankjes")["free"]

# Applied for, then granted: once. Then withdrawn: gone.
notice = {"city": "Utrecht", "case": "1", "date": "2027-01-01", "status": "applied", "name": "Lichtjesavond", "days": [["2027-02-12", "2027-02-12"]],
          "time": None, "lat": 52.0, "lon": 5.1, "url": "https://example.com"}
answer = {**notice, "date": "2027-02-01", "status": "granted"}
assert [x["permit"] for x in p.listed({"a": notice}, today, 60)] == ["applied"]
assert [x["permit"] for x in p.listed({"a": notice, "b": answer, "c": 0}, today, 60)] == ["granted"]
assert p.listed({"a": notice, "b": {"city": "Utrecht", "case": "1", "date": "2027-02-01", "status": "off"}}, today, 60) == []
assert p.listed({"a": notice}, day("2027-02-13"), 60) == []

# The same event in both sources is listed once, with the permit's name.
permitted = p.listed({"a": notice}, today, 60)
assert b.together(permitted, [{**row, "lat": 52.001, "lon": 5.1}, row]) == permitted + [row]
print("ok")
