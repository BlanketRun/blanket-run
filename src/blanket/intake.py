"""A need from a message, written the way people write it: English, Hinglish, a little Hindi.

"Kashmere Gate pe aaj raat 40 kambal aur 10 jacket chahiye, bahut urgent" becomes a draft:
40 blankets and 10 jackets, Kashmere Gate, critical, by 9 pm. The draft only fills in the form.
The coordinator checks it and posts it, so nothing here writes anything, and a wrong guess costs
one look, not a wrong delivery.

Rules, not a model: every answer can be explained, it runs in a millisecond and needs nothing but
this file. What it is unsure of, it says, field by field: `check` means "a guess, look at it",
`missing` means "not in the message". tests/intake_cases.py measures how often it is right.
"""

import re
import unicodedata
from datetime import datetime, timedelta, timezone

from blanket import clock

LONGEST = 500  # letters in a message: a WhatsApp forward, not a report
IST = timezone(timedelta(hours=5, minutes=30))

# The same areas as web/src/places.js, with the names people use for them.
# tests/test_intake.py checks that the two lists agree.
AREAS = [
    ("Kashmere Gate", 28.6675, 77.2282, ["kashmere gate", "kashmiri gate", "kashmeri gate", "kashmir gate",
                                         "isbt", "कश्मीरी गेट"]),
    ("Jama Masjid", 28.6507, 77.2334, ["jama masjid", "jaama masjid", "jama masjeed", "जामा मस्जिद"]),
    ("Connaught Place", 28.6315, 77.2167, ["connaught place", "cp", "rajiv chowk", "कनॉट प्लेस"]),
    ("Karol Bagh", 28.6519, 77.1909, ["karol bagh", "karolbagh", "करोल बाग"]),
    ("Nizamuddin", 28.589, 77.251, ["hazrat nizamuddin", "nizamuddin", "nizammuddin", "nizamudin",
                                    "निज़ामुद्दीन", "निजामुद्दीन"]),
    ("Sarai Kale Khan", 28.5893, 77.257, ["sarai kale khan", "sarai kale kha", "सराय काले खां"]),
    ("Lajpat Nagar", 28.5677, 77.2433, ["lajpat nagar", "lajpatnagar", "लाजपत नगर"]),
    ("AIIMS", 28.5672, 77.21, ["aiims", "aims", "एम्स"]),
    ("Dwarka Sector 10", 28.581, 77.059, ["dwarka sector 10", "dwarka sec 10", "dwarka", "द्वारका"]),
]  # fmt: skip

# Words for an item. False after the kind: close, but not quite (a sweater is not a jacket), so the
# coordinator is asked to look.
ITEM_WORDS = {
    "blanket": ("blanket", True), "blankets": ("blanket", True), "blankit": ("blanket", True),
    "blankits": ("blanket", True), "blankt": ("blanket", True), "blankts": ("blanket", True),
    "kambal": ("blanket", True), "kambals": ("blanket", True), "kambl": ("blanket", True),
    "kamble": ("blanket", True), "kambhal": ("blanket", True), "kammal": ("blanket", True),
    "कंबल": ("blanket", True), "कम्बल": ("blanket", True),
    "razai": ("blanket", False), "rajai": ("blanket", False), "razaai": ("blanket", False),
    "rajaai": ("blanket", False), "quilt": ("blanket", False), "quilts": ("blanket", False),
    "रजाई": ("blanket", False),
    "jacket": ("jacket", True), "jackets": ("jacket", True), "jaket": ("jacket", True),
    "jakets": ("jacket", True), "jackit": ("jacket", True), "jaiket": ("jacket", True),
    "jacketein": ("jacket", True), "जैकेट": ("jacket", True), "जैकेट्स": ("jacket", True),
    "जैकिट": ("jacket", True), "जॅकेट": ("jacket", True), "jacketon": ("jacket", True),
    "कंबलों": ("blanket", True), "कम्बलों": ("blanket", True), "kambalon": ("blanket", True),
    "रजाइयां": ("blanket", False), "रजाइयों": ("blanket", False), "razaiyan": ("blanket", False),
    "rajaiyan": ("blanket", False), "स्वेटरों": ("jacket", False), "किट्स": ("family_kit", False),
    "coat": ("jacket", False), "coats": ("jacket", False), "sweater": ("jacket", False),
    "sweaters": ("jacket", False), "swetar": ("jacket", False), "sweatar": ("jacket", False),
    "hoodie": ("jacket", False), "hoodies": ("jacket", False), "कोट": ("jacket", False),
    "स्वेटर": ("jacket", False),
    "sleepingbag": ("sleeping_bag", True), "sleepingbags": ("sleeping_bag", True),
    "familykit": ("family_kit", True), "familykits": ("family_kit", True),
    "kit": ("family_kit", False), "kits": ("family_kit", False), "किट": ("family_kit", False),
}  # fmt: skip
ITEM_PAIRS = {
    ("sleeping", "bag"): "sleeping_bag", ("sleeping", "bags"): "sleeping_bag",
    ("sleeping", "bg"): "sleeping_bag", ("स्लीपिंग", "बैग"): "sleeping_bag",
    ("स्लीपिंग", "बैग्स"): "sleeping_bag", ("स्लिपिंग", "बैग"): "sleeping_bag",
    ("sleping", "bag"): "sleeping_bag", ("sleping", "bags"): "sleeping_bag",
    ("slipping", "bag"): "sleeping_bag", ("slipping", "bags"): "sleeping_bag",
    ("sleeping", "beg"): "sleeping_bag", ("sleeping", "begs"): "sleeping_bag",
    ("family", "kit"): "family_kit", ("family", "kits"): "family_kit",
    ("parivar", "kit"): "family_kit", ("pariwar", "kit"): "family_kit",
    ("parivaar", "kit"): "family_kit", ("फैमिली", "किट"): "family_kit", ("परिवार", "किट"): "family_kit",
}  # fmt: skip

NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30,
    "forty": 40, "fourty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
    "hundred": 100, "dozen": 12,
    "ek": 1, "do": 2, "teen": 3, "tin": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhe": 6,
    "chhah": 6, "saat": 7, "aath": 8, "nau": 9, "das": 10, "gyarah": 11, "barah": 12, "baarah": 12,
    "pandrah": 15, "bees": 20, "bis": 20, "pachees": 25, "pachchis": 25, "pachis": 25, "tees": 30,
    "tis": 30, "chalis": 40, "chaalis": 40, "chalees": 40, "pachas": 50, "pachaas": 50, "saath": 60,
    "sattar": 70, "assi": 80, "nabbe": 90, "sau": 100,
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "सात": 7, "आठ": 8, "नौ": 9,
    "दस": 10, "बीस": 20, "पच्चीस": 25, "तीस": 30, "चालीस": 40, "पचास": 50, "साठ": 60, "सौ": 100,
}  # fmt: skip
HUNDRED = {"sau", "hundred", "सौ"}
TENS = {"twenty", "thirty", "forty", "fourty", "fifty", "sixty", "seventy", "eighty", "ninety"}
UNITS = {"one", "two", "three", "four", "five", "six", "seven", "eight", "nine"}
NAMES = {
    "blanket": "blankets", "jacket": "jackets", "sleeping_bag": "sleeping bags", "family_kit": "family kits",
}  # fmt: skip
DOZEN = {"dozen", "darjan", "दर्जन"}
HALVES = {"dedh": 1.5, "dhai": 2.5, "डेढ़": 1.5, "ढाई": 2.5}

# Words that may stand between a number and its item: "40 garam kambal", "jacket x 10".
BEFORE_ITEM = {
    "x", "pcs", "pc", "piece", "pieces", "nos", "garam", "garm", "warm", "thick", "mote", "naye", "nayi",
    "new", "extra", "more", "adult", "bade", "bachon", "bacchon", "kids", "ke", "ki",
}  # fmt: skip
AFTER_ITEM = {"x", "qty", "quantity", "pcs", "nos", "total", "count"}

HOURS = {"ghante", "ghanta", "ghanton", "ghante", "hour", "hours", "hr", "hrs", "h", "घंटे", "घंटा"}
CLOCK = {"baje", "bje", "pm", "am", "बजे", "oclock"}
EVENING = {"raat", "rat", "shaam", "sham", "pm", "tonight", "evening", "night", "रात", "शाम"}
MORNING = {"subah", "subha", "morning", "am", "सुबह"}

