"""python3 packs/test_boutiques.py"""
import unittest
from boutiques import FASHION, HOME, JEWELLERY, SHOES, VINTAGE, details, kind

def shop(name, what="clothes", **tags):
    return {"name": name, "shop": what, "opening_hours": "Mo-Sa 10:00-18:00", **{k.replace("__", ":"): v for k, v in tags.items()}}

class Boutiques(unittest.TestCase):
    def test_kinds(self):
        for tags, want in [
            (shop("Rauw Store"), FASHION), (shop("Marbles Vintage"), VINTAGE), (shop("Bis", second_hand="only"), VINTAGE),
            (shop("Oogst", "jewelry"), JEWELLERY), (shop("Smaak", "bag"), SHOES), (shop("Leeelijker", "gift"), HOME),
            (shop("Zipper Vintage Clothing", "second_hand"), VINTAGE)]:
            self.assertEqual(kind(tags), want, tags)

    def test_left_out(self):
        for tags in [
            shop("FILIPPA K"), shop("Fjäll Räven"), shop("Zadig & Voltaire"), shop("Any", brand="Any"), shop("Any", brand__wikidata="Q1"),
            shop("Baba Souvenir Shop", "gift"), shop("Guerini Schuhservice", "shoes"), shop("Fuss Orthopädie Feldmann", "shoes"),
            shop("Brockenhaus", "second_hand"), shop("Radio Shop", "second_hand"), shop("Spilag Berufskleidung"),
            shop("Bakker", "bakery"), {"shop": "clothes", "opening_hours": "24/7"},
            {"name": "Maison Rika", "shop": "clothes", "addr:street": "Oude Spiegelstraat"}]:
            self.assertIsNone(kind(tags), tags)

    def test_details(self):
        got = details(shop("Ou", addr__street="Kerkstraat", addr__housenumber="1", addr__postcode="1017 GA", addr__city="Amsterdam",
                           contact__instagram="@ou.store", contact__website="https://ou.example"))
        self.assertEqual(got["wf:address"], "Kerkstraat 1, 1017 GA Amsterdam")
        self.assertEqual(got["contact:instagram"], "https://www.instagram.com/ou.store/")
        self.assertEqual(got["website"], "https://ou.example")
        self.assertEqual(details(shop("A", contact__instagram="https://instagram.com/a_b/?hl=nl"))["contact:instagram"], "https://www.instagram.com/a_b/")
        self.assertNotIn("contact:instagram", details(shop("A", contact__instagram="see our page!")))

if __name__ == "__main__":
    unittest.main()
