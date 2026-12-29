"""Which shops are boutiques: small independent shops that we can say something about.

OpenStreetMap has no tag for that. A shop counts when
  - it has a name and isn't a brand or chain (its own tags, chains.txt and chains_extra.txt),
  - it isn't a repair shop, a souvenir shop, an outlet, workwear and so on, going by its name,
  - we know its opening hours, website or Instagram. Without those there's nothing to show.

chains.txt comes from the name-suggestion-index (BSD-3-Clause, github.com/osmlab/name-suggestion-index):
`npm pack name-suggestion-index`, unpack it, then `python3 boutiques.py package/dist/json/nsi.min.json`.
"""
import json, os, re, sys, unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
FASHION, VINTAGE, JEWELLERY, SHOES, HOME = "fashion", "vintage", "jewellery", "shoes", "home"
# The kind, as the app reads it from the packs.
KIND_TAG, ADDRESS_TAG = "wf:shop", "wf:address"
KINDS = {"boutique": FASHION, "clothes": FASHION, "fashion_accessories": FASHION, "second_hand": VINTAGE,
         "jewelry": JEWELLERY, "shoes": SHOES, "bag": SHOES, "leather": SHOES,
         "gift": HOME, "interior_decoration": HOME}
SECOND_HAND = re.compile(r"\bvintage\b|second.?hand|2nd.?hand|pre.?loved|\bretro\b|friperie|tweedehands", re.I)
OTHER = re.compile(r"souven|\btabak|tobacco|tourist|\btours?\b|outlet|factory|museum|supermar|"
                   r"schuhmacher|schuhservice|schoenmaker|shoe ?repair|cordonnerie|calzolaio|zapater|ortho|"
                   r"reinigung|dry ?clean|laundr|stomerij|schneiderei|tailor|alteration|"
                   r"berufskleidung|berufsbekleidung|workwear|bedrijfskleding|uniform|"
                   r"brocken|\bbrocki|brockito|kringloop|flohmarkt|flohmi|flohstube|charity|caritas|oxfam|"
                   r"ballon|party ?shop|meditat|\bzoo ?shop|messer|edelmetall|kaufen?gold|head ?shop|\boptik|sportswear", re.I)
NOT_CLOTHES = re.compile(r"\b(workwear|costumes?|sports?|uniforms?|school)\b")
LINKS = ("website", "contact:website", "url")

def plain(name):
    name = unicodedata.normalize("NFKD", name.lower().replace("ß", "ss").replace("&", "and"))
    return "".join(c for c in name if c.isalnum())

def read_names(file):
    with open(os.path.join(HERE, file), encoding="utf-8") as fh:
        return {plain(line) for line in fh if line.strip() and not line.startswith("#")} - {""}

CHAINS = read_names("chains.txt") | read_names("chains_extra.txt")

def instagram(tags):
    """The account as a link, or None. It's written as a name, with an @, or as a link."""
    text = (tags.get("contact:instagram") or tags.get("instagram") or "").split(";")[0].strip()
    account = re.fullmatch(r"(?:(?:https?://)?(?:www\.)?instagram\.com/)?@?([A-Za-z0-9._]{1,30})/?(?:\?.*)?", text)
    return f"https://www.instagram.com/{account[1]}/" if account else None

def kind(tags):
    """What sort of boutique it is, or None when it isn't one."""
    name, shop = tags.get("name", ""), KINDS.get(tags.get("shop"))
    if not name or not shop or tags.get("brand") or tags.get("brand:wikidata"):
        return None
    if plain(name) in CHAINS or OTHER.search(name) or NOT_CLOTHES.search(tags.get("clothes", "")):
        return None
    if not tags.get("opening_hours") and not any(tags.get(k) for k in LINKS) and not instagram(tags):
        return None
    # Second-hand shops sell anything. Only those that sell clothes, or call themselves vintage, are boutiques.
    if shop == VINTAGE and not tags.get("clothes") and tags.get("second_hand") != "clothes" and not (
            SECOND_HAND.search(name) or re.search(r"cloth|kleid|kleding|mode|fashion|boutique|boudoir", name, re.I)):
        return None
    if shop in (FASHION, SHOES):
        if tags.get("second_hand") in ("yes", "only") or "vintage" in tags.get("clothes", "") or SECOND_HAND.search(name):
            return VINTAGE
    return shop

def details(tags):
    """Extra tags for the app: the kind, the address, and links under one name."""
    out = {KIND_TAG: kind(tags)}
    street = " ".join(filter(None, [tags.get("addr:street"), tags.get("addr:housenumber")]))
    if tags.get("addr:street"):
        city = " ".join(filter(None, [tags.get("addr:postcode"), tags.get("addr:city")]))
        out[ADDRESS_TAG] = ", ".join(filter(None, [street, city]))
    if not tags.get("website") and tags.get("contact:website"):
        out["website"] = tags["contact:website"]
    if not tags.get("phone") and tags.get("contact:phone"):
        out["phone"] = tags["contact:phone"]
    if account := instagram(tags):
        out["contact:instagram"] = account
    if tags.get("clothes"):
        out["clothes"] = tags["clothes"]
    return out

def main():
    brands = json.load(open(sys.argv[1], encoding="utf-8"))["nsi"]
    names = {}
    for shop in ["clothes", "shoes", "jewelry", "gift", "interior_decoration", "bag", "fashion_accessories", "boutique",
                 "second_hand", "charity", "leather", "watches", "houseware", "department_store", "sports", "outdoor", "variety_store"]:
        for item in brands.get("brands/shop/" + shop, {}).get("items", []):
            tags = item["tags"]
            for name in [item["displayName"], tags.get("name", ""), tags.get("brand", ""), *item.get("matchNames", [])]:
                if len(plain(name)) > 2:
                    names.setdefault(plain(name), name.strip())
    with open(os.path.join(HERE, "chains.txt"), "w", encoding="utf-8") as fh:
        fh.write("# Made by boutiques.py from the name-suggestion-index. Add missing ones to chains_extra.txt.\n")
        fh.writelines(n + "\n" for n in sorted(names.values(), key=str.lower))

if __name__ == "__main__":
    main()
