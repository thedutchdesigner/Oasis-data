"""Checks of the rules in abroad.py. Run: python3 events/test_abroad.py"""
import datetime as dt
import abroad as a

today = dt.date(2027, 1, 10)
assert a.soon([("2027-01-01", "2027-12-31"), ("2027-01-09", "2027-01-09"), ("2027-01-08", "2027-01-12"), ("2027-04-01", "2027-04-01")], today) == {("2027-01-08", "2027-01-12")}
assert a.clean("MARCHÉ DE NOËL &amp; PATINOIRE") == "Marché de noël & patinoire" and a.clean("Fado (Kopie)") == "Fado" and len(a.clean("mot " * 60)) <= 90
assert a.link("https://a.fr/x") and not a.link("a.fr") and not a.link("javascript:x")
assert a.hours("18:00 - 20:30") == ["18:00", "20:30"] and a.hours("9:00") == ["09:00"] and a.hours("10:00-12:00, 14:00-16:00") == []
assert a.french_kind({"CulturalEvent", "Festival"}, "Thé dansant") == "other" and a.french_kind({"Concert"}, "Duo") == "music"
assert a.french_kind({"Market"}, "Marché de Noël") == "winter market"

head = "Nom_du_POI,Categories_de_POI,Latitude,Longitude,Code_postal_et_commune,Periodes_regroupees,Contacts_du_POI,URI_ID_du_POI\n"
row = "{},http://x/core#{},48.8,2.3,75001#Paris,2027-01-{}<->2027-01-{},X#https://x.fr/,https://data/23/{}\n"
rows = head + row.format("Concert A", "Concert", 12, 12, "aaa") + row.format("Concert A", "Concert", 13, 13, "bbb") + row.format("Visite", "Product", 12, 12, "ccc") \
     + row.format("Don du sang", "SocialEvent", 12, 12, "ddd")
found = a.together(a.france(None, today, rows.encode()), today)
assert [(e["name"], e["days"], e["town"], e["url"]) for e in found] == [("Concert A", [("2027-01-12",) * 2, ("2027-01-13",) * 2], "Paris", "https://x.fr/")]

# Basque venues: only when it's clear which one.
venues = [[["Teatro Campos Elíseos Antzokia"], 43.262, -2.937], [["Biblioteca de Deusto"], 43.27, -2.95], [["Biblioteca de Begoña"], 43.26, -2.91],
          [["Dabadaba"], 43.32, -1.97], [["Udal Liburutegia"], 43.25, -2.93]]
def at(name): return a.venue([name], "Bilbao", (43.26, -2.93), venues)
assert at("Teatro Campos Elíseos") == [43.262, -2.937] and at("Biblioteca de Deusto") == [43.27, -2.95]
assert at("Biblioteca") is None and at("Dabadaba") is None and at("Biblioteca de Bilbao") is None and at("Prime Video") is None

def day(text): return dt.date.fromisoformat(text)
assert a.runs([day("2027-01-12"), day("2027-01-13"), day("2027-01-20")]) == [("2027-01-12",) * 2, ("2027-01-13",) * 2, ("2027-01-20",) * 2]
assert a.runs([day("2027-01-12") + dt.timedelta(days=n) for n in range(5)]) == [("2027-01-12", "2027-01-16")]
def show(n, name, venue, price): return f'<event id="{n}"><titlee>{name}</titlee><cat2>inc4sc1</cat2><predateE>12/01/2027 (Tue) 19:30</predateE><venueid>{venue}</venueid><pricee>{price}</pricee><urle>https://www.urbtix.hk/</urle></event>'
files = ["<events>" + show(1, "Recital", 7, "Free admission") + show(2, "Dance Class", 7, "") + show(3, "Duo", 8, "$75") + show(4, "Trio", 9, "") + "</events>",
         '<venues><venue id="7"><venuee>City Hall</venuee><latitude>22.28</latitude><longitude>114.16</longitude></venue><venue id="8"><venuee>Library</venuee>'
         '<latitude></latitude><longitude></longitude></venue><venue id="9"><venuee>Venues in a district</venuee><latitude></latitude><longitude></longitude></venue></venues>',
         "<d>" + "".join(f'<event id="{n}"><indate>20270112</indate><indate>20990101</indate></event>' for n in (1, 2, 3, 4)) + "</d>"]
found = a.hongkong(None, today, files, {"8": ["Library", 22.3, 114.2]})
assert [(e["name"], e["lat"], e.get("fee"), e["note"], e.get("url")) for e in found] == [("Recital", 22.28, "no", "Starts at 19:30. City Hall", None), ("Duo", 22.3, None, "Starts at 19:30. Library", None)]

one = {"id": "st-1", "source": "st", "kind": "other", "name": "Same", "town": "X", "lat": 46.1, "lon": 11.1, "days": [("2027-01-12", "2027-01-12")], "time": ["10:00", "11:00"]}
two = a.together([one, {**one, "days": [("2027-01-13", "2027-01-13")], "time": ["12:00", "13:00"]}], today)
assert len(two) == 1 and "time" not in two[0] and len(two[0]["days"]) == 2
assert a.square(-0.5, -73.6) == "-1_-74"
print("ok")
