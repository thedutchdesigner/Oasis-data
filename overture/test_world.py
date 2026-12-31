"""Checks for world.py. Run: python3 overture/test_world.py"""
import json
import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import world  # noqa: E402

THIS_YEAR = str(time.gmtime().tm_year)


class World(unittest.TestCase):
    def test_japan(self):
        name, tags = world.japanese_place("aed", {"名称": "市役所", "設置位置": "1階", "利用可能曜日": "月火水木金", "開始時間": "8:30", "終了時間": "17:15"}, "大分市")
        self.assertEqual((name, tags["defibrillator:location"], tags["opening_hours"], tags["operator"]),
                         ("市役所", "市役所, 1階", "Mo-Fr 08:30-17:15", "大分市"))
        self.assertIsNone(world.japanese_place("aed", {"名称": "公用車"}, "大分市"))
        self.assertIsNone(world.japanese_place("aed", {"名称": "本社", "備考": "外部利用不可"}, "大分市"))
        _, tags = world.japanese_place("toilets", {"名称": "公園", "車椅子使用者用トイレ有無": "有", "利用可能時間特記事項": "24時間利用可能"}, "大分市")
        self.assertEqual(tags, {"amenity": "toilets", "fee": "no", "wheelchair": "yes", "opening_hours": "24/7", "operator": "大分市"})

    def test_japanese_hours_with_exceptions_stay_out(self):
        self.assertIsNone(world.japanese_hours("月火水木金", "8:30", "17:15", "日・祝日、12/29～1/3は利用不可"))
        self.assertIsNone(world.japanese_hours("平日", "8:30", "17:15"))
        self.assertEqual(world.japanese_hours("毎日", "0:00", "23:59"), "24/7")
        self.assertEqual(world.japanese_hours("毎日", "0:00:00", "0:00:00"), "24/7")

    def test_japanese_encodings(self):
        for encoding in ("utf-8-sig", "cp932", "utf-16"):
            self.assertEqual(world.table("名称 ,緯度\r\n公園,35.1\r\n".encode(encoding)), [{"名称": "公園", "緯度": "35.1"}])

    def test_israel(self):
        row = {"locationName": "קופת חולים", "locationOpenAllDay": "True", "updatedAt": f"{THIS_YEAR}-01-01", "origin": "מקור המידע", "contactPhone": "050"}
        tags = world.israeli_place(row)
        self.assertEqual((tags["opening_hours"], tags["attribution"]), ("24/7", "מקור המידע"))
        self.assertNotIn("050", json.dumps(tags))
        self.assertIsNone(world.israeli_place({**row, "locationDescription": "בית פרטי. במקרה חירום נא להתקשר"}))
        self.assertIsNone(world.israeli_place({**row, "locationName": "אמבולנס"}))
        self.assertIsNone(world.israeli_place({**row, "updatedAt": "2018-11-02"}))

    def test_taiwan(self):
        def place(name, kind, free=None, fee=""):
            return world.taiwanese_place({"AttractionName": name, "AttractionClasses": [kind], "ServiceStatus": 1, "IsPublicAccess": 1,
                                          "IsAccessibleForFree": free, "FeeInfo": fee})
        self.assertEqual(place("關山天后宮", 4)[1]["historic"], "temple")
        self.assertEqual(place("關西天主堂", 4)[1]["historic"], "church")
        self.assertEqual(place("新竹市美術館", 25, 1), ("museums", {"tourism": "museum", "fee": "no"}))
        self.assertIsNone(place("新竹市美術館", 25))
        self.assertIsNone(place("關山天后宮", 4, 0))
        self.assertIsNone(place("關山天后宮", 4, None, "每人50元"))

    def test_hong_kong(self):
        block = ("<map><mapID>1</mapID><map_type>toilet</map_type><name_e>A &amp; B Bathhouse</name_e><address_e>X</address_e>"
                 "<openHr_e>24 hours</openHr_e><map_coordinate>22.28,114.15</map_coordinate><remarks_e>{}</remarks_e></map>")
        self.assertEqual(list(world.hong_kong_toilets(block.format("N/A"))), [("1", 22.28, 114.15, "A & B Bathhouse", "X", "24 hours")])
        self.assertEqual(list(world.hong_kong_toilets(block.format("Suspension Period: 6 March 2024 - 14 January 2027"))), [])
        water = {"Service Hours (From)": "00:00", "Service Hours (To)": "24:00:00", "Type of Water Dispenser": "Bottle-filling type"}
        self.assertEqual(world.hong_kong_water(water), {"amenity": "drinking_water", "bottle": "yes", "opening_hours": "24/7"})
        self.assertIsNone(world.hong_kong_water({**water, "Remarks": "For use by venue / facility hirers"}))
        wrapped = '"Name,Address"\r\n"Park,""1 Road, Town"""\r\n'.encode("utf-16")
        self.assertEqual(world.quoted_table(wrapped), [{"Name": "Park", "Address": "1 Road, Town"}])

    def test_great_britain(self):
        shape = b"GP\x00\x03" + struct.pack("<i4d", 27700, 530000, 530060, 180000, 180080) + b"rest"
        self.assertEqual(world.middle(shape), (530030, 180040, 50))


if __name__ == "__main__":
    unittest.main()
