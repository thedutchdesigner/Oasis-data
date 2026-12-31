"""Checks for europe.py. Run: python3 overture/test_europe.py"""
import json
import os
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import europe  # noqa: E402


def french(name, kind, description=""):
    return europe.french_place({"Nom_du_POI": name, "Categories_de_POI": f"https://x/core#{kind}|https://x/core#PlaceOfInterest",
                                "Description": description})


def danish(code, **more):
    return europe.danish_place({"statuskode": 3, "off_kode": 1, "facil_ty_k": code, **more})


class Europe(unittest.TestCase):
    def test_france(self):
        self.assertEqual(french("Aire de pique-nique du Lac", "PicnicArea")[0], "picnic")
        self.assertEqual(french("Aire de stationnement camping-car", "CamperVanArea")[0], "overnight")
        self.assertIsNone(french("Flower Camping La Guichardière", "CamperVanArea"))
        self.assertIsNone(french("Borne parking", "CamperVanArea", "Vidange des eaux usées"))
        self.assertIsNone(french("Laser Game Warriors", "PlayArea"))
        self.assertIsNone(french("Boîte à livres", "Library"))
        self.assertIsNone(french("VASE DE SEVRES", "PointOfView"))

    def test_french_water_must_be_drinkable(self):
        self.assertEqual(french("Point d'eau potable", "WaterSource")[0], "water")
        for text in ("Eau non potable", "Fontaine, eau pas potable", "Fontaine du village"):
            self.assertIsNone(french(text, "WaterSource"))

    def test_finland_keeps_only_places_for_everyone(self):
        def place(code, free, owner="city"):
            return europe.finnish_place({"type": {"type-code": code}, "owner": owner, "properties": {"free-use?": free}})
        self.assertEqual(place(1340, True)[1]["fee"], "no")
        self.assertNotIn("fee", place(1340, None)[1])
        self.assertIsNone(place(1340, False))
        self.assertIsNone(place(1340, None, "registered-association"))
        self.assertIsNone(place(1370, None))

    def test_denmark(self):
        self.assertEqual(danish(1012, betaling="Nej", doegnaab="Ja", handicap="Handicapegnet")[1],
                         {"amenity": "toilets", "fee": "no", "opening_hours": "24/7", "wheelchair": "yes"})
        self.assertIsNone(danish(1012, betaling="Ja"))
        self.assertIsNone(danish(1402))  # a hitchhiking stop
        self.assertIsNone(danish(1222, beskrivels="Vandpost på kirkegården"))
        self.assertIsNone(europe.danish_place({"statuskode": 1, "off_kode": 1, "facil_ty_k": 1012}))

    def test_south_tyrol_only_cc0(self):
        item = {"TagIds": ["wcs"], "LicenseInfo": {"License": "CC0", "ClosedData": False}, "Detail.de.Title": "WC"}
        self.assertEqual(europe.tyrol_place(item)[0], "toilets")
        self.assertIsNone(europe.tyrol_place({**item, "LicenseInfo": {"License": "Closed", "ClosedData": True}}))
        self.assertIsNone(europe.tyrol_place({**item, "TagIds": ["bread and baked goods"], "Detail.de.Title": "Despar Schuster"}))

    def test_only_new(self):
        body = {"v": 1, "c": {"toilets": [["n1", 4600000, 999950, "", {}, 0]], "camping": [["n2", 4650000, 1050000, "", {}, 0]],
                              "water": [["x:9", 4640000, 1040000, "", {}, 0]]}}
        packed = zlib.compressobj(9, zlib.DEFLATED, -15)
        cell = packed.compress(json.dumps(body).encode()) + packed.flush()

        folder = tempfile.mkdtemp()
        os.mkdir(os.path.join(folder, "cells"))
        with open(os.path.join(folder, "index.json"), "w") as fh:
            json.dump({"cells": {"46_9": 1}}, fh)
        with open(os.path.join(folder, "cells", "46_9.bin"), "wb") as fh:
            fh.write(cell)
        rows = [("toilets", "x:1", 46.0, 10.0003, "", {}),       # 62 m away, across the edge of a square
                ("toilets", "x:2", 46.01, 10.0, "", {}),         # new
                ("toilets", "x:3", 46.0101, 10.0, "", {}),       # the same one again
                ("overnight", "x:4", 46.5005, 10.5, "", {}),     # at a campsite Oasis has
                ("water", "x:9", 46.4, 10.4, "", {})]            # its own place from last week stays
        kept = [r[1] for r in europe.only_new(rows, "x", [europe.published(folder)])]
        self.assertEqual(kept, ["x:2", "x:9"])


if __name__ == "__main__":
    unittest.main()