URGENCY = [  # first match wins, so "jaldi nahi" is found before "jaldi"
    ("low", ["koi jaldi nahi", "jaldi nahi", "urgent nahi", "no hurry", "no rush", "not urgent",
             "jab ho sake", "whenever possible", "kabhi bhi", "aaram se", "araam se", "aram se",
             "dheere", "dhire", "bhi chalega", "chal jayega", "can wait", "no urgency", "not in a hurry",
             "कोई जल्दी नहीं", "जल्दी नहीं", "आराम से", "धीरे", "जब हो सके", "भी चलेगा", "चल जाएगा"]),
    ("critical", ["emergency", "critical", "turant", "immediately", "asap", "abhi ke abhi", "abhi chahiye",
                  "jaldi se jaldi", "bahut urgent", "very urgent", "bahut zaroori", "bahut zaruri",
                  "bahut jaruri", "right now", "fauran", "foran", "jald se jald", "abhi ke abhi",
                  "तुरंत", "तुरन्त", "फ़ौरन", "जल्द से जल्द", "जल्दी से जल्दी", "अभी चाहिए", "अभी के अभी",
                  "बहुत जरूरी", "इमरजेंसी"]),
    ("high", ["urgent", "urgently", "jaldi", "zaroori", "zaruri", "jaruri", "important", "bahut thand",
              "very cold", "jaldi bhejo", "abhi", "जल्दी", "जरूरी", "जल्द", "अभी"]),
]  # fmt: skip
SHELTER_WORDS = [
    ("rain basera", "Rain Basera"), ("rainbasera", "Rain Basera"), ("रैन बसेरा", "Rain Basera"),
    ("night shelter", "Night shelter"), ("shelter", "Night shelter"), ("आश्रय", "Night shelter"),
]  # fmt: skip

FIELDS = ("shelterName", "area", "items", "urgency", "needBy")
_TOKEN = re.compile(r"\d+|[a-z\u0900-\u097f]+|,")
_BREAK = re.compile(r"[,;|\n]|\.(?=\s|$)|।")  # where one part of a list ends
_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def draft(message, known_shelters=()):
    """The form, filled in as far as the message allows. `known_shelters` are the coordinator's own
    earlier needs ({"shelterName": ...}): a shelter that was named before keeps its name."""
    words = _words(message)
    used = set()  # positions of words that already mean something
    found = {"check": [], "missing": [], "notUnderstood": []}

    area, place_at = _area(words, found)
    used |= place_at
    need_by = _need_by(words, used, found)
    items = _items(words, used, found)
    urgency = _urgency(words, found)
    shelter = _shelter(words, area, known_shelters, found)

    for position, (value, end) in _numbers(words).items():
        if not used.isdisjoint(range(position, end)):
            continue
        after = words[end] if end < len(words) and words[end] != "," else ""
        found["notUnderstood"].append(f"{value} {after}".strip())

    return {
        "draft": {
            "shelterName": shelter, "area": area, "items": items, "urgency": urgency, "needBy": need_by,
        },  # fmt: skip
        "check": [field for field in FIELDS if field in found["check"]],
        "missing": [field for field in FIELDS if field in found["missing"]],
        "notUnderstood": found["notUnderstood"],
        "engine": "rules",
    }


def _plain(text):
    """The same letters however they were typed: ज़ and ज, पाँच and पांच, Kambal and kambal."""
    text = unicodedata.normalize("NFD", text.casefold())
    text = text.replace("\u093c", "").replace("\u0901", "\u0902")  # the dot (nukta); chandrabindu
    return unicodedata.normalize("NFC", text)


def _words(message):
    text = _plain(message).translate(_DIGITS).replace("'", "")
    text = re.sub(r"(\d),(\d{3})\b", r"\1\2", text)  # 1,000
    return _TOKEN.findall(_BREAK.sub(" , ", text))


def _phrase_at(words, phrase):
    """Where the words of `phrase` stand in a row, as a range, or None."""
    wanted = _words(phrase)
    for start in range(len(words) - len(wanted) + 1):
        if words[start : start + len(wanted)] == wanted:
            return range(start, start + len(wanted))
    return None


def _has(words, phrases):
    return any(_phrase_at(words, phrase) for phrase in phrases)


# ------------------------------------------------------------------ numbers ---


def _numbers(words):
    """{position: (value, end)} for every number in the message, "do sau" and "twenty five" included."""
    numbers, position = {}, 0
    while position < len(words):
        read = _number_at(words, position)
        if read:
            numbers[position] = read
            position = read[1]
        else:
            position += 1
    return numbers


