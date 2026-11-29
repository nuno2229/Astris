"""Well-known shops and services (v0.2.0): a built-in badge colour for each, and the website a real logo may be
fetched from when a household owner turns on "Merchant logos" (Uses internet). Works offline without the logos.

The brand is worked out from the cleaned merchant name/key only. Logos are only ever fetched for a brand in this
list (fixed domains), never for an address taken from statement text.
"""
import re

# slug -> (display name, website for the logo, badge colour, aliases matched against merchant name/key words)
BRANDS: dict[str, tuple[str, str, str, tuple[str, ...]]] = {
    "tesco": ("Tesco", "www.tesco.com", "#00539f", ("tesco",)),
    "sainsburys": ("Sainsbury's", "www.sainsburys.co.uk", "#f06c00", ("sainsbury", "sainsburys", "sainsbury's")),
    "asda": ("Asda", "www.asda.com", "#5f9b2d", ("asda",)),
    "aldi": ("Aldi", "www.aldi.co.uk", "#00205b", ("aldi",)),
    "lidl": ("Lidl", "www.lidl.co.uk", "#0050aa", ("lidl",)),
    "morrisons": ("Morrisons", "www.morrisons.com", "#00563f", ("morrisons", "wm morrison")),
    "waitrose": ("Waitrose", "www.waitrose.com", "#5c8a2d", ("waitrose",)),
    "ocado": ("Ocado", "www.ocado.com", "#4d2178", ("ocado",)),
    "coop": ("Co-op", "www.coop.co.uk", "#00b1e7", ("co-op", "coop", "co op")),
    "iceland": ("Iceland", "www.iceland.co.uk", "#d2232a", ("iceland",)),
    "costco": ("Costco", "www.costco.co.uk", "#005daa", ("costco",)),
    "mands": ("M&S", "www.marksandspencer.com", "#000000", ("m&s", "marks", "marks & spencer", "marks and spencer")),
    "costa": ("Costa", "www.costa.co.uk", "#6d1f37", ("costa",)),
    "pret": ("Pret", "www.pret.co.uk", "#862633", ("pret", "pret a manger")),
    "starbucks": ("Starbucks", "www.starbucks.co.uk", "#00704a", ("starbucks",)),
    "greggs": ("Greggs", "www.greggs.co.uk", "#00558f", ("greggs",)),
    "mcdonalds": ("McDonald's", "www.mcdonalds.com", "#da291c", ("mcdonalds", "mcdonald's", "mcdonald")),
    "nandos": ("Nando's", "www.nandos.co.uk", "#d31245", ("nandos", "nando's")),
    "deliveroo": ("Deliveroo", "deliveroo.co.uk", "#00ccbc", ("deliveroo", "roofoods")),
    "justeat": ("Just Eat", "www.just-eat.co.uk", "#ff8000", ("just eat", "justeat", "just-eat")),
    "ubereats": ("Uber Eats", "www.ubereats.com", "#06c167", ("uber eats", "ubereats")),
    "wagamama": ("Wagamama", "www.wagamama.com", "#e2001a", ("wagamama",)),
    "kfc": ("KFC", "www.kfc.co.uk", "#a3080c", ("kfc",)),
    "dominos": ("Domino's", "www.dominos.co.uk", "#006491", ("dominos", "domino's")),
    "pizzaexpress": ("Pizza Express", "www.pizzaexpress.com", "#00263e", ("pizza express", "pizzaexpress")),
    "tfl": ("TfL", "tfl.gov.uk", "#000f9f", ("tfl", "transport for london")),
    "trainline": ("Trainline", "www.thetrainline.com", "#01c3a7", ("trainline",)),
    "uber": ("Uber", "www.uber.com", "#000000", ("uber",)),
    "shell": ("Shell", "www.shell.co.uk", "#dd1d21", ("shell",)),
    "esso": ("Esso", "www.esso.co.uk", "#ed1b2d", ("esso",)),
    "bp": ("BP", "www.bp.com", "#009b00", ("bp",)),
    "octopus": ("Octopus Energy", "octopus.energy", "#5840ff", ("octopus", "octopus energy")),
    "britishgas": ("British Gas", "www.britishgas.co.uk", "#0a7ec2", ("british gas",)),
    "edf": ("EDF", "www.edfenergy.com", "#ff5716", ("edf",)),
    "eon": ("E.ON", "www.eonenergy.com", "#ea1c0a", ("eon", "e.on")),
    "ovo": ("OVO", "www.ovoenergy.com", "#0a9828", ("ovo",)),
    "thameswater": ("Thames Water", "www.thameswater.co.uk", "#005eb8", ("thames water",)),
    "bt": ("BT", "www.bt.com", "#5514b4", ("bt",)),
    "virginmedia": ("Virgin Media", "www.virginmedia.com", "#c3002f", ("virgin media",)),
    "vodafone": ("Vodafone", "www.vodafone.co.uk", "#e60000", ("vodafone",)),
    "ee": ("EE", "ee.co.uk", "#007b85", ("ee",)),
    "o2": ("O2", "www.o2.co.uk", "#0019a5", ("o2",)),
    "sky": ("Sky", "www.sky.com", "#0072c9", ("sky",)),
    "netflix": ("Netflix", "www.netflix.com", "#e50914", ("netflix",)),
    "spotify": ("Spotify", "www.spotify.com", "#1db954", ("spotify",)),
    "disney": ("Disney+", "www.disneyplus.com", "#113ccf", ("disney", "disney+", "disney plus")),
    "apple": ("Apple", "www.apple.com", "#555555", ("apple", "apple.com", "icloud", "itunes")),
    "amazonprime": ("Amazon Prime", "www.amazon.co.uk", "#00a8e1", ("amazon prime", "prime video")),
    "amazon": ("Amazon", "www.amazon.co.uk", "#ff9900", ("amazon", "amzn", "amzn mktp", "amazon marketplace")),
    "youtube": ("YouTube", "www.youtube.com", "#ff0000", ("youtube",)),
    "google": ("Google", "www.google.com", "#4285f4", ("google",)),
    "odeon": ("Odeon", "www.odeon.co.uk", "#00205b", ("odeon",)),
    "vue": ("Vue", "www.myvue.com", "#e4003b", ("vue",)),
    "steam": ("Steam", "store.steampowered.com", "#171a21", ("steam", "steampowered")),
    "playstation": ("PlayStation", "www.playstation.com", "#003791", ("playstation", "sony playstation")),
    "argos": ("Argos", "www.argos.co.uk", "#d42114", ("argos",)),
    "ikea": ("IKEA", "www.ikea.com", "#0058a3", ("ikea",)),
    "johnlewis": ("John Lewis", "www.johnlewis.com", "#000000", ("john lewis",)),
    "primark": ("Primark", "www.primark.com", "#0dafe5", ("primark",)),
    "ebay": ("eBay", "www.ebay.co.uk", "#e53238", ("ebay",)),
    "boots": ("Boots", "www.boots.com", "#05054b", ("boots",)),
    "superdrug": ("Superdrug", "www.superdrug.com", "#e2007a", ("superdrug",)),
    "puregym": ("PureGym", "www.puregym.com", "#00b5e2", ("puregym", "pure gym")),
    "petsathome": ("Pets at Home", "www.petsathome.com", "#00843d", ("pets at home",)),
    "easyjet": ("easyJet", "www.easyjet.com", "#ff6600", ("easyjet",)),
    "ryanair": ("Ryanair", "www.ryanair.com", "#073590", ("ryanair",)),
    "britishairways": ("British Airways", "www.britishairways.com", "#075aaa", ("british airways",)),
    "airbnb": ("Airbnb", "www.airbnb.co.uk", "#ff5a5f", ("airbnb",)),
    "booking": ("Booking.com", "www.booking.com", "#003580", ("booking.com", "booking com")),
    "premierinn": ("Premier Inn", "www.premierinn.com", "#4b1f6f", ("premier inn",)),
    "paypal": ("PayPal", "www.paypal.com", "#003087", ("paypal",)),
    "monzo": ("Monzo", "monzo.com", "#ff4f40", ("monzo",)),
    "revolut": ("Revolut", "www.revolut.com", "#191c1f", ("revolut",)),
    "hmrc": ("HMRC", "www.gov.uk", "#1d70b8", ("hmrc",)),
    "dvla": ("DVLA", "www.gov.uk", "#1d70b8", ("dvla",)),
    "screwfix": ("Screwfix", "www.screwfix.com", "#0059a8", ("screwfix",)),
    "bandq": ("B&Q", "www.diy.com", "#f47b20", ("b&q", "b and q")),
    "currys": ("Currys", "www.currys.co.uk", "#4c12a1", ("currys",)),
    "next": ("Next", "www.next.co.uk", "#000000", ("next retail",)),
    "hm": ("H&M", "www2.hm.com", "#e50010", ("h&m", "h & m")),
    "zara": ("Zara", "www.zara.com", "#000000", ("zara",)),
    "asos": ("ASOS", "www.asos.com", "#000000", ("asos",)),
    "wilko": ("Wilko", "www.wilko.com", "#e1001a", ("wilko",)),
    "wh-smith": ("WHSmith", "www.whsmith.co.uk", "#00205b", ("whsmith", "wh smith")),
    "chatgpt": ("OpenAI", "openai.com", "#10a37f", ("openai", "chatgpt")),
    "microsoft": ("Microsoft", "www.microsoft.com", "#737373", ("microsoft", "xbox")),
    "nintendo": ("Nintendo", "www.nintendo.com", "#e60012", ("nintendo",)),
    "lime": ("Lime", "www.li.me", "#00dd00", ("lime",)),
    "bolt": ("Bolt", "bolt.eu", "#34d186", ("bolt",)),
    # banks and cards (account logos)
    "barclays": ("Barclays", "www.barclays.co.uk", "#00aeef", ("barclays",)),
    "barclaycard": ("Barclaycard", "www.barclaycard.co.uk", "#00395d", ("barclaycard",)),
    "hsbc": ("HSBC", "www.hsbc.co.uk", "#db0011", ("hsbc",)),
    "firstdirect": ("first direct", "www1.firstdirect.com", "#000000", ("first direct", "firstdirect")),
    "lloyds": ("Lloyds", "www.lloydsbank.com", "#006a4d", ("lloyds", "lloyds bank")),
    "halifax": ("Halifax", "www.halifax.co.uk", "#005eb8", ("halifax",)),
    "bankofscotland": ("Bank of Scotland", "www.bankofscotland.co.uk", "#0049a3", ("bank of scotland",)),
    "natwest": ("NatWest", "www.natwest.com", "#5a287d", ("natwest",)),
    "rbs": ("Royal Bank of Scotland", "www.rbs.co.uk", "#0a2f64", ("rbs", "royal bank of scotland")),
    "santander": ("Santander", "www.santander.co.uk", "#ec0000", ("santander",)),
    "nationwide": ("Nationwide", "www.nationwide.co.uk", "#14216b", ("nationwide",)),
    "tsb": ("TSB", "www.tsb.co.uk", "#00a3e0", ("tsb",)),
    "starling": ("Starling", "www.starlingbank.com", "#6935d3", ("starling", "starling bank")),
    "chase": ("Chase", "www.chase.co.uk", "#117aca", ("chase", "chase uk")),
    "amex": ("American Express", "www.americanexpress.com", "#016fd0", ("amex", "american express")),
    "virginmoney": ("Virgin Money", "uk.virginmoney.com", "#cc0000", ("virgin money",)),
    "coopbank": ("The Co-operative Bank", "www.co-operativebank.co.uk", "#00a1e4", ("co-operative bank", "coop bank", "co-op bank")),
    "metrobank": ("Metro Bank", "www.metrobankonline.co.uk", "#e4002b", ("metro bank",)),
    "wise": ("Wise", "wise.com", "#9fe870", ("wise", "transferwise")),
    "tide": ("Tide", "www.tide.co", "#0a24eb", ("tide",)),
    "capitalone": ("Capital One", "www.capitalone.co.uk", "#004977", ("capital one",)),
    "mbna": ("MBNA", "www.mbna.co.uk", "#003c71", ("mbna",)),
    "tescobank": ("Tesco Bank", "www.tescobank.com", "#00539f", ("tesco bank",)),
    "marcus": ("Marcus", "www.marcus.co.uk", "#0a2240", ("marcus",)),
    "nsandi": ("NS&I", "www.nsandi.com", "#2b1d5c", ("ns&i", "nsandi", "premium bonds")),
    "trading212": ("Trading 212", "www.trading212.com", "#0091ff", ("trading 212", "trading212")),
    "vanguard": ("Vanguard", "www.vanguardinvestor.co.uk", "#96151d", ("vanguard",)),
    "chip": ("Chip", "www.getchip.uk", "#0e0e2c", ("chip",)),
    "plum": ("Plum", "withplum.com", "#29034f", ("plum",)),
    "moneybox": ("Moneybox", "www.moneyboxapp.com", "#00c2b2", ("moneybox",)),
    "curve": ("Curve", "www.curve.com", "#000000", ("curve",)),
    "zopa": ("Zopa", "www.zopa.com", "#2d2e83", ("zopa",)),
    "kroo": ("Kroo", "kroo.com", "#2bd3a0", ("kroo",)),
}

_ALIAS: dict[str, str] = {}
for _slug, (_n, _d, _c, _aliases) in BRANDS.items():
    for _a in _aliases:
        _ALIAS[_a] = _slug


def _words(s: str) -> list[str]:
    return re.sub(r"[^a-z0-9&+.' ]+", " ", s.lower()).split()


def brand_for(*names: str | None) -> str | None:
    """The brand slug for a merchant name/key/description, or None. Longest alias wins ('uber eats' over 'uber')."""
    for s in names:
        if not s:
            continue
        w = _words(s)
        joined = " " + " ".join(w) + " "
        best = None
        for alias, slug in _ALIAS.items():
            if f" {alias} " in joined and (best is None or len(alias) > len(best[0])):
                best = (alias, slug)
        if best:
            return best[1]
    return None


def badge(slug: str | None) -> dict | None:
    if not slug or slug not in BRANDS:
        return None
    n, _d, c, _a = BRANDS[slug]
    return {"slug": slug, "name": n, "color": c}