def _number_at(words, at):
    word = words[at]
    nxt = words[at + 1] if at + 1 < len(words) else ""
    if word.isdigit():
        value, end = int(word), at + 1
    elif word in HALVES and nxt in HUNDRED:
        return int(HALVES[word] * 100), at + 2
    elif word in NUMBER_WORDS:
        value, end = NUMBER_WORDS[word], at + 1
    else:
        return None
    nxt = words[end] if end < len(words) else ""
    if nxt in HUNDRED and value < 100:
        value, end = value * 100, end + 1
    elif nxt in DOZEN:
        value, end = value * 12, end + 1
    elif word in TENS and nxt in UNITS:  # twenty five
        value, end = value + NUMBER_WORDS[nxt], end + 1
    return value, end


# -------------------------------------------------------------------- items ---


def _item_mentions(words):
    """[(start, end, kind, sure)] for every item named."""
    mentions, position = [], 0
    while position < len(words):
        pair = tuple(words[position : position + 2])
        if pair in ITEM_PAIRS:
            mentions.append((position, position + 2, ITEM_PAIRS[pair], True))
            position += 2
        elif words[position] in ITEM_WORDS:
            kind, sure = ITEM_WORDS[words[position]]
            mentions.append((position, position + 1, kind, sure))
            position += 1
        else:
            position += 1
    return mentions


def _items(words, used, found):
    """Each item takes the number in front of it ("40 kambal"), else the one after ("kambal: 40")."""
    numbers = _numbers(words)
    mentions = _item_mentions(words)
    starts = {start for start, *_ in mentions}
    free = lambda at: at in numbers and used.isdisjoint(range(at, numbers[at][1]))  # noqa: E731
    items, unsure = {}, False

    for start, end, kind, sure in mentions:
        used.update(range(start, end))
        count = None
        before = [at for at, (_, stop) in numbers.items() if free(at) and stop <= start]
        if before:
            at = max(before)
            between = words[numbers[at][1] : start]
            if len(between) <= 2 and all(word in BEFORE_ITEM for word in between):
                count = at
        if count is None:
            at = end + (1 if end < len(words) and words[end] in AFTER_ITEM else 0)
            if free(at):
                stop = numbers[at][1]
                next_word = stop + (1 if stop < len(words) and words[stop] in BEFORE_ITEM else 0)
                # "kambal 10 jacket" gives the 10 to the jacket, "kambal 10 jacket 5" does not.
                theirs = next_word in starts and not _counted_after(words, numbers, next_word)
                if words[at].isdigit() and not theirs:
                    count = at
        if count is None:
            found["notUnderstood"].append(f"{NAMES[kind]} (how many?)")
            unsure = True
            continue
        value, stop = numbers[count]
        used.update(range(count, stop))
        unsure = unsure or not sure or kind in items or value > 10_000
        items[kind] = min(10_000, items.get(kind, 0) + value)

    items = {kind: count for kind, count in items.items() if count > 0}
    if not items:
        found["missing"].append("items")
    elif unsure:
        found["check"].append("items")
    return items


def _counted_after(words, numbers, start):
    """Whether the item that starts here has a number right after it."""
    end = start + (2 if tuple(words[start : start + 2]) in ITEM_PAIRS else 1)
    end += 1 if end < len(words) and words[end] in AFTER_ITEM else 0
    return end in numbers and words[end].isdigit()


# -------------------------------------------------------------- place, name ---


def _area(words, found):
    hits = []
    for name, lat, lng, aliases in AREAS:
        for alias in aliases:
            at = _phrase_at(words, alias)
            if at:
                hits.append((at.start, name, lat, lng, at))
                break
    if not hits:
        found["missing"].append("area")
        return None, set()
    hits.sort()
    if len({hit[1] for hit in hits}) > 1:
        found["check"].append("area")
    _, name, lat, lng, at = hits[0]
    return {"name": name, "lat": lat, "lng": lng}, set(at)


def _shelter(words, area, known_shelters, found):
    if area is None:
        if len({shelter["shelterName"] for shelter in known_shelters}) == 1:
            found["check"].append("shelterName")
            return known_shelters[0]["shelterName"]
        found["missing"].append("shelterName")
        return None
    for shelter in known_shelters:  # the name it had before, so the board shows one shelter, not two
        if _phrase_at(_words(shelter["shelterName"]), area["name"]):
            return shelter["shelterName"]
    for phrase, kind in SHELTER_WORDS:
        if _phrase_at(words, phrase):
            return f"{kind}, {area['name']}"
    found["check"].append("shelterName")
    return f"Night shelter, {area['name']}"


# ------------------------------------------------------------- when, how bad ---


NOT = {"nahi", "nahin", "nai", "na", "not", "नहीं", "नही", "ना"}


def _urgency(words, found):
    for level, phrases in URGENCY:
        for phrase in phrases:
            at = _phrase_at(words, phrase)
            if not at:
                continue
            after = words[at.stop : at.stop + 3]
            # "jaldi bhi nahi" is no hurry; "urgent hai, nahi to..." ("or else") is still a hurry
            negated = any(word in NOT and words[at.stop + i + 1 : at.stop + i + 2] not in (["to"], ["तो"])
                          for i, word in enumerate(after))  # fmt: skip
            return "low" if negated and level != "low" else level
    found["missing"].append("urgency")
    return None


def _need_by(words, used, found):
    """By when, as UTC text. Explicit hours win over a clock time, which wins over "tonight"."""
    now = clock.now()
    local = datetime.fromtimestamp(now, IST)
    numbers = _numbers(words)
    clock_time = None

    for at, (value, end) in numbers.items():
        unit = words[end] if end < len(words) else ""
        if unit in HOURS and 0 < value <= 48:
            used.update(range(at, end + 1))
            return clock.iso(now + value * 3600)
        minutes, stop = 0, end
        if unit.isdigit() and int(unit) < 60:  # 9 30 pm, from "9:30 pm"
            minutes, stop = int(unit), end + 1
            unit = words[stop] if stop < len(words) else ""
        if unit in CLOCK and 1 <= value <= 23 and clock_time is None:
            used.update(range(at, stop + 1))
            clock_time = (value, minutes, unit)

    if clock_time:
        hour, minutes, unit = clock_time
        evening = unit == "pm" or (unit != "am" and not _has(words, MORNING) and _has(words, EVENING))
        morning = unit == "am" or (unit != "pm" and _has(words, MORNING))
        if evening and hour <= 12:
            hours = [hour % 12 + 12 if hour != 12 else 0]
        elif morning or hour > 12:
            hours = [hour % 24]
        else:  # "9 baje": the next 9 o'clock, morning or evening
            hours = [hour, hour + 12] if hour < 12 else [hour]
            found["check"].append("needBy")
        moments = []
        for candidate in hours:
            at = local.replace(hour=candidate % 24, minute=minutes, second=0, microsecond=0)
            moments.append(at if at.timestamp() > now else at + timedelta(days=1))
        return clock.iso(min(moments).timestamp())

    tomorrow = _has(words, ["kal", "tomorrow", "कल"])
    if tomorrow and _has(words, ["raat", "rat", "night", "shaam", "sham", "evening", "रात", "शाम"]):
        at = local.replace(hour=21, minute=0, second=0, microsecond=0) + timedelta(days=1)
        return clock.iso(at.timestamp())
    if _has(words, ["abhi", "turant", "right now", "immediately", "asap", "तुरंत", "अभी"]):
        return clock.iso(now + 2 * 3600)
    if _has(words, ["subah", "subha", "morning", "सुबह"]):
        at = local.replace(hour=7, minute=0, second=0, microsecond=0)
        return clock.iso((at if at.timestamp() > now + 3600 else at + timedelta(days=1)).timestamp())
    if _has(words, ["aaj raat", "raat", "rat ko", "tonight", "aaj shaam", "shaam", "evening", "रात", "शाम"]):
        at = local.replace(hour=21, minute=0, second=0, microsecond=0).timestamp()
        return clock.iso(at if at > now + 3600 else now + 3 * 3600)
    if tomorrow:
        found["check"].append("needBy")
        at = local.replace(hour=18, minute=0, second=0, microsecond=0) + timedelta(days=1)
        return clock.iso(at.timestamp())
    found["missing"].append("needBy")
    return None


# The tables above are typed the way people write; words are compared in plain letters (see _plain).
ITEM_WORDS = {_plain(word): meaning for word, meaning in ITEM_WORDS.items()}
ITEM_PAIRS = {tuple(map(_plain, pair)): kind for pair, kind in ITEM_PAIRS.items()}
NUMBER_WORDS = {_plain(word): value for word, value in NUMBER_WORDS.items()}
HALVES = {_plain(word): value for word, value in HALVES.items()}
HUNDRED, DOZEN, HOURS, CLOCK, NOT = (
    {_plain(word) for word in words} for words in (HUNDRED, DOZEN, HOURS, CLOCK, NOT)
)
