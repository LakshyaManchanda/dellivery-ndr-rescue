"""Deterministic understanding of customer messages in English, Hinglish, Hindi and Tamil.

This is the fallback when the LLM is off or down, the only reader of address text (addresses never
leave the process), and a second opinion on every "yes" that would trigger a TMS write.
"""
import difflib
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, timedelta

from . import questions

DEVA, TAML = r"\u0900-\u097F", r"\u0B80-\u0BFF"


@dataclass
class Parsed:
    intents: set = field(default_factory=set)
    yes: bool = False
    no: bool = False
    dates: list = field(default_factory=list)      # non-negated candidates, best last
    slot: str | None = None                        # morning | afternoon | evening | any
    too_far: bool = False                          # "next week"
    address: dict = field(default_factory=dict)    # line1, landmark, pincode, bad_pincode, city
    hedge: bool = False                            # "yes but...", "wait", "maybe"
    call_first: bool = False
    bare_no: bool = False                          # nothing but a "no", so it answers a yes/no question
    avoid: list = field(default_factory=list)      # days they rejected: "not today", "any day except Thursday"
    leave: str | None = None                       # "guard" or "neighbour, flat 302": who may take the parcel
    map_link: str | None = None
    choice: list = field(default_factory=list)     # two or more days that both seem to suit, so we have to ask
    mixed: bool = False                            # two days, two times, or return and money words together
    returns_later: bool = False                    # "I am in my village, back in 10 days", "Monday next week"
    asks_visit: bool = False                       # "will it come today?": a question about the visit, not a new day
    no_late: bool = False                          # "do not call at midnight"
    wants_change: bool = False                     # "change the time", without saying to what
    ask: str = ""                                  # what they ask or remark on, a topic of questions.py
    fed_up: bool = False                           # "why do you keep asking", "I don't know" in place of an address

    @property
    def date(self):
        return self.dates[-1] if self.dates else None

    @property
    def empty(self):
        return not (self.intents or self.yes or self.no or self.dates or self.slot or self.too_far or self.address
                    or self.avoid or self.leave or self.map_link or self.choice)


def unsure(p):
    """The rules found nothing to act on, or signs that pull both ways. Only then is a language model worth asking."""
    if p.mixed or p.choice:
        return True
    if p.ask:
        return False  # we know the subject and have an answer for it
    if p.dates or p.slot or p.too_far or p.address or p.leave or p.map_link or p.avoid:
        return p.hedge
    clear = p.intents - {"want", "thanks", "off_topic", "info", "no_cash"}
    return p.hedge or not clear and (p.yes == p.no) and "info" not in p.intents


def normalise(text):
    """NFC, ASCII digits, straight quotes, single spaces."""
    text = unicodedata.normalize("NFC", text)
    text = "".join(str(unicodedata.digit(c)) if c.isdigit() and not c.isascii() else c for c in text)
    text = text.replace("’", "'").replace("‘", "'").replace("\u200d", "").replace("\u200c", "")
    text = "".join(c for c in text if c == "\n" or unicodedata.category(c) != "Cf")
    return re.sub(r"[ \t\u00a0]+", " ", text).strip()


def rx(*words):
    """Alternation with script-aware boundaries. Tamil is agglutinative, so only its start is anchored."""
    latin, deva, tamil = [], [], []
    for w in words:
        (tamil if re.search(f"[{TAML}]", w) else deva if re.search(f"[{DEVA}]", w) else latin).append(w)
    parts = []
    if latin:
        parts.append(rf"(?<![a-z0-9])(?:{'|'.join(latin)})(?![a-z0-9])")
    if deva:
        parts.append(rf"(?<![{DEVA}])(?:{'|'.join(deva)})(?![{DEVA}])")
    if tamil:
        parts.append(rf"(?<![{TAML}])(?:{'|'.join(tamil)})")
    return re.compile("|".join(parts), re.I)


# ---------------------------------------------------------------- language

_HINGLISH = rx(
    "hai", "hain", "nahi", "nahin", "nhi", "nai", "kal", "parso", "parson", "subah", "shaam", "sham", "dopahar",
    "chahiye", "chaiye", "karo", "kardo", "karna", "kya", "mera", "mere", "meri", "ghar", "bhejo", "bhej",
    "haan", "han", "haa", "ji", "bhai", "bhaiya", "aaj", "mein", "kar", "ke paas", "wapas", "wapis", "mat", "kyun",
    "kyu", "band", "tha", "thi", "hoon", "hun", "galat", "sahi", "theek", "thik", "accha", "acha", "kaun", "kab",
    "kahan", "batao", "lunga", "lungi", "loonga", "dunga", "do na", "tum", "aap", "hum", "paisa", "paise",
    "abhi", "baad", "baje", "aana", "aao", "jao", "raha", "rahe", "rahi", "koi", "yeh", "ye", "woh", "maine", "hua",
    "kijiye", "dijiye", "pata", "bilkul", "zaroor", "dena", "lena", "rukiye", "ruko", "bolo", "kitn[aei]", "tak", "jaldi", "samajh", "samjha", "itn[aei]", "der", "kaise", "lag(?:ega|enge)", "naya", "agle", "hafte")
_TANGLISH = rx(
    "naalai", "naalaiku", "naalaikku", "nalaiku", "nalaikku", "naalaki", "kaalai", "kaalaila", "kalaila", "maalai",
    "maalaila", "malaila", "madhiyam", "vendam", "venda", "vendaam", "vendum", "venum", "illa", "illai", "irukku",
    "venam", "venaam", "pannunga", "pannidunga", "anuppunga", "vaanga", "aama", "aamaa", "enna", "epdi", "naan", "enakku", "innum", "varala", "eppo", "evlo", "evalavu", "seekiram", "puriyala", "purila", "pannala", "seri", "inime\\w*", "\\w+a+(?:dh|th)(?:ee|i)nga")
_ENGLISH = rx(
    "the", "is", "my", "please", "it", "it's", "i", "i'm", "want", "deliver", "can", "you", "what", "wrong", "need",
    "come", "don't", "not", "will", "was", "this", "send", "are", "have", "tomorrow", "works", "give", "me", "why",
    "how", "when", "where", "who", "today", "never", "cancel", "change", "address", "full", "missing", "and", "your")


def detect_language(text, current=None):
    """Language of this message, or `current` when the message carries no real evidence ("ok", "560038")."""
    text = normalise(text)
    deva, tamil = len(re.findall(f"[{DEVA}]", text)), len(re.findall(f"[{TAML}]", text))
    if max(deva, tamil) >= 2:
        return "hi" if deva >= tamil else "ta"
    hing, tang, eng = (len(p.findall(text)) for p in (_HINGLISH, _TANGLISH, _ENGLISH))
    if hing + tang == 0 and eng <= 1 and has_address(text):
        return current  # a bare address says nothing about the language
    if tang and tang >= hing and tang >= eng:
        return "ta"
    hing += bool(hing and re.search(r"\bmain\b", text, re.I))  # "5th Main" is a street, so "main" counts only beside other words
    if hing and hing * 2 >= eng:
        return "hinglish"
    if eng:
        return "en"
    return current


# ---------------------------------------------------------------- dates and slots

_WEEKDAYS = [
    rx("monday", "mon", "somvar", "somwar", "som(?= (?:ko|subah|shaam|sham|dopahar))", "thingal", "सोमवार", "திங்கள்", "திங்கட்"),
    rx("tuesday", "tues", "tue", "mangalvar", "mangalwar", "mangal", "sevvai", "chevvai", "मंगलवार", "செவ்வாய்"),
    rx("wednesday", "wed", "budhvar", "budhwar", "budh", "budhan", "pudhan", "बुधवार", "புதன்"),
    rx("thursday", "thurs", "thu", "guruvar", "guruwar", "veervar", "brihaspativar", "guru(?= (?:ko|subah|shaam|sham|dopahar))", "viyazhan", "vyazhan", "viyalan", "गुरुवार", "बृहस्पतिवार",
       "வியாழன்", "வியாழ"),
    rx("friday", "fri", "shukravar", "shukrawar", "sukravar", "shukra?(?= (?:ko|subah|shaam|sham|dopahar))", "velli", "शुक्रवार", "வெள்ளி"),
    rx("saturday", "sat", "weekend", "shanivar", "shaniwar", "sanivar", "shani(?= (?:ko|subah|shaam|sham|dopahar))", "शनिवार", "சனி"),
    rx("sunday", "ravivar", "raviwar", "itwar", "itvar", "रविवार", "इतवार", "ஞாயிறு", "ஞாயிற்று"),
]
_TOMORROW = r"(?:tomm?orr?ow|tommorr?ow|tomorow|tmrr?w|tmr|tmrow|tmw|tmoro|2moro|2mrw|2mro)"
_REL = [
    (2, rx(f"(?:the )?(?:day )?after {_TOMORROW}", "day after(?! \\d)", "overmorrow", "parso",
           "parson", "parsu", "parsoon", "prso", "naalai marunaal", "naalanniki", "nalanniki", "naalannaiku", "परसों", "परसो",
           "நாளை ?மறுநாள்", "நாளை ?மறுதினம்", "நாளான்னைக்கு", "நாளன்னைக்கு", "மறுநாள்")),
    (3, rx("narso", "narson", "tarso", "tarson", "नरसों", "तरसों")),
    (1, rx(_TOMORROW, "next day", "kal", "kl",
           "naalai", "naalaiku", "naalaikku", "nalaiku", "nalaikku", "naalaki", "कल", "उद्या", "நாளை", "நாளைக்கு")),
    (0, rx("today", "tonight", "aaj", "innaiku", "innikku", "आज", "இன்று", "இன்னைக்கு", "இன்னிக்கு")),
]
_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ek": 1, "do": 2, "teen": 3, "char": 4, "paanch": 5,
        "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "இரண்டு": 2, "மூன்று": 3, "நான்கு": 4, "ஐந்து": 5}
_IN_N = re.compile(
    r"(?:in|after)\s+(\d{1,2}|" + "|".join(k for k in _NUM if k.isascii()) + r")\s+days?"
    r"|(\d{1,2}|" + "|".join(_NUM) + r")\s*(?:days?|din|दिन|நாள்|நாட்கள்|நாட்களுக்கு)\s*(?:later|baad|ke baad|के बाद|बाद|கழித்து|பிறகு|பின்)",
    re.I)
_MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
_MONTHS |= {"जनवरी": 1, "फरवरी": 2, "दिसंबर": 12, "दिसम्बर": 12, "नवंबर": 11, "ஜனவரி": 1, "பிப்ரவரி": 2, "டிசம்பர்": 12, "நவம்பர்": 11}
_M = "|".join(_MONTHS)
_DM = re.compile(rf"(?<!\d)(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:of\s+)?({_M})[a-z]*", re.I)
_MD = re.compile(rf"(?<![a-z])({_M})[a-z]*\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?(?!\d)", re.I)
_SLASH = re.compile(r"(?<![\d/-])(\d{1,2})[/-](\d{1,2})(?:[/-](?:20)?\d\d)?(?![\d/-])")
_DAY = re.compile(r"(?<!\d)(\d{1,2})(?:st|nd|rd|th)(?![a-z])|(?<!\d)(\d{1,2})\s*(?:(?:tarikh|tareekh|ko(?=\s|$|,))|तारीख|को|ஆம் தேதி|ம் தேதி|தேதி)", re.I)
_FAR = rx("next week", "nxt week", "next wk", "nxt wk", "week after next", "next month", "after a week", "one week", "a week later", "agle hafte", "agle hafta", "agla hafta", "agle saptah", "adu(?:t|th|tth)+a va+ram\\w*", "adu(?:t|th|tth)+a ma+sam\\w*", "agle mahine", "ek hafte",
          "hafte baad", "अगले हफ्ते", "अगले हफ़्ते", "अगले सप्ताह", "अगले महीने", "அடுத்த வாரம்", "அடுத்த மாதம்")
_PAST = re.compile(rf"(?<![a-z])(?:tha|thi|the the|aaya|aaye|gaya|came)(?![a-z])|(?:था|थी|थे|आया|आये|आए|गया)(?![{DEVA}])", re.I)

_NEG_BEFORE = re.compile(r"(?:\bnot|\bexcept|\binstead of|\bno|\bavoid|\bdon'?t come|\bother than)\s*(?:on|in|the|for)?\s*(?:the\s*)?$", re.I)
_NEG_AFTER = re.compile(
    r"^\s*(?:ko|ke din|mein|morning|afternoon|evening|को|में|அன்று|க்கு)?\s*(?:toh?\s+(?=nah|nhi|mat))?(?:is\s+|main\s+|mai\s+)?"
    r"(?:nahi|nahin|nhi|mat|not|isn'?t|won'?t|doesn'?t|don'?t|vendam|venda|venam|नहीं|मत|வேண்டாம்|வேணாம்|முடியாது|இல்லை)", re.I)
_NEG_CLAUSE = re.compile(
    r"(?<![a-z])(?:not|nahi|nahin|nhi|won'?t|can'?t|cannot|isn'?t|don'?t|mat|busy|unavailable|vendam|venam)(?![a-z])"
    r"|नहीं|मत|வேண்டாம்|வேணாம்|முடியாது|இல்லை|மாட்டேன்", re.I)
_CLAUSE = re.compile(r"[,.;!?\n।]|(?<![a-z])(?:but|lekin|magar|instead|so|then|(?<!able )(?<!have )(?<!has )(?<!need )(?<!got )(?<!going )(?<!possible )toh?|because|since|kyu?nki|kyonki)(?![a-z])|लेकिन|मगर|क्योंकि|ஆனால்|ஏன்னா|ஏனென்றால்", re.I)

_SLOTS = {
    "morning": rx("morning", "forenoon", "subah", "subha", "savere", "sawere", "kaalai", "kaalaila", "kalaila", "early", "mrng", "mrg", "mng", "morng", "sbh",
                  "सुबह", "सवेरे", "सकाळी", "காலை"),
    "afternoon": rx("afternoon", "noon", "midday", "lunch", "lunchtime", "dopahar", "dophar", "dopeher", "dupahar",
                    "madhiyam", "aftrnoon", "aftn", "दोपहर", "दुपारी", "மதியம்", "மதிய", "பிற்பகல்", "நண்பகல்"),
    "evening": rx("evening", "eve", "evng", "evg", "evening?s", "shm", "saa?yanga+lam", "saa?yandha?ram", "tonight", "night", "shaam", "sham", "shyam", "raat", "maalai", "maalaila", "malaila",
                  "शाम", "रात", "संध्याकाळी", "மாலை", "சாயங்காலம்", "இரவு"),
}
_ANY = rx("any ?time", "whenever", "whole day", "all day", "any slot", "kabhi bhi", "kisi bhi time", "poora din", "pura din",
          "eppo venumnaalum", "कभी भी", "पूरे दिन", "எப்போது வேண்டுமானாலும்", "எப்ப வேணும்னாலும்", "நாள் முழுவதும்")
_GREET = re.compile(r"\b(?:good|gud|very good)\s+(?:morning|afternoon|evening|night)\b|शुभ (?:रात्रि|संध्या)|காலை வணக்கம்|மாலை வணக்கம்", re.I)
_CLOCK = re.compile(r"(?<![\d/])(\d{1,2})(?:[:.](\d\d))?\s*(am|pm|a\.m\.?|p\.m\.?|baje|bje|o'?clock|बजे|மணி)", re.I)


def _clauses(text):
    out, start = [], 0
    for m in _CLAUSE.finditer(text):
        out.append((start, m.start()))
        start = m.end()
    return out + [(start, len(text))]


_WORDS = "tomorrow evening morning afternoon monday tuesday wednesday thursday friday saturday sunday dopahar".split()


def fix_typos(text):
    """"eveing", "tommorow", "thrusday": read a near miss of a day or time word as that word."""
    def near(m):
        word = m[0].lower()
        return m[0] if word in _WORDS else (difflib.get_close_matches(word, _WORDS, 1, 0.85) or [m[0]])[0]
    text = re.sub(rf"\b(day ?)?(?:after|aftr|aftre|aftar|afer|atfer|afte|aft|afr) ?({_TOMORROW})\b", lambda m: ("day " if m[1] else "") + "after " + m[2], text, flags=re.I)
    text = re.sub(r"\b(?:aftr|aftre|aftar|afer|atfer|afte)\b", "after", text, flags=re.I)
    return re.sub(r"(?<![a-z])[a-z]{6,10}(?![a-z])", near, text, flags=re.I)


def _live(text, hits):
    """Drop negated hits ("kal nahi, parso"). hits: [(start, end, value)] in text order."""
    keep = [h for h in hits
            if not _NEG_BEFORE.search(text[:h[0]][-24:]) and not _NEG_AFTER.search(text[h[1]:][:24])]
    # "Tuesday, not Wednesday": the "not" is about the day after it.
    keep += [h for h in hits if h not in keep and not _NEG_BEFORE.search(text[:h[0]][-24:])
             and any(n[0] > h[1] and re.fullmatch(r"\W*not (?:on |in the )?", text[h[1]:n[0]], re.I) for n in hits)]
    keep.sort()
    clauses = _clauses(text)

    def neg_clause(h):
        s, e = next(((s, e) for s, e in clauses if s <= h[0] < e), (0, len(text)))
        return bool(_NEG_CLAUSE.search(text[s:e]))
    if len({h[2] for h in keep}) > 1:
        keep = [h for h in keep if not neg_clause(h)] or keep
    return keep


# "I will not be home tomorrow": the "not" is far from the day, but the day is still out.
_ABSENT = re.compile(
    r"\b(?:not|won'?t|can'?t|cannot|never)\b(?: \w+){0,2} (?:home|available|there|free|around|reachable|possible)\b|\bghar (?:pe |par |pr |me |mein )?(?:koi )?(?:nahi|nahin|nhi)\b|\b(?:nobody|no one)(?: will be| is|'s)?(?: at)? (?:home|there|available|around)\b"
    r"|\b(?:nahi|nahin|nhi) (?:rahunga|rahungi|rahenge|hu|hoon|milunga|milungi|ho paunga)\b|घर (?:पर |में )?नहीं|नहीं (?:रहूं|रहूँ|मिलूं|मिलूँ)|வீட்டில் இருக்க மாட்|வீட்டில் இல்லை", re.I)


# "I can't take it tomorrow", "I have to go out tomorrow evening": the day beside these words is out. The object has to
# be the parcel, so that "can't wait to get it tomorrow" and "can't take leave tomorrow" say nothing about the day.
_CANNOT = re.compile(
    r"(?<!you )\b(?:can'?t|can ?not|could ?n'?t|could not|won'?t|will not|unable to|not able to|not (?:be )?possible (?:for me )?to|not going to)(?: be able to)?(?: possibly| really| even)?"
    r" (?:take|receive|collect|accept|get|do|make|pick(?: up)?|manage)(?: up)?(?: (?:it|this|that|them|(?:(?:the|my|this|your|any|a) )?(?:delivery|deliveries|orders?|parcels?|packages?|products?|items?|courier)))?(?: up| myself| personally| in person)?"
    r"(?=\s*(?:$|[^\w\s]|(?:on|in the|at|this|coming|next|today|tonight|sorry|please|pls|sir|as|come|only|(?:day|after|to?m)\w*|mon|tue|wed|thu|fri|sat|sun|morning|afternoon|evening|night|\d)))"
    r"|\b(?:nahi|nahin|nhi) (?:le|receive kar|collect kar) (?:pa+u\w*|pa+y?enge|sakt\w*|saku\w*)|नहीं ले (?:पाऊ|पाएं|पायें|सकत|सकू)\S*|(?:எடுக்க|வாங்க) முடிய(?:ாது|ல)\S*", re.I)
_GOING_OUT = re.compile(
    r"(?<!don't )(?<!dont )(?<!not )\b(?:(?:have|has|need|got) to (?:go|leave|travel|step out)|(?:going|stepping|heading) (?:out|away)|(?:i'?m|i am|i'?ll be|i will be|we are|we'?ll be|we will be) out)\b(?! for delivery)(?: (?:out|away|of|for|to|town|station|somewhere|office|work|some|my|the|a|urgently|early)\b)*"
    r"|\b(?:bahar|baahar) (?:ja\w*|rah\w*)(?: (?:hai|hain|hu|hoon|hun|rah\w*|pad\w*))*|बाहर (?:जा|रह)\S*(?: (?:है|हूँ|हूं|हैं|रहा|रही|रहे|पड़\S*))*|வெளியே (?:போக|போற|போறேன்|செல்ல)\S*(?: (?:வேண்டும்|வேணும்))?", re.I)
# "I'm busy tomorrow", "please skip tomorrow", "kal meeting hai": something else fills that day.
_TIED_UP = re.compile(
    r"(?<!not )(?<!n't )(?<!never )(?<!no longer )\b(?:(?:very |quite |really |too |fully |a bit |super |all )*(?:busy|occupied|tied up|unavailable)|(?:stuck|held up)(?: (?:at|in|with) (?:my |the |a )?\w+)?|(?:have|has|got|having|in|at) (?:a |an |my |some |the |back to back |\w+'?s |important |office )*(?:meetings?|appointments?|interview|exams?|function|wedding|surgery)"
    r"|leaving (?:town|the city|for (?!home\b)\w+)|there(?:'s| is| will be|'ll be) (?:nobody|no one)|something (?:has |have |else )?(?:came|come) up|plans? (?:have |has |got )?changed|(?:never ?mind|forget)|(?:busy|meeting|appointment|exam|kaam|function|shaadi|shadi) (?:hu|hoon|hun|hai|hain|rahu\w*|rahen\w*|rahega|hoga))\b(?: (?:all day|whole day|the whole day|hu|hoon|hun|hai|hain|rahu\w*|rahen\w*|hoga|with \w+)\b)*"
    r"|(?:व्यस्त|बिज़ी|बिजी|मीटिंग)(?: (?:में|हूँ|हूं|है|हैं|रहूँगा|रहूंगा|रहूँगी|रहूंगी|रहेंगे|होगी))*|(?:பிஸி|மீட்டிங்)\S*(?: (?:இருக்கு|இருக்கிறது|இருப்பேன்|இருக்கேன்))?|\bbusy(?:ya|yaa)? (?:iruk\w*|irup\w*)", re.I)
# "Do not deliver tomorrow", "please skip tomorrow", "kal delivery mat karna": they ask us not to come. A day or a time has
# to follow, or the message to end, so that "don't send the same boy tomorrow" says nothing about the day.
_DO_NOT_COME = re.compile(
    r"(?<!you )(?<!they )\b(?:do not|don'?t|never) (?:come|deliver|send|bring)(?: (?:it|this|that|them|me|us|any ?one|any ?body|some ?one|(?:(?:the|my|this|your|any) )?(?:delivery|orders?|parcels?|packages?|products?|items?|courier)))*(?: (?:over|here|again|to me|home))?"
    r"(?=\s*(?:$|[^\w\s]|(?:(?:on|in|at|by|for|during) )?(?:(?:the|this|coming|next) )*(?:today|tonight|(?:day after )?tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day|(?:mon|tue|wed|thu|fri|sat|sun)\b|morning|afternoon|evening|night|\d|kal\b|parso|please|pls|plz)))"
    r"|\b(?:(?:please |pls |plz )?skip|vara(?:a)? ?vend[a]+m?|varaa?dh?ee?nga|(?:delivery|deliver|order|parcel) (?:mat|na) (?:kar\w*|kij\w*|bhej\w*|la(?:na|o|iye|iyega)))\b"
    r"|(?:डिलीवरी|डिलीवर|ऑर्डर|पार्सल) (?:मत|न) (?:कर|कीज|भेज|ला)\S*|(?:வர|அனுப்ப|கொண்டு ?வர|டெலிவரி செய்ய) ?வேண்டாம்|(?:வரா|அனுப்பா|செய்யா)தீ\S*", re.I)
_FILLED = (_TIED_UP, _DO_NOT_COME)
_BESIDE = r"(?:\s|\b(?:on|in|at|for|the|this|coming|or|and|either|ko|ya|aur|bhi|too|itself)\b|को|या|और|अलग|அன்று|அல்லது)*"


def _turned_down(text, hits):
    """[(start, end, days)]: each stretch that says no to a day or a time, with the hits it rules out."""
    out = []
    for a, b in _clauses(text):
        for pattern in (_CANNOT, _GOING_OUT, *_FILLED):
            m = pattern.search(text, a, b)
            if not m or pattern is not _CANNOT and _AFTER_HOURS.search(text[a:b]):
                continue
            if pattern in _FILLED and (_CLOCK.search(text, a, b) or _someone_home(text)):
                continue  # "meeting at 11 tomorrow, come after that", "I'm busy tomorrow but my wife will be home"
            words = sorted([(h[0], h[1], h) for h in hits if a <= h[0] < b]
                           + [(x.start(), x.end(), None) for p in _SLOTS.values() for x in p.finditer(text, a, b)])
            start, end, days = m.start(), m.end(), []
            named_first = pattern in _FILLED and any(h and e <= start for _, e, h in words)  # "kal exam hai parso bhejna"
            for s, e, h in () if named_first else words:  # what follows at once: "tomorrow morning or Tuesday"
                if s >= end and re.fullmatch(_BESIDE, text[end:s], re.I):
                    end = e
                    days += [h] if h else []
            if not days:  # "tomorrow evening I can't receive it"
                for s, e, h in reversed(words):
                    if e > start or days and not re.fullmatch(_BESIDE, text[e:start], re.I) or _SUITS.search(text, a, s) or _SUITS.search(text, e, start):
                        continue
                    start = s
                    days += [h] if h else []
            others = [h for h in hits if h not in days]
            around = text[:start] + " " * (end - start) + text[end:]
            wanted = {n for n, p in _SLOTS.items() if p.search(around)}
            named = {n for n, p in _SLOTS.items() if p.search(text, start, end)}
            if not others and wanted - named and (named or pattern is not _CANNOT):
                days = []  # "can't take it tomorrow evening, morning is ok": the day still suits
            out.append((start, end, days))
    return out


# "Monday next week" is not the Monday that comes first.
_WEEK_AHEAD = r"(?:(?:next|nxt|agle|agla|aane ?wale|coming) (?:week|wk|hafte|hafta|saptah|weak)|week after|adu(?:t|th|tth)+a va+ram\w*|अगले (?:हफ्ते|हफ़्ते|सप्ताह)|अगला (?:हफ्ता|हफ़्ता)|அடுத்த வாரம?\S*)"
_BETWEEN = r"(?:\s|-|\(|\b(?:on|the|of|in|ko|ke|ka|mein|me|hi|every|morning|afternoon|evening|night|subah|dopahar|shaam|sham|kaalai|maalai|kizhamai|kilamai)\b|को|के|में|का|सुबह|दोपहर|शाम|காலை|மாலை|மதியம்|கிழமை|அன்று)*"
_WEEK_BEFORE = re.compile(rf"(?P<not>\bnot\s+(?:in\s+)?)?(?<![a-z]){_WEEK_AHEAD}(?:,|{_BETWEEN})\s*(?:on |ke |के )?$", re.I)
_WEEK_AFTER = re.compile(rf"^[^\s,.;!?]*{_BETWEEN}{_WEEK_AHEAD}(?![a-z])", re.I)


def _a_week_on(text, m):
    before = _WEEK_BEFORE.search(text[:m.start()])
    return bool(before and not before["not"] or _WEEK_AFTER.search(text[m.end():]))


_NEXT = re.compile(r"(?:\b(?:next|agle|agla)|अगले|அடுத்த)\s+$", re.I)  # "next Monday", said on a Monday


def _next_dom(today, day):
    for i in range(62):
        d = today + timedelta(days=i)
        if d.day == day:
            return d


# Why a day does not suit, and what is said about a day that does. Each is matched to the day it stands closest to.
_BUSY = re.compile(
    r"(?<![a-z])(?:out|away|busy|travel\w*|bahar|baahar|gaon|office|work|kaam|duty|shift|meeting|exams?|paper|interview|shaadi|shadi|wedding|marriage|function|party|holiday"
    r"|hospital|doctor|school|college|flight|train|velai|veliya|kalyanam)(?![a-z])"
    r"|\b(?:will be|i'?m|i am|going|leaving) (?:in|to|for) (?!home|the evening|the morning|the afternoon)[a-z]+"
    r"|बाहर|गाँव|गांव|ऑफिस|ऑफ़िस|काम|ड्यूटी|मीटिंग|परीक्षा|एग्जाम|एग्ज़ाम|पेपर|इंटरव्यू|शादी|फंक्शन|अस्पताल|डॉक्टर|व्यस्त|बिज़ी|बिजी|सफर|सफ़र"
    r"|வெளியூ|வெளியே|வெளில|வேலை|ஆபீஸ்|அலுவலக|மீட்டிங்|கல்யாண|திருமண|பரீட்சை|தேர்வு|எக்ஸாம்|மருத்துவமனை|பிஸி|ஊருக்கு|பயண", re.I)
# "after office", "deliver to my office", "office ke baad": the office is part of the plan, not a reason to stay away.
_BUSY_BEFORE = re.compile(r"\b(?:after|to|from|before|sort|help|find|figure|run|ran)\s+(?:my |the )?$", re.I)
_BUSY_AFTER = re.compile(r"^\s*(?:(?:ke|se|ka) (?:baad|pehle)|(?:pe|par|me|mein) (?:bhej|de |dena|deliver)|for delivery|के बाद|से पहले|(?:पर|में) (?:भेज|दे)|முடிந்த|முடிஞ்ச|க்கு (?:பிறகு|அனுப்ப))", re.I)
_SUITS = re.compile(
    r"(?<![a-z])(?:come|deliver\w*|send|bring|drop|please|pls|plz|prefer\w*|suits?|works|better|best|good|fine|ok|okay|convenient|free|available|aana|aao|aaiye|aa ?ja\w*|bhej\w*|de ?do|de ?dena|laana|le aao|chalega|rakh\w*|theek|thik"
    r"|vaanga|vanga|anuppunga|kondu)(?![a-z])|आना|आइए|आइये|आओ|आ जा\S*|भेज\S*|दे दो|दे देना|ले आ\S*|डिलीवर\S*|चलेगा|வாங்க|வாருங்|வரவும்|வரலாம்|வந்த|அனுப்|கொண்டு|டெலிவரி", re.I)
# Reasons strong enough to rule out a day even when it is the only one named.
_BUSY_ALONE = re.compile(
    r"(?<![a-z])(?:(?:i ?a?'?m|am|be|are|going) (?:out|away|travell?ing)|bahar|baahar|exams?|shaadi|shadi|wedding|veliya|kalyanam|is (?:an? )?(?:problem|issue|difficult|tough|not good|not ok(?:ay)?|not convenient)|(?:can'?t|cannot|won'?t) be there|(?:mushkil|dikkat|problem) (?:hai|hoga|hogi))(?![a-z])|मुश्किल|बाहर|परीक्षा|एग्जाम|एग्ज़ाम|शादी|வெளியூ|வெளியே|கல்யாண|திருமண|பரீட்சை|தேர்வு", re.I)
_CORRECTS = re.compile(r"(?<![a-z])(?:actually|sorry|no wait|wait|rather|make it|change (?:it )?to|i mean|matlab|balki|instead|nahi+|nahin|no)(?![a-z])|बल्कि|मतलब|नहीं|இல்ல|மன்னிக்க", re.I)


def _suiting(text, hits):
    """Split the hits into those that suit and those the customer gave a reason against, then prefer the ones
    named beside a delivery word: "kal office hai, mangalwar ko aana" leaves Tuesday."""
    if len({h[2] for h in hits}) < 2:
        return hits, []
    busy, wanted = set(), set()
    for a, b in _clauses(text):
        near = [h for h in hits if a <= h[0] < b]
        if not near:
            continue
        gap = lambda m, h: h[0] - m.end() if h[0] >= m.end() else m.start() - h[1]
        for pattern, found in ((_BUSY, busy), (_SUITS, wanted)):
            for m in pattern.finditer(text, a, b):
                if pattern is _BUSY and (_BUSY_BEFORE.search(text[:m.start()][-24:]) or _BUSY_AFTER.search(text[m.end():][:24])):
                    continue
                found.add(min(near, key=lambda h: (pattern is _SUITS and h in busy, gap(m, h))))
    out = [h for h in hits if h in busy and h not in wanted]
    left = [h for h in hits if h not in out]
    if not left:
        return [], hits
    left.sort()
    for one, two in zip(left, left[1:]):  # "tomorrow or Thursday works": what suits one suits the other
        if re.fullmatch(r"\W*(?:or|ya|and|aur|या|और|அல்லது|&|/)\W*(?:on )?", text[one[1]:two[0]], re.I) and {one, two} & wanted:
            wanted |= {one, two}
    return ([h for h in left if h in wanted] or left) if len({h[2] for h in left}) > 1 else left, out


def find_dates(text, today):
    return read_dates(text, today)[0]


_AWAY = re.compile(r"(?<![a-z])(?:out of (?:station|town)|away|travel\w*|not (?:at home|available|in town)|bahar|gaon|busy)(?![a-z])|बाहर|गाँव|गांव|வெளியூ", re.I)
_UNTIL_BEFORE, _UNTIL_AFTER = re.compile(r"(?:\btill|\buntil|\bupto|\bup to)\s*(?:the\s*)?$", re.I), re.compile(r"^\s*(?:tak(?![a-z])|तक|வரை)", re.I)


_THROUGH = re.compile(r"\s*(?:to|till|until|through|thru|se|से|-|–)\s*(?:the )?", re.I)
_PART = re.compile(r"[,.;!?\n]|(?<![a-z])(?:but|and|lekin|magar)(?![a-z])|लेकिन|ஆனால்", re.I)


def _busy_range(text, hits):
    """"Busy Monday to Wednesday": the first and the last day, or None. "To" is also Hindi for "then", so this looks
    before the message is split there, and leaves "busy Monday to Wednesday aana" alone."""
    for one, two in zip(hits, hits[1:]):
        if not _THROUGH.fullmatch(text[one[1]:two[0]]):
            continue
        start = max((m.end() for m in _PART.finditer(text, 0, one[0])), default=0)
        end = next((m.start() for m in _PART.finditer(text, two[1])), len(text))
        for pattern in (_TIED_UP, _GOING_OUT, _CANNOT, _ABSENT, _AWAY, _DO_NOT_COME):
            m = pattern.search(text, start, end)
            if m and not _SUITS.search(text[start:m.start()] + " | " + text[m.end():end]):
                return one, two


def read_dates(text, today, spans=None):
    """(days that suit, days that do not). `spans` collects where each kind stands in the text."""
    hits, taken, away = [], [], []

    def add(s, e, value):
        if value and not any(s < b and a < e for a, b in taken):
            taken.append((s, e))
            hits.append((s, e, value))

    def month_day(day, month):
        for year in (today.year, today.year + 1):
            try:
                d = date(year, month, day)
            except ValueError:
                continue
            if d >= today:
                return d

    for m in _IN_N.finditer(text):
        n = (m[1] or m[2]).lower()
        add(m.start(), m.end(), today + timedelta(days=int(n) if n.isdigit() else _NUM[n]))
    for m in _DM.finditer(text):
        add(m.start(), m.end(), month_day(int(m[1]), _MONTHS[m[2].lower()]))
    for m in _MD.finditer(text):
        add(m.start(), m.end(), month_day(int(m[2]), _MONTHS[m[1].lower()]))
    for m in _SLASH.finditer(text):
        if 1 <= int(m[2]) <= 12:
            add(m.start(), m.end(), month_day(int(m[1]), int(m[2])))
    for m in _DAY.finditer(text):
        add(m.start(), m.end(), _next_dom(today, int(m[1] or m[2])))
    for offset, pattern in _REL:
        for m in pattern.finditer(text):
            if offset in (1, 2):  # kal/parso also mean "yesterday" and the day before
                s, e = next(((s, e) for s, e in _clauses(text) if s <= m.start() < e), (0, len(text)))
                if m[0].lower() in ("kal", "parso", "कल", "परसों") and _PAST.search(text[s:e]):
                    taken.append((m.start(), m.end()))
                    continue
            add(m.start(), m.end(), today + timedelta(days=offset))
    for i, pattern in enumerate(_WEEKDAYS):
        for m in pattern.finditer(text):
            ahead = (i - today.weekday()) % 7 or 7 * bool(_NEXT.search(text[:m.start()]))
            add(m.start(), m.end(), today + timedelta(days=ahead % 7 + 7 if _a_week_on(text, m) else ahead))
    refused = []
    through = _busy_range(text, sorted(hits))
    if through:
        first, last = through[0][2], through[1][2]
        last += timedelta(days=7 * (last < first))
        away += [first + timedelta(days=i) for i in range(min((last - first).days, 14) + 1)]
        refused += through
        hits = [h for h in hits if h not in through]
    if _AWAY.search(text):  # "I am out of station till Friday" offers no day up to Friday
        for h in list(hits):
            if _UNTIL_BEFORE.search(text[:h[0]][-14:]) or _UNTIL_AFTER.search(text[h[1]:][:8]):
                hits.remove(h)
                away += [today + timedelta(days=i) for i in range((h[2] - today).days + 1)]
    for a, b in _clauses(text):
        if _ABSENT.search(text[a:b]):
            out = [h for h in hits if a <= h[0] < b]
            hits, away = [h for h in hits if h not in out], away + [h[2] for h in out]
    for _, _, days in _turned_down(text, hits):
        refused += days
        hits, away = [h for h in hits if h not in days], away + [h[2] for h in days]
    everything = sorted(hits)
    kept, _ = _suiting(text, _live(text, everything))
    if len(everything) and len({h[2] for h in everything}) == 1 and _BUSY_ALONE.search(text) and not _SUITS.search(text) \
            and not _AFTER_HOURS.search(text) and not any(p.search(text) for p in _SLOTS.values()) and not _CLOCK.search(text):
        kept = []  # "kal main bahar hu" names the one day that does not suit
    if spans is not None:
        spans += [(h, h in kept) for h in sorted([*everything, *refused])]
    good = [h[2] for h in kept]
    return good, sorted({*away, *(h[2] for h in hits)} - set(good))


_AFTER_HOURS = re.compile(r"(?<![a-z])(?:after|before|till|until|ke baad|se pehle|tak)(?![a-z])|के बाद|से पहले|तक|பிறகு|வரை", re.I)
# "Before lunch" is a morning, "before evening" an afternoon. The new word keeps the length, so positions stay right.
_BEFORE = (
    ("morning", re.compile(r"(?<![a-z])(?:(?:before|b4) (?:the )?(?:lunch(?: ?time)?|noon|afternoon|midday)|pre[ -]?lunch|(?:lunch|dopahar|dophar|dopeher)(?: time)? (?:se|ke|k) (?:pehle|pahle|phle))(?![a-z])"
                           r"|(?:दोपहर|लंच) (?:से|के) पहले|(?:மதியத்துக்கு|மதியத்திற்கு|மதியம்|லஞ்சுக்கு|லஞ்ச்) ?முன்\S*", re.I)),
    ("afternoon", re.compile(r"(?<![a-z])(?:before (?:the )?evening|(?:shaam|sham) se (?:pehle|pahle|phle))(?![a-z])|शाम से पहले|(?:மாலைக்கு|மாலை) ?முன்\S*", re.I)))


def _before(text):
    for word, pattern in _BEFORE:
        text = pattern.sub(lambda m: word.ljust(len(m[0])), text)
    return text


_HOURS = re.compile(
    r"(?<![\d:./-])(?P<a>\d{1,2})(?::(?P<m>\d\d))?\s*(?:and|to|till|-|–|&|se|से|முதல்)\s*(?P<b>\d{1,2})(?::\d\d)?(?![\d:/-]|(?:st|nd|rd|th)|\s*(?:days?|din|दिन|நாள்|weeks?|hours?|hrs?|ghante|min\w*|am|pm|baje|बजे|மணி|(?:jan|feb|dec|nov)\w*))", re.I)


def find_slot(text, spans=()):
    """`spans` is what read_dates noted: a time beside a day that does not suit is not the time they want."""
    text = _before(_GREET.sub(" ", text))
    hits = sorted((m.start(), m.end(), slot) for slot, p in _SLOTS.items() for m in p.finditer(text))
    if any(good for _, good in spans):
        for a, b in _clauses(text):
            near = [(h, good) for h, good in spans if a <= h[0] < b]
            if near:
                hits = [h for h in hits if not a <= h[0] < b or
                        min(near, key=lambda x: max(x[0][0] - h[1], h[0] - x[0][1]))[1]]
    no = _turned_down(text, [h for h, _ in spans])
    if hits and no:
        hits = [h for h in hits if not any(a <= h[0] < b for a, b, _ in no)]
        if not hits:
            return None
    live, _ = _suiting(text, _live(text, hits))
    if live:
        if len({h[2] for h in live}) > 1 and re.search(r"(?<![a-z])(?:or|ya)(?![a-z])|\bया\b|அல்லது", text[live[0][1]:live[-1][0]], re.I):
            return live[0][2]
        return live[-1][2]
    if hits:  # only negated slots were named
        return None
    # "between 2 and 4 pm" starts at 2 pm, so a range is judged by its first hour.
    text = re.sub(r"(?<!\d)(\d{1,2})\s*(?:and|to|-|–|se|से)\s*\d{1,2}\s*(am|pm|baje|बजे|மணி)", r"\1 \2", text, flags=re.I)
    # "Between 10 and 12" has no am or pm: its first hour still tells the time of day.
    text = _HOURS.sub(lambda m: f"{m['a']} baje" if 1 <= int(m["a"]) <= 12 and 1 <= int(m["b"]) <= 12 and int(m["a"]) != int(m["b"]) else m[0], text)
    text = re.sub(r"\b(after|by|around|post|at|before)\s+(\d{1,2})(?![\d:.]|\s*(?:st|nd|rd|th|am|pm|baje|bje|o'?clock|days?|din|weeks?|min\w*|hours?|hrs?)\b)", r"\1 \2 baje", text, flags=re.I)
    text = re.sub(r"\b(?:b4|before)\s+(?:12|noon)\b(?:\s*pm)?|\b12 (?:baje )?se pehle\b", "11 am", text, flags=re.I)
    m = None
    for m in _CLOCK.finditer(text):
        pass
    if m and 1 <= int(m[1]) <= 23:
        hour, half = int(m[1]), m[3].lower()[0]
        if hour in (7, 8) and half not in "ap" and (hour == 7 or re.search(r"\bafter\s*$", text[:m.start()], re.I)
                                                   or re.match(r"\s*(?:ke )?(?:baad|के बाद|बाद|க்கு (?:மேல்|பிறகு))", text[m.end():], re.I)):
            hour += 12  # "after 7" is when people are back from work
        if half == "p" and hour < 12:
            hour += 12
        elif half != "a" and hour < 7:  # "5 baje" is an evening time for a courier
            hour += 12
        return "morning" if hour < 12 else "afternoon" if hour < 16 else "evening"
    return "any" if _ANY.search(text) else None


# ---------------------------------------------------------------- intents

OPT_OUT = re.compile(
    r"^\W*(?:please\s+|pls\s+|plz\s+)?(?:stop|unsubscribe|opt[ -]?out|stop all|stopall|स्टॉप|बंद करो|बंद कीजिए|ஸ்டாப்|நிறுத்து\S*)(?:\s+(?:please|pls|now|it|this))?\W*$"
    # "Band karo ye sab", "ab bas band kar do", "stop all this", as a whole message.
    r"|^\W*(?:(?:please|pls|plz|bhai|yaar|arre|are|ab|bas|abhi|sab|ye|yeh|yah|isko|ise|sab kuch)\s+)*band\s+(?:karo|kar ?do|kar ?dijiye|kijiye|kariye|karna|karein|kare)(?:\s+(?:ye|yeh|yah|sab|sab kuch|isko|ise|ab|abhi|na|please|pls|plz|bhai|yaar))*\W*$"
    r"|(?:^|[,.!;])\W*(?:please\s+|just\s+|and\s+)?stop\s+(?:all\s+)?(?:this|these|everything|it all)(?:\s+(?:now|please))?\W*$"
    r"|^\W*(?:(?:कृपया|प्लीज़?|भाई|अब|बस|ये|यह|सब|इसे|इसको)\s+)*बंद\s+(?:करो|कर दो|कर दीजिए|कीजिए|करें|करिए)(?:\s+(?:ये|यह|सब|इसे|अब|प्लीज़?|भाई))*\W*$"
    r"|^\W*(?:(?:இதை|இதெல்லாம்|எல்லாம்|எல்லாத்தையும்|தயவுசெய்து)\s+)+நிறுத்\S*\W*$"
    r"|\bunsubscribe\b|\bopt(?:ing)?[ -]?(?:me )?out\b"
    r"|\bstop\s+(?:(?:sending|the|these|this|all|your|my|any|more|me|to|bhejna|karo|order|delivery)\s+)*(?:updates|reminders?|alerts?|messag\w*|msgs?|messaging|text\w*|sms|contact\w*|whatsapp\w*|spam\w*|chat\w*)"
    r"|\b(?:do not|don'?t|dont|never)\s+(?:ever\s+)?(?:message|msg|text|contact|whatsapp|sms|spam)\b"
    r"|\b(?:do not|don'?t|dont|no more|stop)\s+(?:send\w*\s+)?(?:me\s+)?(?:any\s+|more\s+|any more\s+)*(?:messages|msgs|texts|sms)\b"
    r"|\bremove (?:me|my number)\b"
    r"|\b(?:message|messages|msg|msgs|sms|whatsapp)\b(?:\s+\w+){0,2}\s+(?:band|mat|nahi bhej\w*)\b"
    r"|\b(?:band karo|mat bhejo|mat karo)\s+(?:ye\s+|yeh\s+)?(?:message|msg|messages|sms)"
    r"|(?:मैसेज|मेसेज|संदेश|मैसेज़).{0,18}(?:बंद|मत|न भेज|नहीं भेज)|(?:बंद|मत).{0,12}(?:मैसेज|मेसेज|संदेश)"
    r"|(?:செய்தி|மெசேஜ்|மெசேஜ).{0,24}(?:வேண்டாம்|அனுப்பாத|அனுப்ப வேண்டாம்|நிறுத்)"
    r"|\bmessage\s+(?:anuppa\s*dheenga|anuppadheenga|venda\w*)", re.I)
# "No more messages" in the words people use. These are our own rules, so an opt-out never waits for the model.
# "Updates" counts and "update" alone does not: "no update on my order yet" is a complaint.
_UPDATES = (r"(?:(?:updates|reminders?|alerts?)(?! (?:since|yet|till|until|after|so far)\b)(?! (?:ky[uo]\w* )?(?:nahi|nahin|nhi) (?:bheja|bheje|bhej (?:rah|sak)|bhejt|aa|mil|de))"
            r"|(?<!address )(?<!number )update(?= (?:mat bhej|(?:nahi|nahin|nhi) chah|vendam|venam))|अपडेट(?:्स)?(?= (?:मत|नहीं चाहि|बंद|न भेज))|रिमाइंडर\S*|अलर्ट\S*|அப்டேட்\S*(?= (?:வேண்டா|வேணா|அனுப்பாத))|ரிமைண்டர்\S*)")
_MSG = _UPDATES[:-1] + r"|messages?|mess?ages?|mesages?|msgs?|mesgs?|sms|texts|whats ?app|notifications?|मैसेज\S*|मेसेज\S*|संदेश\S*|एसएमएस|மெசேஜ\S*|மெஸேஜ\S*|மேசேஜ\S*|செய்தி\S*|எஸ்எம்எஸ்)"
_GOODS = r"(?:orders?|parcels?|packages?|products?|items?|delivery|saa?maa?n|courier|it|but|lekin|par|cancel|ऑर्डर|पार्सल|सामान|लेकिन|पर|ஆர்டர்\S*|பார்சல்\S*|ஆனால்)"
_SEEN = r"(?:miss|got|saw|read|received|mil[ae]?|mila|aaya|aya|dekha|dekh|padha|मिला|आया|देखा|पढ़ा|வந்த\S*|பார்த்த\S*|vandhu\w*|pa+rth\w*)"
_GAP = rf"(?:[ ]+(?!{_GOODS}(?!\S)|{_SEEN}(?!\S))[^\s,.;!?।]+){{0,4}}?[ ]+"
_NOT_WANTED = (r"(?:(?:nahi|nahin|nhi|nai|nahii|नहीं|नही)[ ]+(?:chah?iye|chaiye|chahie|cha+hiy?e|chaht[aie]|mangta|bhej\w*|kar(?:o|na|iye|e|ein)|चाहिए|चाहिये|चाहता|चाहती|चाहते|भेज\S*)|(?:mat|bandh?|na)[ ]+(?:kar|bhej|do|kij|kr)\w*"
               r"|मत[ ]+(?:कर|भेज)\S*|(?:न|ना)[ ]+(?:कर|भेज)\S*|बंद\S*|रोक\S*|rok(?:o|na|iye|dena|do| do| dena| dijiye| lo)?(?![a-z])"
               r"|vend?h?a+m?|vena+m?|theva+i ?ill?a\w*|(?:vara|anuppa|panna)? ?koo?da+(?:dh?|th?)h?u|niru(?:t|th)+\w*|(?:an+up+|pan+|po+d+|se[iy]+y*)a+(?:dh?|th?)+h?[ei]+\w*"
               r"|வேண்டாம்|வேணாம்|வேண்டா|வேணா|தேவையில்ல\S*|தேவை இல்ல\S*|(?:வர|அனுப்ப)க்? ?கூடாது|நிறுத்\S*|(?:அனுப்ப|பண்ண|போட|செய்ய|குடுக்க|கொடுக்க)ாத\S*)")
_NO_MSG = re.compile(
    rf"(?<![a-z]){_MSG}(?![a-z]){_GAP}{_NOT_WANTED}"
    rf"|(?<![a-z]){_NOT_WANTED}(?:[ ]+(?:ab|aur|koi|ye|yeh|aap ?ke|tumhare|mujhe|enakku|me|अब|और|कोई|ये|आपके|मुझे|இனி|இனிமே\S*|எனக்கு))*[ ]+{_MSG}(?![a-z])"
    rf"|(?<!you )(?<!they )(?<!people )(?<!guys )\b(?:do not|don'?t|dont|no longer|not|never|no need)\b[ ]+(?:want|need|wish|like|interested|to|for|send)\b{_GAP}{_MSG}\b"
    rf"|\b(?:do not|don'?t|dont|no longer|not) (?:want|need|send(?: me| us)?|no need for)[ ]+{_MSG}\b"
    rf"|\bno (?:need (?:to|for) |(?:more |further |such |other )+){_MSG}\b(?! (?:on|about|regarding) )|^\W*(?:please |pls |plz )?no (?!updates\W*$){_MSG}(?: please| pls| plz| again)*\W*$"
    rf"|(?<![a-z]){_MSG}(?![a-z])[^.!?\n]{{0,40}}[,.!]\W*(?:please |pls |ab |aur )?(?:mat (?:bhej|kar)\w*|band kar\w*|मत (?:भेज|कर)\S*|don'?t send(?: them)?|stop(?: it)?)\W*$"
    r"|\b(?:take|get) (?:me|my (?:name|number)) off (?:this|the|your) list\b"
    rf"|\b(?:quit|end|cease|halt)[ ]+(?:sending |all |these |the |your |me )*(?:{_MSG}|messaging|texting|contacting)\b", re.I)
# Said about calls, or without naming messages: an opt-out only when they do not also ask for the parcel.
_OPT_WEAK = re.compile(
    r"\bstop\s+sending(?:\s+(?:me|us|this|these|it|them|all|anything|everything|stuff|now|again|please|pls))*\W*(?:$|[,.;!?\n])|\bstop bhejna\b"
    r"|^\W*(?:(?:please|pls|plz|just|hey|sir|bhai|ab|mujhe|aur|i|we|really|enakku|inime\w*|अब|मुझे|और|இனிமே\S*|எனக்கு)\W+)*"
    r"(?:(?:stop|quit) (?:calling|phoning|ringing)(?: me| us)?|(?:do not|don'?t|dont|never) (?:ever )?(?:call|phone|ring|disturb)(?: me| us)? (?:again|any ?more|ever)|(?:do not|don'?t|dont) (?:want|need) (?:any |more |your |these |to (?:get|receive) |further )*calls?|no (?:more|further) calls?"
    r"|(?:koi |aap ?ka |aur )*(?:calls?|phone) (?:nahi|nahin|nhi) chah?iye|(?:कोई |और |आपका )*(?:कॉल|फोन|फ़ोन) नहीं (?:चाहिए|चाहिये)|(?:calls?|phone) (?:venam|vendam|venaam)|(?:கால்|போன்) (?:வேண்டாம்|வேணாம்))"
    r"(?:\W+(?:please|pls|plz|again|any ?more|ever|now|sir|ok|thanks|to me|from you))*\W*$", re.I)
# Talk of messages and of not wanting something, without saying which: we ask.
_UNCLEAR_STOP = re.compile(
    r"^\W*(?:(?:please|pls|plz|bhai|ab|mujhe|enakku|अब|मुझे|இனிமே\S*|எனக்கு)\W+)*(?:(?:do not|don'?t|dont) send (?:me |us )?(?:anything|any more)|(?:mujhe )?(?:kuch|kuchh) (?:bhi )?mat bhej\w*|(?:कुछ|कुछ भी) मत भेज\S*|(?:edhuvum|ethuvum|onnum) (?:anup+a+(?:dh?|th?)+\w*)|(?:எதுவும்|ஒண்ணும்) அனுப்பாத\S*)(?:\W+(?:please|pls|again|any ?more|ab|now))*\W*$", re.I)
_MSG_WORD, _GOODS_WORD = re.compile(rf"(?<![a-z]){_MSG}(?![a-z])", re.I), re.compile(rf"(?<!\S)(?!(?:it|but|lekin|par|लेकिन|पर)(?!\S)){_GOODS}(?!\S)", re.I)


def stop_or_return(text):
    """The answer to "stop the messages, or cancel the order?"."""
    text = normalise(text)
    if _MSG_WORD.search(text) or re.search(r"\b(?:stop|first|pehla|pehle wala|1)\b|पहला|முதல்", text, re.I):
        return {"opt_out"}
    if _GOODS_WORD.search(text) or re.search(r"\b(?:cancel\w*|return\w*|second|dusra|2)\b|रद्द|वापस|दूसरा|ரத்து|இரண்டா", text, re.I):
        return {"rto"}
    return set()


# "Stop the boy from calling at midnight", "stop delivery at my office, bring it home": something should stop, not the order.
_STOP_PART = re.compile(
    r"\b(?:stop|quit)\s+(?:(?:the|this|my|your|ur|that|those|these|all|any)\s+)*(?:deliver\w*|orders?|parcels?|courier|driver|rider|boy|guy|man|person|people|sending|coming|calling|phoning|ringing|knocking|bringing|leaving|visiting|attempting)\b"
    r"[^,.;!?\n]*?(?=[,.;!?\n]|\s(?:come|bring|deliver|send|and|but|instead|rather|just|please|pls|i|i'm|we)\b|$)", re.I)
_LATE = re.compile(r"\b(?:mid ?nights?|nights?|late|(?:1[0-2]|[1-6]) ?am|raat|raathri|early|odd (?:hours?|times?))\b|रात|ராத்திரி|இரவு|நைட்", re.I)
_PLACE_IN_STOP = re.compile(r"\b(?:at|to|in)\s+(?:my |the |this |that |our )?(?:old |other |wrong )?(?:office|work ?place|work|shop|home|house|hostel|pg|address|place|location)\b", re.I)
_STOP_CAPS = re.compile(r"(?<!bus )(?<!Bus )(?<!metro )\bSTOP\b(?!\s+(?:wasting|WASTING))")

_ABUSE = rx(
    "idiots?", "useless", "stupid", "fools?", "moron", "nonsense", "bullshit", "shit", "bastards?", "asshole", "bloody",
    "f+u+c+k\\w*", "f\\*+k?\\w*", "wtf", "go to hell", "worst (?:company|service|courier)", "shut up", "get lost", "pathetic",
    "stop (?:wasting|disturbing|bothering|irritating)", "wasting my time", "don'?t (?:disturb|bother|irritate) me",
    "bekaar", "bekar", "bakwas", "bakwaas", "pagal", "paagal", "dimaag mat", "dimag mat", "dimaag (?:mat )?kha\\w*",
    "pareshan mat", "harami", "haramkhor", "kutt[ae]", "kamin[ae]", "saal[ae]", "chutiy\\w*", "chutia", "madarchod", "mc",
    "bc", "bhenchod", "behenchod", "bhosd\\w*", "gandu", "gadh[ae]", "chor", "muttal", "loosu", "poda",
    "बेकार", "बकवास", "पागल", "परेशान मत", "दिमाग मत", "हरामी", "कुत्ते", "कमीने", "साले", "चूतिय\\S*", "मूर्ख", "निकम्मे", "गधे", "चोर",
    "பயனற்ற", "தொல்லை", "திருட", "முட்டாள்", "லூசு", "போடா", "நாயே", "கேவல", "மோசமான நிறுவன")
_MONEY = rx(
    "discounts?", "refunds?", "cashback", "cash back", "coupons?", "promo(?: code)?", "\\d+ ?% ?(?:off|kam)?", "offers?", "compensat\\w+",
    "free delivery", "for free", "free (?:mein|me)", "muft", "reduce (?:the )?price", "less price", "price kam", "daam kam", "kuch kam",
    "pais[ae]? (?:kab |kaise |kya )?(?:wapas|wapis|kam)(?: (?:kar|de|do|mil)\\w*)?", "money back", "(?:return|give back|give me back) (?:the |my |our )?(?:money|amount|cash)", "waive\\w*", "thallupadi",
    "(?:rs\\.? ?)?\\d+ ?(?:rs|rupees|rupaye|rupay|rupaya)? ?(?:kam|less|off(?!,? (?:[\\w.\'-]+,? ){0,4}(?:road|rd|street|st|marg|lane|ln|nagar|main|cross|highway|circle|chowk|avenue|salai|theru|gali|path|bazaar|expressway|link)(?![a-z])))(?: (?:kar\\w*|kijiye|do|de do))?", "(?:thoda|kuch|price|rate|daam|amount) kam(?: kar\\w*)?", "reduce (?:it )?(?:by )?(?:rs\\.? ?)?\\d+", "(?:kaasu|panam) thiruppi\\w*",
    "कम (?:कर|कीजि|हो सक|में दे)\\S*", "(?:दाम|कीमत|रेट) कम", "(?:காசு|காசை|பணம்|பணத்தை?|பைசா)(?: \\S+)? (?:திருப்பி|திரும்ப)(?: (?:தரு|தர|கொடு|குடு|கிடை|வரு)\\S*)?", "(?:விலை|ரேட்|\\d+ ?(?:ரூபாய்|ரூ)?) ?(?:குறை|கம்மி)\\S*",
    "छूट", "डिस्काउंट", "रिफंड", "रिफ़ंड", "कैशबैक", "ऑफर", "मुफ्त", "मुफ़्त", "(?:पैसे|पैसा) (?:वापस|कम)", "दाम कम",
    "தள்ளுபடி", "ரீஃபண்ட்", "ரீபண்ட்", "சலுகை", "இலவச", "பணத்தை? திரும்ப", "பணம் திரும்ப", "டிஸ்கவுண்ட்", "விலை குறை")
# What the desk may not write without a second look: a discount, a refund, free delivery.
_OFF_ROAD = r"off(?!,? (?:[\w.'-]+,? ){0,4}(?:road|rd|street|st|marg|lane|ln|nagar|main|cross|highway|circle|chowk|avenue|salai|theru|gali|path|bazaar|expressway|link)(?![a-z]))"
_SUM = r"(?:(?:rs\.?|₹|inr) ?\d[\d,]*|\d[\d,]* ?(?:rs|rupees?|rupaye|rupay|rupaya|rupaiya|bucks|₹|/-))"
_PRICE_WORD = r"(?:price|amount|cost|bill|charges?|fees?|total|rate|daam)"
_PROMISE = re.compile(
    r"(?:\bnot|n'?t|\bnever|\bwithout|\bnothing)(?: be| being| get| getting| going to be| going to)?(?: any)? charg(?!\w* (?:your |the )?(?:phone|mobile|battery))\w*|\b(?:no|zero|without)(?: \w+){0,2} (?:charges?|fees?|cost)\b"
    r"|(?:\bnot|n'?t|\bno need) (?:have |need )?to pay(?: (?:anything|any|extra|more|a |for|the delivery|delivery)|(?=\s*(?:$|[.,;!])))|\bpay(?:ing)? nothing\b|\bnothing to pay\b"
    r"|\bknock\w* off (?:\w+ ){0,3}(?:rs\.? ?|₹ ?|inr ?)?\d|\bknock\w* (?:rs\.? ?|₹ ?|inr ?)?\d+ ?(?:\w+ )?off\b"
    r"|\d+ ?(?:rs|rupaye|rupay|rupees?)? ?ki jagah (?:sirf |bas )?(?:rs\.? ?|₹ ?)?\d+ ?(?:rs|rupaye|rupay|rupees?)? ?(?:de\w*|do|di\w*|pay)\b|\d+ ?(?:रुपये|रुपए|रु)? ?की जगह (?:सिर्फ |केवल )?₹? ?\d+ ?(?:रुपये|रुपए|रु)? ?(?:दे|दी)"
    r"|\bkuch (?:bhi )?(?:nahi|nahin|nhi) (?:dena|dijiye)\b"
    rf"|\b(?:reduc|lower|cut|drop|decreas)\w* (?:the |your |its |this |delivery )*{_PRICE_WORD}\b|\breduc\w* (?:it )?(?:by )?{_SUM}|\b{_PRICE_WORD} (?:kam|less|lower)\b|\bless {_PRICE_WORD}\b"
    rf"|{_SUM} (?:\w+ )?(?:{_OFF_ROAD}|kam\b(?! se)|less\b|wapas|wapis|back\b|return)|(?<![\w/])\d+ (?:{_OFF_ROAD}\b|kam\b(?! se)|wap[ai]s(?! (?:aa|bhej|bata|call|ja)))"
    rf"|\b(?:pay|give|paying|de|dena|dijiye) (?:only |just |sirf |bas )+(?:(?:the )?(?:half|aadha|adha)|(?:rs\.? ?|₹ ?|inr ?)?\d)|\b(?:only|just|sirf|bas) (?:pay |have to pay |need to pay |give )?(?:half|aadha|adha|(?:pay|give) (?:rs\.? ?|₹ ?|inr ?)?\d)"
    r"|\b(?:sirf|bas) (?:rs\.? ?|₹ ?)?\d+ ?(?:rs|rupaye|rupay|rupees?)? ?(?:de\w*|do|di\w*)\b|\b(?:aadh[aei]|adha|half) (?:pais[ae]|payment|amount|paym\w*)\b|आध[ाे] (?:पैस|भुगतान)|सिर्फ ₹? ?\d+|பாதி (?:பணம்|காசு)"
    rf"|\b(?:credit|adjust)\w* (?:you |your account |with |by |of |an? |the |amount )*(?:{_SUM}|\d)|{_SUM} (?:\w+ ){{0,3}}(?:credit|adjust)(?:ed)?\b|\d+ (?:will be |is |ko )?(?:credited|adjusted?)\b"
    rf"|\breturn\w* (?:you )?(?:the |your |all |full )*(?:money|{_SUM})|\bmoney (?:will be |is |has been |gets? )?(?:returned|sent back)|\b(?:koi |extra |delivery )?(?:charges?|fees?) (?:nahi|nahin|nhi)\b"
    r"|(?:चार्ज|शुल्क) नहीं|(?:दाम|कीमत|रेट|रुपये|रुपए|रु|₹ ?\d+) (?:कम|वापस)|ரூபாய் (?:திரும்ப|திருப்பி|குறை|கம்மி)|விலை\S* குறை|"
    r"discount|refund|cash ?back|\bfree\b(?! (?:to|on|in|at|now|then|tomorrow|today|tonight|this|next|after|before|for (?:a|the) (?:call|minute|moment))\b)|compensat|\d ?%|% ?off|coupon|voucher|waive|money back|no (?:extra )?charge|muft|ch?hoot\b"
    r"|\bpais[ae] (?:wapas|wapis)|छूट|डिस्काउंट|रिफ|कैशबैक|मुफ|फ्री|(?:पैसे|पैसा) वापस|முஃ?ப்த்|வாபஸ்|தள்ளுபடி|ரீ(?:ஃ)?பண்ட்|ரீஃபண்ட்|இலவச|பண(?:ம்|த்தை) (?:திருப்பி|திரும்ப)", re.I)


def promises_money(text, amount=None):
    text = normalise(text)
    if amount:  # "please pay only ₹399" names the price of the order, so it gives nothing away
        text = re.sub(rf"\b(?:only|just|sirf|bas|सिर्फ|केवल)\s+(?:pay\s+)?(?=(?:rs\.?|₹|inr)?\s?{re.escape(str(amount))}(?!\d))", " ", text, flags=re.I)
    return bool(_PROMISE.search(text))


# A question about money back, as opposed to a wish for a lower price.
_REFUND = re.compile(r"\brefund\w*|\bmoney back\b|\b(?:return|give back|give me back) (?:the |my |our )?(?:money|amount|cash)\b|\bpais[ae]? (?:kab |kaise |kya )?(?:wapas|wapis)\b|\b(?:kaasu|panam) thiruppi|रिफ़?ंड|रिफ\u093cंड|(?:पैसे|पैसा) वापस"
                     r"|ரீஃ?பண்ட்|(?:காசு|காசை|பணம்|பணத்தை?|பைசா)(?: \S+)? (?:திருப்பி|திரும்ப)", re.I)
_PRICE = re.compile(r"\b(?:discounts?|cashback|cash back|coupons?|offers?|compensat\w+|free|muft|kam|less|off|reduce|waive\w*)\b|\d ?%|छूट|डिस्काउंट|कैशबैक|ऑफर|मुफ|कम|தள்ளுபடி|சலுகை|இலவச|டிஸ்கவுண்ட்|குறை|கம்மி", re.I)
_KEEP = re.compile(
    r"\b(?:do not|don'?t|dont|not|never)\s+(?:want\s+)?(?:to\s+)?(?:cancel|return|send it back)\w*|\b(?:cancel|return|wapas)\s+(?:mat|nahi|nhi)\b"
    r"|(?:रद्द|कैंसल|कैंसिल|वापस)\s*(?:मत|नहीं|न )|(?:ரத்து|திருப்பி).{0,8}(?:வேண்டாம்|செய்யாதீர்|அனுப்பாதீர்)", re.I)
_RTO_STRONG = rx(
    "cancel\\w*", "return (?:it|this|the (?:order|parcel|package|product|item)|to (?:seller|sender))", "send (?:it|this) back",
    "take (?:it|this) back", "(?:never|did not|didn'?t|didnt|haven'?t|have not|not) order(?:ed)?(?: (?:this|it|anything))?", "(?:never|did not|didn'?t|didnt|haven'?t|have not|not) (?:placed?|made|make|book(?:ed)?) (?:any |an |this |the |such )*orders?", "not my order",
    "no order", "refus\\w+", "reject\\w*", "stop (?:(?:(?:sending|bringing|delivering) (?:me |us )?)?(?:the |this |my |your |that |these )*(?:delivery|orders?|parcels?|packages?|products?|items?)|delivering)(?=(?:\\s+(?:please|pls|plz|now|immediately|permanently|completely|entirely|sir|bhai|yaar|thanks|of (?:this|my|the) (?:order|parcel|item)))*(?:\\W*$|\\s*[,.;!?\\n]\\s*(?!(?:come|bring|deliver|send|just|only|instead|kal|tomorrow|today)\\b)|\\s+(?:and (?:cancel|return|send)|i (?:don'?t|do not|dont|no longer))\\b))", "(?:delivery|order|parcel) rok (?:do|dijiye|dena)(?=\\W*$)", "order (?:hi |to |toh )?(?:nahi|nhi|nahin) (?:ki\\w*|kar\\w*)",
    "(?:nahi|nhi|nahin) (?:mangwaya|mangaya|mangvaya)", "(?:mangwaya|mangaya|mangvaya) (?:hi |bhi |to |toh )?(?:nahi|nhi|nahin)", "order (?:hi |to |toh )?(?:kiya|kia|kara|kari|ki|diya) (?:hi |bhi |to |toh )?(?:nahi|nhi|nahin)", "(?:nahi|nhi|nahin) (?:kiya|kia) (?:hai |tha )?(?:maine |ye |yeh |koi )*order", "order (?:maine|humne|mene|hamne) (?:nahi|nhi|nahin) (?:kiya|kia|diya)", "ऑर्डर (?:मैंने|हमने) नहीं (?:किया|दिया)", "(?:didn'?t|did not|didnt|never) (?:buy|bought|purchased?)", "wapas (?:le|bhej|kar)\\w*", "wapis (?:le|bhej|kar)\\w*", "lauta\\w*", "order (?:pannala|pannalai|pannave ?illa\\w*|podala|seiyala|seyyala)", "return (?:kar|pann)\\w*", "thiruppi (?:anup|edu)\\w*",
    "रद्द", "कैंसल", "कैंसिल", "मेरा (?:ऑर्डर |ऑर्डर ही )?नहीं है", "mera (?:order |order hi )?(?:nahi|nhi|nahin)(?: hai)?", "(?:is not|isn'?t|not) mine", "ऑर्डर (?:ही )?नहीं (?:किया|की|दिया)", "ऑर्डर (?:तो )?(?:किया|की|दिया) (?:ही |भी |तो )?नहीं", "(?:मंगाया|मँगाया|मंगवाया|मँगवाया) (?:ही |भी |तो )?नहीं", "नहीं (?:मंगाया|मँगाया|मंगवाया)", "वापस (?:ले|भेज|कर)\\S*", "लौटा\\S*",
    "ரத்து", "கேன்சல்", "திருப்பி (?:அனுப்|எடு|கொண்டு|கொடுக்க|கொடுத்து|விடு|பண்ண)", "ரிட்டர்ன்", "ஆர்டர் செய்யவில்லை", "ஆர்டர்(?: \\S+)? (?:செய்யல|செய்யவே ?இல்ல|பண்ணல|பண்ணவில்லை|பண்ணவே ?இல்ல|போடல|போடவில்லை|கொடுக்கல|கொடுக்கவில்லை)", "ஆர்டரை? செய்யவில்லை")
# "Do not send my order" and nothing more. With a day, a place or another wish beside it, it is not a cancellation.
_DONT_SEND = re.compile(
    r"^\W*(?:(?:please|pls|plz|kindly|sir|hi|hello|no|ab|bhai|you|so|nahi) *[, ]\s*)*(?:"
    r"(?:do not|don'?t|dont|never) (?:send|bring|deliver|ship)(?: (?:me|us))?(?: (?:the|this|my|your|that|these|it))*(?: (?:orders?|parcels?|packages?|products?|items?|delivery))?(?: to me)?(?: anymore| any more| again| at all)?"
    r"|(?:(?:mera|mere|meri|yeh|ye|yah|yaha|is|isko|ise|wo|woh|koi) )*(?:order|parcel|package|saa?ma+n|delivery)(?: ko)? (?:mat|na|nahi|nhi) (?:bhej\w*|la(?:o|na|iye|na+)|le ?(?:aa)?(?:na|o)|deliver kar\w*|kar(?:o|na|iye))"
    r"|(?:(?:मेरा|मेरे|मेरी|यह|ये|इस|अब|कृपया|प्लीज़|प्लीज) )*(?:ऑर्डर|पार्सल|सामान|डिलीवरी)(?: को)? (?:मत|न|नहीं) (?:भेज\S*|ला\S*|कर\S*|डिलीवर कर\S*)"
    r"|(?:(?:என்|என்னுடைய|இந்த|தயவுசெய்து) )*(?:ஆர்டர|பார்சல)\S* அனுப்பாதீ\S*|(?:en |inda |indha )*(?:order|parcel)(?:a|ai)? anup+a+(?:dh|th)(?:ee|i)nga)"
    r"(?:[ ,]+(?:please|pls|plz|thanks|thank you|sir|bhai|ji|yaar|कृपया|प्लीज))*\W*$", re.I)
_RTO_WEAK = rx(
    "(?:do not|don'?t|dont|no longer|not) (?:want|need|interested)\\w*", "not interested", "no need(?! (?:to|for) (?!deliver|send|bring|it|this|the))", "(?:nahi|nhi|nahin|nai|na) (?:chahiye|chaiye|lena|lunga|lungi)",
    "zaroorat nahi", "rehne do", "रहने दो", "vendam", "vendaam", "venda", "venam", "venaam", "(?:chahiye|chaiye) (?:hi |bhi )?(?:nahi|nhi|nahin)", "(?:चाहिए|चाहिये) (?:ही |भी )?नहीं", "नहीं (?:चाहिए|चाहिये|लेना|लूंगा|लूँगा|लूंगी)", "ज़?रूरत नहीं", "வேண்டாம்", "வேணாம்", "தேவையில்லை", "தேவை இல்லை")
_WANT = rx(
    "want(?: (?:it|this|my|to receive))?", "need it", "deliver(?:y)?", "redeliver", "re-?attempt", "try again", "come again", "send (?:it )?again", "resend",
    "bhej ?(?:do|dena|dijiye|na)", "bhejo", "bhejna", "chahiye", "chaiye", "aa ?jao", "aa ?jana", "le lunga", "le lungi", "vendum", "venum", "anuppunga",
    "चाहिए", "चाहिये", "भेज\\S*", "आ जाइए", "आइए", "आ जाना", "வேண்டும்", "வேணும்", "அனுப்பு\\S*", "வாருங்கள்", "வாங்க", "கொண்டு வா")
_ONLINE = rx(
    "pay\\w* (?:it )?(?:via |by |through |with |using )?(?:online|upi|gpay|card)", "online (?:pay\\w*|kar\\w*|de\\w*)", "(?:pay )?online", "upi", "g ?pay", "google ?pay", "phone ?pe(?! (?:baat|bata|call|contact|aa|nahi))",
    "paytm", "prepaid", "net ?banking", "(?:payment|pay|qr) (?:link|code)", "send (?:me )?(?:the |a )?link", "link (?:bhej|send|do|de)\\w*", "(?:debit|credit) card", "by card", "card se", "pay now",
    "ऑनलाइन", "ऑनलाईन", "यूपीआई", "(?:गूगल|गुगल|जी) ?पे", "फ\u093c?ोन ?पे(?! (?:बात|बता|कॉल|आ|नहीं))", "पेटीएम", "भीम ?(?:ऐप|एप)?", "लिंक", "कार्ड से", "ஆன்லைன\\S*", "யுபிஐ", "லிங்க்", "ஜி ?பே", "கூகுள் ?பே", "(?:ஃபோன்|போன்|ஃபோன்) ?பே(?!ச)", "பேடிஎம்", "கார்டு")
_NO_ONLINE = re.compile(
    r"\b(?:no|not|don'?t|dont|can'?t|cannot|without)\b[\w' ]{0,22}\b(?:online|upi|gpay|link|card|prepaid)\b|\b(?:online|upi|gpay|prepaid)\b[\w ]{0,14}\b(?:nahi|nhi|nahin)\b"
    r"|(?:ऑनलाइन|यूपीआई).{0,14}नहीं|(?:ஆன்லைன|யுபிஐ).{0,18}(?:வேண்டாம்|இல்லை|முடியாது)", re.I)
_CASH = re.compile(r"\b(?:pay|have|keep|arrange\w*|with|by|in)\b[\w ]{0,12}\bcash\b|\bcash\b[\w ]{0,14}\b(?:ready|dunga|dungi|de dunga|hai|ready hai|rakh\w*|se)\b|\bcod\b|(?:नकद|कैश).{0,14}(?:दूंगा|दूँगा|दूंगी|तैयार|है)|(?:பணம்|ரொக்க).{0,14}(?:தயார்|தருகிறேன்|இருக்கிறது)", re.I)
_NO_CASH = re.compile(r"\b(?:no|not|n't|dont|without)\b[\w ]{0,12}\bcash\b|\bcash\b[\w ]{0,10}\b(?:nahi|nhi|nahin|illa)\b|(?:नकद|कैश).{0,8}नहीं|பணம் இல்லை", re.I)
_HUMAN = rx(
    "(?:talk|speak|connect|chat)(?: me)? (?:to|with) (?:a |an |your |the )?(?:human|person|agent|someone|executive|representative|manager|supervisor|support|team|real person|customer care)",
    "human", "real person", "customer (?:care|support|service)", "(?<!don't )(?<!dont )(?<!not )call me(?! (?:before|when|on arrival|once|first))", "give me a call", "manager", "supervisor", "complain\\w*", "consumer court", "legal notice", "police",
    "baat kar(?:ni|na|wao|ao)", "call kar(?:o|ein|iye|na)(?! (?:pehle|aane))", "phone kar(?:o|iye)", "शिकायत", "बात कर(?:नी|ना|वाओ|वाइए|ाओ)\\S*", "कॉल कर\\S*", "फोन कर\\S*",
    "பேச வேண்டும்", "பேசணும்", "கால் பண்ணு\\S*", "அழைக்க\\S*", "புகார்")
# Only a person can answer these.
_DESK = re.compile(
    r"\b(?:delivery (?:boy|guy|man|person|agent)|courier|driver|rider)(?:'?s| ka| ki)? (?:phone |mobile |contact )?(?:number|no|contact)\b(?! (?:nahi|one|two))"
    r"|\bhow many (?:more )?(?:attempts?|tries|chances)\b|\bkitn[ie] (?:baar|attempts?) (?:aur|aaoge|aayenge|try|bach\w*|milega)\b|\bwill (?:it|the \w+|my \w+) (?:be |get )?(?:returned|sent back|cancell?ed|go back)\b|कितनी बार और"
    r"|\b(?:can|could|may) (?:i|we) (?:come (?:and |to )?)?(?:pick|collect) (?:it|this|my \w+|the \w+)(?: up)?\b"
    r"|\bopen (?:it |the \w+ )?(?:and|&|n|to|then) (?:check|see)\b|\b(?:check|see|open|try) (?:it |the \w+ )?before (?:i )?pay\w*|\bopen box\b|\b(?:new|naya|another|alternate|other|dusra|doosra|different) (?:mobile |phone |contact )?(?:number|no)\b|\b(?:mera |my )?(?:number|no) (?:galat|wrong|change|badal)\w*|\bkhol ?(?:ke|kar) (?:dekh|check)\w*"
    r"|\b(?:half|part|partial|aadha|adha) (?:the )?(?:pay\w*|paisa|paise|amount|cash)\b|\b(?:instal?lments?|emi)\b"
    r"|(?:डिलीवरी बॉय|कूरियर).{0,8}नंबर|खोल ?कर (?:देख|चेक)|आधा (?:पैसा|पैसे|भुगतान)|திறந்து பார்|பாதி பணம்", re.I)
# They want to collect it themselves, exchange it, or know what it costs. The TMS has no call for any of these.
_COLLECT = re.compile(
    r"\b(?:collect|pick(?: it| this)? up|pickup|get it|take it)\b[^.,;!?\n]{0,12}\bfrom (?:the |your |ur |a |nearest |nearby )*(?:courier |delhivery |dellivery )?(?:office|hub|branch|warehouse|store|centre|center|godown)\b"
    r"|\b(?:self|hub|branch|office|store) ?-?(?:pick ?up|collect\w*)\b|\b(?:nearest|nearby|your|courier) (?:branch|hub|warehouse|office)\b(?! (?:guy|boy|person|staff|people))"
    r"|\b(?:hub|branch|warehouse|godown|courier office)\b[^.,;!?\n]{0,12}\b(?:se|pe|par|jaa?kar|aakar|kaha+n?|kidhar)\b|\b(?:khud|main) (?:aa|ja)(?:kar|ke) (?:le|utha)\w*"
    r"|\bexchange\b|(?:हब|ब्रांच|गोदाम) (?:से|पर|कहाँ|कहां)|(?:ஹப்|கிளை)\S*", re.I)
_FEE = re.compile(
    r"\b(?:any|is there|are there|will there be|koi|kitn[aei]|kya|how much|what(?:'?s| is| are)?)\b[^.,;!?\n]{0,24}\b(?:extra |additional |delivery |redelivery |re-delivery |shipping )+(?:charges?|fees?|cost)\b(?! (?:me|by))"
    r"|\b(?:extra |delivery |redelivery )(?:charges?|fees?) (?:kitn\w*|lagega|lagenge|hoga|hai kya)\b", re.I)
# The courier asked for an OTP, more money or a cancellation, or behaved badly. This needs a person, never a return offer.
_COURIER = r"(?:courier|delivery (?:boy|guy|man|person|agent|partner|wal[ae])|driver|rider|he|she|they|guy|boy|agent|usne|unhone|wo|woh)"
_EXTRA = r"(?:extra|zyada|jyada|jada|more (?:money|cash|than)|bribe|rishwat|tip|chai pani|commission)"
_ASKED = r"(?:ask\w*|demand\w*|want(?:s|ed)|took|charg\w*|ma+ng\w*|le (?:liya|raha|liye)|liy[ae]|told|said|bola|bol raha|insist\w*)"
_MISCONDUCT = re.compile(
    rf"\b{_ASKED}\b[^.!?\n]{{0,40}}\b(?:{_EXTRA}|otp)\b|\b(?:{_EXTRA}|otp)\b[^.!?\n]{{0,30}}\b{_ASKED}\b"
    r"|\b(?:he|she|they|courier|driver|rider|boy|guy|man) (?:has |had )?(?:asked|told|wanted|forced|made) (?:me|us) (?:to )?(?:pay|give) (?:\w+ ){0,2}(?:more|extra)\b"
    r"|\bask\w* (?:me )?(?:for )?(?:rs\.? ?|₹ ?)?\d+ ?(?:rs|rupees|rupaye|₹)?\b[^.!?\n]{0,20}\b(?:extra|more|separately|to deliver|for delivery)\b"
    r"|\bask\w* (?:me )?(?:for )?money for\b|\bpaise? ma+ng\w*\b[^.!?\n]{0,20}\b(?:lift|petrol|upar|stairs)\b"
    r"|\b\d+ ?(?:rs|rupees|rupaye|rupaiya|rupay) (?:do|de|dena|dedo|lagega|lagenge|mang\w*)\b[^.!?\n]*\b(?:warna|varna|nahi to+h?|otherwise|tab|tabhi)\b"
    r"|\b(?:gave|shared|told him|diya|de diya|bata diya)\b[^.!?\n]{0,12}\botp\b|\botp\b[^.!?\n]{0,14}\b(?:diya|de diya|bata diya|liya|le liya|shared|given|fraud|scam)\b"
    rf"|\b{_COURIER}(?: ne)? (?:\w+ )?(?:told|asked|forced|said|bola|kaha)(?: (?:me|us|mujhe|to|ki|ke|ko|that|please|i|should)){{0,4}} (?:cancel|refuse|reject)\w*"
    r"|\b(?:refus\w*|not|won'?t|nahi) (?:to )?(?:going to )?(?:pay\w*|dunga|dungi)(?: any)? (?:extra|more)\b|\b(?:extra|zyada) (?:paise |paisa |cash |money )?(?:nahi|nhi) (?:dunga|dungi)\b|\b(?:misbehav\w*|was rude|very rude|so rude|badtameez\w*|batt?ameez\w*|threaten\w*|dhamki\w*|gaali (?:di|de)\w*|abused me)\b"
    r"|(?:ज़्यादा|ज्यादा|एक्स्ट्रा|फालतू|ओटीपी).{0,24}(?:मांग|माँग|लिया|लिए|ले )|(?:मांग|माँग).{0,24}(?:ज़्यादा|ज्यादा|एक्स्ट्रा|ओटीपी)|बदतमीज़?ी|धमकी"
    r"|(?:கூடுதல்|அதிக|எக்ஸ்ட்ரா|ஓடிபி|OTP).{0,24}(?:கேட்ட|வாங்கின)|மிரட்ட", re.I)
_OTP = re.compile(r"\botp\b|ओटीपी|ஓடிபி", re.I)
_DOOR_UPI = re.compile(
    rf"\b(?:courier|delivery (?:boy|guy|man|person|agent)|driver|rider|him)\b[^.!?\n]{{0,14}}\b(?:upi|gpay|g pay|phone ?pe|paytm|online|qr)\b"
    r"|\b(?:card|upi|gpay|g pay|phone ?pe|paytm|online|qr)\b[^.!?\n]{0,24}\b(?:to (?:the )?(?:courier|delivery|him|driver|rider)|at (?:the )?(?:door|delivery|doorstep)|on delivery|(?:when|jab) (?:he|you|wo|woh|courier|delivery)\b|delivery (?:ke time|pe|par|boy ko))"
    r"|(?:डिलीवरी बॉय|कूरियर).{0,10}(?:यूपीआई|ऑनलाइन)|डिलीवरी (?:के समय|पर).{0,8}(?:यूपीआई|ऑनलाइन)", re.I)
_LEAVE = re.compile(
    r"\b(?:give|leave|hand|drop|keep|deliver)\b[^.,;!?\n]{0,24}?\b(?P<a>guard|security|watchman|reception|neighbou?rs?|next door)\b(?P<x>[^.;!?\n]{0,24})"
    r"|\b(?P<b>guard|security|watchman|chowkidar|reception|neighbou?rs?|padosi|padosan)(?: \w+){0,2}? (?:ko|ke paas|pe|par)\b[^.,;!?\n]{0,10}\b(?:de|dena|dedo|dedena|rakh\w*|chhod\w*|chod\w*)\b(?P<y>[^.;!?\n]{0,24})"
    r"|(?P<c>गार्ड|चौकीदार|सिक्योरिटी|पड़ोसी|पड़ोसन)[^.,;!?\n।]{0,14}(?:दे|रख|छोड़)\S*|(?P<d>செக்யூரிட்டி|காவலர்|வாட்ச்மேன்|பக்கத்து வீட்ட\S*)[^.,;!?\n]{0,14}(?:கொடு|வை)\S*", re.I)
_MAP = re.compile(r"(?:https?://)?(?:www\.)?(?:maps\.app\.goo\.gl/|goo\.gl/maps/|maps\.google\.[a-z.]{2,6}/|google\.[a-z.]{2,6}/maps|maps\.apple\.com/|maps\.apple/)[^\s<>\"']+", re.I)
_URL = re.compile(r"(?:https?://|www\.)\S+", re.I)
_SEND_MAP = re.compile(
    r"\b(?:location|loc|map|maps|google map|live location)\b(?: \w+)? (?:bheju|bhej|bhejun|bhejta|bhejti|send|share|du|dun|doon)\w*|\b(?:send|share|give)\b(?: \w+){0,3} (?:location|map|maps)\b"
    r"|लोकेशन.{0,6}(?:भेज|दू|दूँ|शेयर)|லொகேஷன்.{0,8}(?:அனுப்ப|ஷேர்)", re.I)
_OTHER_SCRIPT = re.compile(r"[\u0980-\u0AFF\u0B00-\u0B7F\u0C00-\u0D7F\u0600-\u06FF]")
_ORDER_CANCELLED = re.compile(
    r"\b(?:is|was|has|did|got|already|been)\b[\w' ]{0,20}\bcancell?ed\b|\bcancel (?:ho (?:gaya|gya|chuka|gayi)|hua|hui)\b|कैंस(?:ल|िल) हो गय\S*", re.I)

_CALL_FIRST = re.compile(r"\bcall (?:me )?(?:before|when|on arrival|once|first)|\b(?:aane|pahunch\w*) (?:se|ke) pehle (?:call|phone)|(?:call|phone) kar(?:ke|na) (?:aana|pehle)|\b(?:courier|driver|rider|delivery (?:boy|wal[ae]|guy)|us|un)(?: ?ko| ?se)? (?:bolo|bolna|boliye|kaho|kehna|bol do) (?:ki )?(?:mujhe |mujhko |pehle )*(?:call|phone)\b|\b(?:ask|tell) (?:the |your )?(?:courier|driver|rider|him|them|delivery \w+) to (?:call|phone|ring)|(?:कूरियर|ड्राइवर|डिलीवरी \S+) (?:को|से) (?:बोलो|बोलिए|कहो|कहिए|बोल दो) (?:कि )?(?:मुझे |पहले )*(?:कॉल|फोन|फ़ोन)|கூரியரை? (?:கால்|போன்|ஃபோன்) பண்ண|पहले (?:कॉल|फोन|फ़ोन)|வரும் ?முன்", re.I)
_PROBLEM = rx(
    "already (?:received|delivered|got|paid)", "(?:have |i )?received (?:it|the (?:order|parcel))", "got (?:it|the (?:order|parcel)) (?:already|yesterday)", "damaged", "broken", "defective", "torn", "tampered", "(?:was|is) (?:already )?open(?:ed)?", "seal (?:was )?(?:broken|open\\w*|tut\\w*)", "khul[ai] (?:hu[ai]|tha|thi)", "phat[ai]\\w*", "फटा\\S*", "खुला (?:हुआ|था)", "wrong (?:item|product|size|colou?r)", "fake product",
    "paid already", "i have paid", "i paid", "paise kat\\w*", "money (?:deducted|debited)", "mil gaya", "mil chuka", "pay kar diya", "payment ho gaya", "tuta hua", "toota",
    "मिल (?:गया|चुका)", "टूटा", "भुगतान कर दिया", "கிடைத்துவிட்டது", "கிடைத்தது", "கிடைச்சிடுச்சு", "உடைந்த", "பணம் செலுத்திவிட்டேன்")
# A payment that failed, money that left the account, a link that does not open. A person has to look, at any step.
_PAY_PROBLEM = re.compile(
    r"\b(?:pay\w*|transaction|txn|trans[ae]ction|upi|gpay|g pay|phone ?pe|paytm|card)\b[^.!?\n]{0,24}\b(?:fail\w*|declin\w*|stuck|pending|error|problem|issue|unsuccess\w*|not (?:going|work\w*|happening|success\w*|done|accept\w*|go(?:ne)? through|processing|complet\w*)|isn'?t (?:going|working)|nahi (?:ho|hua|ja|chal)\w*|nhi (?:ho|hua|ja|chal)\w*|ho (?:hi )?(?:nahi|nhi|nahin) (?:rah\w*|pa\w*)|dikkat\w*|di?q+at\w*|pareshani|pareshaani|gad ?bad\w*|garbar\w*|trouble|atak\w*|phas\w*|aagala|agala|pogala|poga ?matt\w*)\b"
    r"|\b(?:fail\w*|error|problem|unable|issue|trouble|difficulty)\b[^.!?\n]{0,14}\b(?:pay|paying|payment|transaction|txn|payment link)\b"
    r"|\b(?:money|amount|cash|balance|rs\.? ?\d+|₹ ?\d+|\d+ ?(?:rs|rupees|rupaye)?|pais[ae]|rupaye|panam|kaasu)\b[^.!?\n]{0,24}\b(?:deduct\w*|debit\w*|cut (?:ho|from|aayi\w*|ayi\w*|aagi\w*)\w*|kat|kata|kate|kat ?gay\w*|kat ?ga[ey]|kat chuk\w*|eduth?u\w*|poyiduch\w*|poiduch\w*|gone from)\b|\b(?:deducted|debited)\b|\b(?:money|amount|cash|\d+) (?:has |is |was |have )?(?:went|gone|go|left|taken|lost)\b[^.!?\n]{0,14}\b(?:account|bank|wallet|upi)\b"
    r"|\b(?:paid|payment (?:done|made|completed|success\w*))\b[^.!?\n]{0,24}\b(?:twice|two times|double|2 times|do baar|still (?:shows?|showing|says?|asking)|not (?:updated|showing|reflect\w*))\b|\b(?:charged|debited|paid) (?:twice|double|2 times)\b"
    r"|\b(?:link|qr|qr code|payment page|page|site|website)\b[^.!?\n]{0,24}\b(?:not|isn'?t|doesn'?t|does not|won'?t|can'?t|nahi|nhi|nahin|expired?|broken|invalid|error|dead|blank|fail\w*|aagala|agala|aagalai|varala|velai seiyala|work aagala)\b"
    r"|\b(?:can'?t|cannot|unable to|not able to|could ?n[o']?t)\b[^.!?\n]{0,10}\bopen\b[^.!?\n]{0,12}\b(?:link|page|site)\b"
    r"|(?:पेमेंट|पेमेन्ट|भुगतान|ट्रांजैक्शन|ट्रांज़ैक्शन|यूपीआई)[^.!?\n।]{0,20}(?:फेल|फ़ेल|असफल|दिक्कत|परेशानी|गड़बड़|समस्या|अटक|फंस|फँस|नहीं (?:हो|हुआ|हुई|जा))|(?:पैसे|पैसा|रुपये|रुपए|रकम)[^.!?\n।]{0,16}(?:कट|कटे|काट)|(?:लिंक|क्यूआर)[^.!?\n।]{0,16}(?:नहीं|एक्सपायर|खराब|ख़राब)"
    r"|(?:பேமெண்ட்|பேமென்ட்|பணம் செலுத்த|கட்டணம்|யுபிஐ)\S*[^.!?\n]{0,20}(?:ஃபெயில்|பெயில்|தோல்வி|ஆகல|ஆகவில்லை|போகல|முடியல|நடக்கல)|(?:பணம்|காசு|அமௌண்ட்)[^.!?\n]{0,24}(?:கட் ?ஆ|பிடித்|பிடிச்|எடுத்து|எடுத்தா|போயிடுச்|போயிருச்|டெபிட்|கழிக்க|கழிந்)\S*|(?:லிங்க்|லிங்)\S*[^.!?\n]{0,20}(?:திறக்க|ஓபன் ஆக|வேலை செய்ய|ஆகல|இல்ல|வரல)\S*", re.I)
_WRONG_NUMBER = rx("wrong number", "wrong person", "galat number", "i am not (?!(?:at|in|on|home|available|there|here|free|able|sure|going|getting|interested|happy|ready|well|feeling|a|the|your|receiving|satisfied|ordering|taking|paying|asking|so|very|yet|around|present|reachable|cancell?ing|refusing)\\b)\\w+", "गलत नंबर", "ग़लत नंबर", "தவறான எண்", "ராங் நம்பர்")
_FAMILY = rx("(?:brother|sister|wife|husband|son|daughter|father|mother|mom|dad|friend|roommate|neighbou?r|cousin|uncle|aunty?|kids?|child|someone(?: else)?)(?: (?:has|had|might have|may have|must have))? order(?:ed)?",
             "(?:bhai|behen|biwi|wife|pati|beta|beti|papa|mummy|dost) ne", "(?:भाई|बहन|पत्नी|पति|बेटे|बेटी|पापा|मम्मी) ने", "(?:அண்ணன்|தம்பி|மனைவி|கணவர்|மகன்|மகள்|அப்பா|அம்மா).{0,12}ஆர்டர்")
_INFO = rx(
    "who (?:is this|are you|r u)", "what (?:is this|order|parcel|product|item)", "which (?:order|product|item|parcel|company|brand)", "what(?: is|'s) in (?:the|this|my|it)\\w*", "who sent (?:this|it)", "why am i (?:getting|receiving)", "(?:ye|yeh) kya (?:hai|h)", "kisne bheja", "where is my\\w*(?: \\w+)?", "are you (?:a )?(?:bot|robot|human|real|ai)", "why (?:was|did|is)[\\w ]*",
    "how much", "when (?:will|is)[\\w ]*", "kab (?:tak )?(?:aayega|aaega|milega|aa raha)", "कब (?:आएगा|मिलेगा)", "எப்போது வரும்", "what'?s in", "is (?:this|it) (?:a )?(?:fraud|scam|real|genuine|fake)", "fraud", "scam", "order status", "status", "amount",
    "which one", "(?:2|two|do|both|multiple) (?:orders?|parcels?|packages?)", "(?:mera |my )?number (?:kaha+n?|kidhar) se", "(?:how|where) (?:did|do) you (?:get|have|find) my (?:number|no|contact|details)", "kaun ?sa (?:order|parcel|product)", "kis ?ka (?:order|parcel)", "kya order", "kaun ho", "kaun hai", "(?:aap|tum|ye|yeh) kaun", "kitna (?:paisa|amount|hai)", "kitne (?:ka|paise)", "mera (?:order|parcel) kahan\\w*", "kahan hai", "bot ho", "konsa order",
    "कौन (?:हो|है|हैं|सा)", "कौनसा", "किसका", "कितना", "कितने", "कहाँ है", "कहां है", "क्या ऑर्डर", "யார் நீங்கள்", "நீங்கள் யார்", "என்ன ஆர்டர்", "எந்த ஆர்டர்", "எவ்வளவு", "எங்கே")
# India sees many fake "your parcel is held" messages, so this deserves a proper answer and never counts as a miss.
_TRUST = rx(
    "scam\\w*", "fraud\\w*", "(?:is|are) (?:this|it|you|u)(?: (?:message|msg|number|chat))? (?:a )?(?:real|genuine|legit|fake|official|safe)", "(?:real|genuine|legit) (?:or fake|message|msg|number|company)", "how (?:do|can|will|should) (?:i|we) (?:know|trust|believe|verify)\\w*",
    "phishing", "(?:asli|nakli|farzi) (?:ho|hai|message|msg|number)", "dhoka\\w*", "dhokha\\w*", "thagi", "(?:bharosa|yakeen|vishwas) (?:kaise|kyu|kyun)\\w*", "kaise (?:maan|bharosa|yakeen)\\w*",
    "फ्रॉड\\S*", "स्कैम\\S*", "धोखा\\S*", "(?:असली|नकली|फर्जी|फ़र्ज़ी) (?:है|हो|हैं|मैसेज)", "भरोसा कैसे", "மோசடி", "ஏமாற்று", "உண்மையான(?:தா|வரா)?", "நம்புவது", "ஸ்கேம்", "ஃப்ராடு")
_OFF_TOPIC = rx(
    "cricket", "match", "score", "ipl", "weather", "mausam", "joke", "movie", "film", "song", "gaana", "news", "recommend", "suggest\\w*", "politics", "election",
    "(?:accha|acha|good|best) (?:phone|mobile|laptop)", "write (?:me )?(?:a |an |some )?(?:poem|code|essay|story)", "ignore (?:all |your |previous )+instructions?", "system prompt", "capital of",
    "मैच", "क्रिकेट", "मौसम", "फिल्म", "फ़िल्म", "गाना", "चुटकुला", "மேட்ச்", "கிரிக்கெட்", "வானிலை", "சினிமா", "படம்", "பாட்டு")
_COME = rx("come", "send", "bring", "aana", "aaiye", "aaye", "aayein", "aa", "home", "available", "free", "ghar", "आना", "आएँ", "आओ", "आइये", "घर", "வா\\S*", "வரலாம்", "வர", "வீட்டில்")
# "Will it come today?", "kal kitne baje aayega?": asked about a visit that is booked. A wish for a change is not one.
# "My order has not come": about the parcel, not a report that the courier never came.
_ORDER_NOT_HERE = re.compile(r"^\W*(?:(?:mera|meri|my|abhi|ab|tak|sir|bhai) )*(?:order|parcel|package)(?: \w+){0,3} (?:nahi|nahin|nhi|not|never|n't) (?:\w+ )?(?:aaya|aya|aayi|mila|pahuncha|come|came|arrived|reached)(?: \w+)?\W*$|^\W*(?:(?:मेरा|अभी|तक) )*(?:ऑर्डर|पार्सल)(?: \S+){0,3} नहीं (?:आया|मिला|पहुँचा|पहुंचा)(?: है)?\W*$", re.I)
_ASKS_VISIT = re.compile(
    r"\b(?:will|is|are|does)\b (?:it|he|she|they|you|u|the|my|this|your|someone|anyone|courier|delivery|parcel|order)\b[^.!\n]{0,30}\b(?:come|coming|arriv\w*|deliver(?:ed|y|ing)?|reach\w*|be here|expected|confirmed|booked|scheduled|fixed|on track|still on|out for)\b"
    r"|\b(?:when|what time|which day|which time|what day|by when)\b(?! (?:i|we|suits|works|he|the courier (?:comes|calls))\b)|\b(?:what|any) (?:is |are )?(?:the |my |your )?(?:eta|slot|timing)\b|\b(?:kitne baje|kitna baje|kis (?:time|din|samay|waqt)|kab(?: tak)?)\b(?! bhi)"
    r"|\bkya\b[^.!?\n]{0,30}\b(?:aayega|aaega|ayega|aayegi|aayenge|aaoge|milega|pahunchega|pahuchega|aa raha|aa rahe|deliver hoga|delivery hogi)\b|\b(?:aayega|aaega|ayega|aayegi|aayenge|aaoge|milega|milegi|pahunchega|pahuchega|aa raha hai|aa rahe ho|deliver hoga|delivery hogi|confirm hai)(?: na| kya| naa)?\s*(?:\?|$)"
    r"|(?:कब|कितने बजे|किस दिन|किस समय)(?! भी)|क्या[^.!?\n।]{0,30}(?:आएगा|आयेगा|आएगी|आएंगे|मिलेगा|आ रहा)|(?:आएगा|आयेगा|आएगी|आएंगे|मिलेगा|आ रहा है)(?: ना| क्या)?\s*(?:\?|$)"
    r"|(?:எப்போ(?!து வேண்டு)\S*|எப்ப(?! வேணும்)|எத்தனை மணி\S*|எந்த நாள்|என்ன (?:நேரம்|டைம்)|வருமா|வருவீங்களா|வருவாங்களா|வருவாரா|வருதா|கிடைக்குமா)|\b(?:eppo(?! venum)|eppa(?! venum)|ethana mani\w*|etha?nai mani\w*|enna (?:neram|time)|varuma+|varuvangala|varuveengala|varuvaangala|varudha)\b", re.I)
_ASKS_CHANGE = re.compile(r"\b(?:instead|change\w*|resched\w*|postpone\w*|prepone\w*|possible|can|could|badal\w*|shift|aana|aao|aaiye|bhej\w*|vaanga|maathu\w*|maatha\w*)\b|बदल|के बजाय|आना|आइए|भेज|மாற்ற|மாத்த|வாங்க", re.I)
# Someone else is at home, so a day the customer is out still works.
_WHO_ELSE = (r"(?:mother|mom|mum|mummy|mumma|mama|father|dad|daddy|papa|parents|wife|husband|brother|sister|bro|sis|son|daughter|uncle|aunty?|cousin|grand\w+|in-?laws?|family|roommates?|flat ?mates?|friend|maid|cook|servant|helper|colleague|neighbou?rs?|guard|watchman|security|someone(?: else)?|somebody(?: else)?|others?)")
_SOMEONE_HOME = re.compile(
    rf"\b{_WHO_ELSE}(?: \w+)?? (?:(?:will|shall|would|'ll)(?=\W*(?:$|[,.;!?\n]|(?:and|so|then)\b))|(?:will |shall |'ll |is |are |would )+(?:be |also |still )*(?:home|at home|in the house|there|here|available|around|present|in)(?! (?:hospital|the hospital|pune|delhi|mumbai))\b|(?:will|can|shall|'ll|could|would|is going to)(?: also| surely)? (?:take|receive|collect|accept|get|pick|handle|sign|pay|open))\b"
    rf"|\b{_WHO_ELSE}'ll (?:be (?:home|there|here|at home)|take|receive|collect)\b"
    r"|\b(?:mummy|mumm?a|maa|mom|papa|pitaji|mata ?ji|bhai|bhaiya|behen|didi|biwi|wife|pati|husband|beta|beti|dost|chacha|chachi|dadi|dada|nani|nana|ghar ?wale|gharwale|family|koi|guard|padosi|maid)\b[^,.;!?\n]{0,16}\b(?:ghar (?:pe|par|pr) (?:hai|hain|ho\w*|rah\w*)|rah(?:ega|egi|enge|engi)|ho(?:ga|gi|nge|ngi)|le (?:lega|legi|lenge|leg[aie]))\b"
    r"|(?:मम्मी|माँ|मां|माताजी|पापा|पिताजी|भाई|बहन|पत्नी|पति|बेटा|बेटी|दादी|दादा|घर ?वाले|कोई|गार्ड|पड़ोसी)[^,.;!?\n।]{0,16}(?:रहेगा|रहेगी|रहेंगे|रहेंगी|होगा|होगी|होंगे|होंगी|ले लेगा|ले लेगी|ले लेंगे|ले लेंगी)"
    r"|(?:அம்மா|அப்பா|மனைவி|கணவர்|அண்ணன்|தம்பி|அக்கா|தங்கை|பாட்டி|தாத்தா|வீட்டுக்காரர்|யாராவது|செக்யூரிட்டி)[^,.;!?\n]{0,24}(?:இருப்பா\S*|வாங்கிப்பா\S*|வாங்கிக்\S*|வாங்குவா\S*)|\b(?:amma|appa|wife|husband|anna|thambi|akka|thangachi|paati|thatha)\b[^,.;!?\n]{0,20}\b(?:iruppa\w*|vaangi\w*|vangi\w*)\b", re.I)


def _someone_home(text):
    m = _SOMEONE_HOME.search(text)  # "koi nahi hoga" is the opposite
    return bool(m and not _NO.search(m[0]) and not re.match(r"\s*(?:not|nahi|nahin|nhi|नहीं|மாட்ட)", text[m.end():], re.I))


_THANKS = rx("thanks?", "thank you", "thanku", "thx", "ty", "dhanyavaad", "dhanyawad", "shukriya", "nandri", "great", "cool", "धन्यवाद", "शुक्रिया", "நன்றி", "🙏", "👍")
_ADDR_CHANGE = re.compile(
    r"\b(?:change|update|correct|wrong|incorrect|new|different|another|galat|badal\w*|naya|incomplete|missing|shift\w*|moved)\b[\w' ]{0,24}\baddress\b"
    r"|\baddress\b[\w' ]{0,20}\b(?:change\w*|wrong|incorrect|galat|badal\w*|incomplete|update\w*|correct kar\w*|not correct|not right|sahi nahi|is different)\b|\b(?:i have |i've )?(?:shifted|moved) (?:to|house|home)\b"
    r"|\b(?:deliver|drop|send|bring|bhej\w*)\b[\w ]{0,14}\b(?:to|at) (?:my |the )?(?:shop|office|work ?place)\b|\b(?:shop|dukaan|office) (?:pe|par|me|mein) (?:bhej|de|bhijwa)\w*"
    r"|पता.{0,14}(?:गलत|ग़लत|बदल|अधूरा)|(?:गलत|नया) पता|முகவரி.{0,14}(?:தவறு|மாற்ற|மாறி)|(?:புதிய|வேறு) முகவரி", re.I)
_ADDR_OK = re.compile(
    r"\baddress\b[\w' ]{0,12}\b(?:is |was )?(?:correct|right|fine|ok|okay|same|sahi|theek|thik)\b(?! (?:nahi|nhi|kar))|\b(?:same|correct|right|sahi) address\b|\baddress (?:to )?(?:wahi|vahi|same|sahi)\b(?! (?:nahi|nhi))|\bpata (?:sahi|theek|wahi)\b(?! nahi)"
    r"|(?:पता|एड्रेस) (?:सही|ठीक|वही)|முகவரி சரி", re.I)

# "Nobody came" disputes the courier's report. It holds a "nahi", but it is not a refusal.
_WHO = r"(?:courier|delivery (?:boy|guy|man|person|agent|partner|wal[ae])|driver|rider|he|she|they|you|guy|agent|anyone|anybody)"
_WHEN = r"(?:\s*(?:today|yesterday|till now|so far|aaj|kal|abhi tak|ab tak|tha|आज|कल|अभी तक|अब तक|था|இன்று|நேற்று|இதுவரை))?"
_NO_VISIT = re.compile(
    r"(?:\b(?:today|yesterday|aaj|kal)\s+)?(?:"
    r"\b(?:nobody|no[ -]?one)(?: \w+){0,2} (?:came|come|coming|visited|called|showed|reached|arrived|contacted|rang|knocked)\b(?: (?:up|me|to (?:me|my \w+)|here))?"
    rf"|\b{_WHO}(?: \w+)?? (?:never|did ?n[o']?t|did not|has ?n[o']?t|has not|have not|haven'?t)(?: even| actually| ever)? (?:came|come|visit\w*|call(?:ed)?|ring|rang|show\w*|turn\w*|arriv\w*|attempt\w*|reach\w*|knock\w*)\b(?: (?:up|me|here))?"
    r"|\b(?:did ?n[o']?t|did not|never) (?:get|got|receive\w*) (?:any |a |even |one |single )*(?:phone )?calls?\b|\b(?:fake|false) (?:delivery )?attempt\w*"
    r"|\bkoi (?:bhi |courier |delivery boy |call |phone )?(?:nahi|nahin|nhi|nai) (?:aaya|aya|aaye|aye|pahuncha)\b|\bkoi (?:aaya|aya) (?:hi |bhi )?(?:nahi|nahin|nhi)\b"
    r"|\b(?:courier|delivery)(?: (?:wala|waala|wale|boy|guy))?(?: (?:kabhi|to|toh|yahan|ghar|bhi)){0,2} (?:nahi|nahin|nhi) (?:aaya|aya|aaye)\b|\b(?:call|phone)(?: (?:bhi|tak|hi))? (?:nahi|nahin|nhi) (?:aaya|aya|kiya|ki)\b"
    r"|कोई (?:भी |कूरियर |कॉल |फ़?ोन )?नहीं (?:आया|आए|आये|पहुँचा|पहुंचा)|कोई आया (?:ही |भी )?नहीं|(?:कूरियर|डिलीवरी)(?: (?:वाला|वाले|बॉय))?(?: (?:कभी|तो|यहाँ|घर)){0,2} नहीं (?:आया|आए|आये)|(?:कॉल|फोन|फ़ोन)(?: (?:भी|तक|ही))? नहीं (?:आया|आई|किया)"
    r"|யாரும் (?:\S+ ){0,2}?(?:வரவில்லை|வரவே இல்லை|வரல\S*|அழைக்கவில்லை)|(?:கூரியர்|டெலிவரி)\S*(?: \S+)? (?:வரவில்லை|வரவே இல்லை|வரல\S*)|(?:கால்|போன்|அழைப்பு)(?: \S+)? வர(?:வில்லை|ல\S*)|\b(?:yaarum|yarum) (?:varala|varla|varalai|varavillai)\b"
    r"|\b(?:aaj|kal|abhi tak|ab tak)(?: bhi| to| toh)? (?:nahi|nahin|nhi) (?:aaya|aya|aaye)\b"
    r"|\b(?:aaya|aya|aaye) (?:hi|bhi|tak) (?:nahi|nahin|nhi)\b|(?:कूरियर|डिलीवरी)?(?: वाला| बॉय)? ?(?:आया|आए) (?:ही|भी|तक) नहीं"
    # "I was home all day" against "nobody answered the door".
    r"|\b(?:i|we) (?:was|were) (?:at |in )?(?:my )?(?:home|house)\b(?: only)?(?: (?:all|the whole|whole|entire|the entire) (?:day|time))?|\bghar (?:pe|par|pr|me|mein) (?:hi )?(?:tha|thi|the)\b(?: (?:pura|poora|sara|saara) din)?"
    r"|\b(?:no|never heard (?:the|any)) (?:door ?)?bell\b|\bbell(?: bhi| to| hi)? (?:nahi|nhi|nahin) (?:baji|bajai|bajaya)\b|घर (?:पर|में) (?:ही )?(?:था|थी|थे)|வீட்டில்தான் இருந்தே\S*"
    r"|\b(?:marked|wrote|written|updated)(?: it| this)?(?: as| that)? (?:refus\w*|cancel\w*|reject\w*|return\w*|delivered)\b|\b(?:cancel|refused?|reject|return|mana) (?:likh|mark|daal|dal|bol)\w*(?: (?:diya|di|raha|rahe))?\b"
    # The report itself is wrong: "I didn't refuse", "he is lying", "he cancelled it himself".
    r"|\b(?:i|we|maine|humne|me|main)\b(?: \w+)?? (?:did ?n[o']?t|did not|never|have ?n[o']?t|have not)(?: even| ever)? (?:refus\w*|reject\w*|den(?:y|ied)|cancell?ed|cancel|return(?:ed)?|sa(?:y|id) no)\b(?: (?:it|anything|the \w+|my \w+|this))?"
    r"|\b(?:mana|cancel|refuse|reject|return|wapas)(?: \w+)? (?:nahi|nahin|nhi) (?:kiya|ki|kara|kari|bola|kaha)\b(?: (?:tha|thi|hai))?"
    r"|\b(?:jhoo?th|jhut|galat(?= bol))(?:a|i|e)? ?(?:bol\w*|hai|report)?(?: (?:raha|rahe|rahi|hai|hain|diya)){0,2}\b|\b(?:is |are |was )?(?:lying|liar)\b|\b(?:wrong|false|fake) (?:remark|report|reason|status|update)\b"
    rf"|\b(?:{_WHO}|you (?:people|guys|all)|(?:aap|tum) ?log(?:o|on)?|courier wal[ae]|usne|unhone|who|kisne)(?: ne| has| have| had| guy| simply| just| himself| khud| wal[ae] ne){{0,2}} (?:cancell?ed|refused|rejected|returned|denied|(?:cancel|reject|return|mana) kar? ?(?:diya|di|diye|dia)|(?:cancel|mana) kiya)\b(?: to (?:come|climb|deliver|enter|wait|bring|call)[^,.;!?\n]*| (?:it|my \w+|the \w+|himself|khud))?"
    r"|\b(?:har baar|hamesha|always|every time|baar baar)\b[^.!?\n]{0,24}\b(?:cancel|return|wapas)\w*(?: kar)?(?: (?:dete|deta|karte|karta))?(?: (?:ho|hai|hain))?|\b(?:cancel|return) kar (?:dete|deta) (?:ho|hai|hain)\b"
    r"|\bwhy (?:did|was|has|have|is)\b[\w' ]{0,24}\b(?:cancell?ed|cancel)\b(?: (?:it|my \w+|this))?"
    rf"|\b{_WHO}(?: \w+)?? (?:is|was|are|were) (?:not|never) (?:coming|entering|willing|ready|picking|calling|answering)\b[^,.;!?\n]*|\b{_WHO}(?: \w+)?? (?:does ?n'?t|do ?n'?t|won'?t) (?:come|enter|climb|pick|answer)\b[^,.;!?\n]*"
    r"|(?:मना|कैंसल|कैंसिल|रद्द) (?:ही )?नहीं (?:किया|की)(?: था| है)?|झूठ\S*(?: बोल\S*)?(?: (?:रहा|रहे|है|हैं))*|(?:मறுக்கவில்லை|மறுக்கவில்லை|மறுக்கல|பொய்\S*(?: சொல்\S*)?)"
    r")" + _WHEN, re.I)

_NOT_NO = re.compile(
    r"\b(?:do not|don'?t|dont|did ?n'?t|never|not) (?:have |having |had |face |facing |see )(?:an?y? |the |much )*(?:problems?|issues?|trouble|difficulty)(?: at all)?(?: (?:with|in|about|making|for|on|regarding) (?:the |my |online |upi )*(?:pay\w*|upi|gpay|card|money|cash|transaction|online)(?: payments?)?)?(?! (?:until|before|earlier))\b"
    r"|(?:पेमेंट|भुगतान|यूपीआई)(?: (?:की|का|में|से))?(?: कोई)? (?:दिक्कत|परेशानी|समस्या|गड़बड़) नहीं"
    r"|\bno (?:problems?|issues?|trouble|difficulty) (?:with|in|about|making|for) (?:the |my |online |upi )*(?:pay\w*|upi|gpay|card|cash|transaction)\b(?! (?:until|before|earlier))|\bis it (?:a |any )?(?:problem|issue) if\b|\bno (?:problem|issues?|changes?|worries|need to change)\b|\bno (?:payment|pay|money|cash|upi|online|transaction)(?: related)? (?:problems?|issues?|errors?|trouble)\b"
    r"|\b(?:pay\w*|money|cash|upi|gpay|card)(?: (?:is|was|will be))? (?:(?:not|never)(?: be)?|isn'?t|won'?t be|wont be|will not be|no)(?: an?| any| the| really)* (?:problem|issue)s?\b"
    r"|\b(?:pay\w*|upi|gpay|card)(?: ka| ki| ke| mein| me| se)?(?: koi| kuch)? (?:issue|problem|dikkat|error|pareshani|pareshaani|gad ?bad\w*|trouble) (?:nahi|nahin|nhi|illa\w*)\b(?! (?:solve|resolve|theek|thik|sahi|fix|ho |gaya|gayi|suljh))"
    r"|\bkoi (?:dikkat|problem|issue|baat|change) (?:nahi|nhi|nahin)\b|\bwhy not\b|कोई (?:दिक्कत|बात|बदलाव) नहीं|பிரச்சனை இல்லை"
    r"|\b(?:house|flat|plot|door|h|phone|mobile|order)\.? no\b", re.I)
_YES = rx(
    "yes+", "yeah", "yea", "yep", "yup", "ya+h?", "y", "ok+", "okay", "okey", "oki", "k", "correct", "right", "confirm(?:ed)?", "sure", "fine", "perfect", "absolutely", "done", "go ahead", "sounds good", "agreed",
    "ha+n?", "haa+n?", "haan?ji", "han ?ji", "ji", "theek", "thik", "thk", "sahi", "bilkul", "pakka", "kar ?do", "aama+", "amaam", "aam", "sari", "seri",
    "हाँ", "हां", "हा", "जी", "ठीक", "सही", "बिल्कुल", "बिलकुल", "पक्का", "कर दो", "कर दीजिए", "ओके", "ஆம்", "ஆமா\\S*", "சரி", "ஓகே", "ஓகே")
_EMOJI_YES = re.compile("[👍✅👌]")
_NO = rx(
    "no+", "nope", "nah", "not", "never", "wrong", "incorrect", "isn'?t", "don'?t", "nahi+", "nahin", "nhi", "nai", "na", "mat", "galat", "illa", "illai", "venam", "thappu",
    "नहीं", "नही", "ना", "मत", "गलत", "ग़लत", "இல்லை", "இல்ல", "தவறு", "தப்பு", "வேண்டாம்", "வேணாம்")
_POLITE = rx("sir", "madam", "mam", "ma'?am", "ji", "bhai", "bhaiya", "please", "pls", "thanks?", "thank you", "sorry", "yaar", "sirji", "hi", "hello", "जी", "भाई", "धन्यवाद", "நன்றி", "சார்")
_HEDGE = rx(
    "but", "lekin", "magar", "wait", "hold on", "maybe", "may be", "might", "not sure", "let me (?:check|see|think|confirm|ask)", "if", "agar", "ruko", "rukiye", "ruk", "shayad", "sochta", "dekhta", "pata nahi", "later", "change",
    "लेकिन", "मगर", "रुको", "रुकिए", "शायद", "अगर", "பொறு\\S*", "ஆனால்", "ஒருவேளை", "பார்த்து")


# ---------------------------------------------------------------- addresses

_HOUSE = (r"(?:flat|house|plot|door|room|shop|villa|bungalow|quarters?|qtr|makan|makaan|ghar number|unit|apt|h\.? ?no|hno|d\.? ?no|मकान|फ्लैट|फ़्लैट|प्लॉट|घर नंबर"
          r"|வீட்டு|வீடு|கதவு|ப்ளாட்|பிளாட்|எண்)")
_ADDR_WORD = re.compile(
    rf"(?<![a-z]){_HOUSE}(?![a-z])|(?<!\d)\d{{1,3}}(?:st|nd|rd|th)? (?:main|cross|stage|phase|block)(?![a-z])|(?<![a-z])(?:street|st|road|rd|nagar|colony|apartments?|sector|lane|gali|galli|cross|main road|floor|block|society|soc|residency|enclave|vihar|phase|extension|extn|layout|tower|building|bldg|"
    r"marg|chowk|mohalla|ward|puram|pally|theru|salai|park|garden|heights|complex|area|village|bagh|ganj|pura)(?![a-z])"
    r"|गली|नगर|रोड|सड़क|कॉलोनी|सेक्टर|अपार्टमेंट|मोहल्ला|मंज़?िल|ब्लॉक|टावर|தெரு|நகர்|சாலை|காலனி|அபார்ட்மெண்ட்|குடியிருப்பு|மாடி|பிளாக்", re.I)
_PIN_WORD = r"(?:pin ?code|pin|zip ?code|zip|postal code|पिन ?कोड|पिन|பின் ?கோடு|பின்|அஞ்சல் குறியீடு)"
_PIN6 = re.compile(r"(?<!\d)([1-9]\d{2})[ -]?(\d{3})(?!\d)")
_PIN_BAD = re.compile(rf"{_PIN_WORD}\W{{0,4}}(?:is|hai|no|number|है)?\W{{0,3}}(\d[\d ]*\d|\d)|(?<!\d)(\d{{5}}|\d{{7,8}})(?!\d)", re.I)
_STOP_AT = rf"(?=\s*(?:[,;\n।]|\.(?:\s|$)|{_PIN_WORD}|(?<!\d)\d{{5,}}|(?<![a-z])(?:and |so |please |pls )*(?:come|deliver|bring|send|aana|aa ?jana|aa ?jao|bhej\w*|vaanga)(?![a-z])|(?<![a-z])(?:tomorrow|today|kal|parso|naalai\w*) (?:morning|afternoon|evening|subah|dopahar|shaam|sham|ko|kaalai|maalai)(?![a-z])|$))"
_LM_PRE = re.compile(rf"(?<![a-z])(land ?mark|near(?: ?by| to)?|opposite(?: to)?|opp\.?|behind|beside|next to|close to|in front of|adjacent to|लैंडमार्क|லேண்ட்மார்க்|அடையாளம்)(?![a-z])\s*(?:is|hai|:|-|–|=|है)?\s*([^,;\n।]+?){_STOP_AT}", re.I)
_LM_POST = re.compile(
    r"([^,;\n।.]+?)\s+(?:(?:ke|k|kay) (paas|pass|pas|nazdeek|samne|saamne|peeche|piche|bagal(?: mein)?)(?![a-z])|के (पास|नज़?दीक|सामने|पीछे|बगल(?: में)?)|(அருகில்|அருகே|பக்கத்தில்|எதிரில்|எதிரே|பின்னால்|பின்புறம்))", re.I)
_OPP = re.compile(r"opp|samne|saamne|सामने|எதிர|front", re.I)
_BEHIND = re.compile(r"behind|peeche|piche|पीछे|பின்", re.I)
_NO_LM = re.compile(r"\bno (?:specific |particular )?(?:nearby )?landmark|landmark (?:nahi|nhi|none|na)|(?:koi )?landmark nahi|(?:लैंडमार्क) नहीं|(?:லேண்ட்மார்க்|அடையாளம்) இல்லை|don'?t have (?:a |any )?landmark", re.I)
_LEAD = re.compile(
    r"^\W*(?:(?:the|my|our|mera|meri|please|pls|sorry|hi|hello|so|and|also|yes|no|ok|haan|nahi|मेरा|हाँ|नहीं|என்|எனது|ஆம்)\W+)*"
    r"(?:(?:the |my )?(?:full|correct|new|sahi|naya|actual|right|complete|updated|delivery|poora|pura|सही|नया|पूरा|சரியான|புதிய|முழு)?\s*(?:address|addr|location|पता|एड्रेस|முகவரி)\s*(?:is wrong|galat hai|गलत है|தவறு)?\s*(?:is|hai|yeh hai|ye hai|to|:|-|है|यह है)?"
    r"|it is|it's|its|i live (?:at|in)|i stay (?:at|in)|i am (?:at|in)|deliver (?:it )?(?:to|at)|send (?:it )?to|change (?:it )?to|update (?:it )?to|shifted to|moved to)?\W*(?:it is|it's)?\W*", re.I)
_COMPLAINT = re.compile(
    r"address|addr|house (?:no|number)|ghar ka number|number missing|missing|galat|wrong|incomplete|पता|गलत|अधूरा|नंबर|முகவரி|தவறு|courier|delivery boy|sorry|maaf|shifted|moved|माफ़|மன்னிக்க", re.I)
_TAIL = re.compile(r"\s*(?:\b(?:hai|he|please|pls|plz|only|and|par|pe|bhej ?do|deliver karo|aa jao)\b|है|पर|தான்)\W*$", re.I)
CITY_BY_PIN = {"110": "Delhi", "400": "Mumbai", "411": "Pune", "226": "Lucknow", "500": "Hyderabad", "560": "Bengaluru",
               "600": "Chennai", "641": "Coimbatore", "800": "Patna", "302": "Jaipur", "700": "Kolkata", "380": "Ahmedabad",
               "122": "Gurugram", "440": "Nagpur", "395": "Surat", "452": "Indore", "462": "Bhopal", "682": "Kochi", "625": "Madurai"}
_CITY = re.compile(r"^(?:new )?(?:delhi|mumbai|bombay|pune|lucknow|hyderabad|bengaluru|bangalore|chennai|madras|coimbatore|patna|jaipur|kolkata|calcutta|ahmedabad|gurgaon|gurugram|nagpur|surat|indore|bhopal|kochi|madurai|india|"
                   r"दिल्ली|मुंबई|पुणे|लखनऊ|हैदराबाद|बेंगलुरु|चेन्नई|पटना|जयपुर|சென்னை|கோயம்புத்தூர்|கோவை|மும்பை|பெங்களூரு)$", re.I)


# A landmark has to be a kind of place. "Why do you keep asking" is not one.
_PLACE = re.compile(
    r"(?<![a-z])(?:temple|mandir|kovil|koil|masjid|mosque|church|dargah|gurdwara|gurudwara|ashram|math|school|college|university|institute|academy|hospital|clinic|nursing|medicals?|pharmacy|chemist|bank|atm|post ?office|police|thana|court"
    r"|shop|store|stores|mart|market|bazaa?r|mandi|mall|plaza|supermarket|kirana|dairy|bakery|sweets?|hotel|lodge|restaurant|dhaba|cafe|canteen|bar|tea ?(?:stall|shop)|petrol|pump|bunk|cng|bus|stand|stop|depot|station|metro|railway|airport|crossing|signal|circle|chowk|chauraha|naka|junction|square|flyover|bridge|pul|underpass|toll|gate|darwaza"
    r"|park|ground|maidan|stadium|playground|garden|lake|talab|river|nala|canal|well|tank|tanki|tower|statue|murti|tree|ped|peepal|hostel|pg|gym|theatre|theater|cinema|talkies|multiplex|hall|bhavan|bhawan|library|museum|factory|mill|godown|warehouse|office|showroom|garage|service cent(?:er|re)|parlou?r|salon|saloon|laundry|studio|cent(?:er|re)|club|anganwadi|panchayat|society|apartments?|building|residency|villa|heights|complex|arcade|enclave|towers?|kalyana mandapam|mandapam|ration"
    r"|sbi|hdfc|icici|axis|pnb|canara|kotak|dmart|d-mart|reliance|big ?bazaar|apollo|kfc|mcdonald'?s?|domino'?s|starbucks|vishal|bata|croma|spencers?|more)(?![a-z])"
    r"|मंदिर|मस्जिद|चर्च|गुरुद्वारा|दरगाह|स्कूल|विद्यालय|कॉलेज|अस्पताल|हॉस्पिटल|क्लिनिक|मेडिकल|बैंक|एटीएम|डाकघर|थाना|दुकान|स्टोर|मार्केट|बाज़?ार|मॉल|होटल|ढाबा|पेट्रोल|पंप|बस|स्टैंड|स्टॉप|स्टेशन|मेट्रो|चौक|चौराहा|सर्कल|पुल|फाटक|गेट|पार्क|मैदान|तालाब|नाला|टंकी|कुआँ|पेड़|सिनेमा|हॉल|भवन|कार्यालय|टावर"
    r"|கோவில்|கோயில்|மசூதி|சர்ச்|தேவாலய|பள்ளி|ஸ்கூல்|கல்லூரி|காலேஜ்|மருத்துவமனை|ஆஸ்பத்திரி|ஹாஸ்பிடல்|மெடிக்கல்|வங்கி|பேங்க்|ஏடிஎம்|தபால்|காவல்|கடை|ஸ்டோர்|மார்க்கெட்|சந்தை|மால்|ஹோட்டல்|பெட்ரோல்|பஸ்|பேருந்து|நிலையம்|ஸ்டேஷன்|மெட்ரோ|சிக்னல்|பாலம்|பூங்கா|பார்க்|மைதானம்|குளம்|ஏரி|டேங்க்|மரம்|தியேட்டர்|மண்டபம்|நூலகம்|அலுவலகம்|ஆபீஸ்|கேட்|டவர்", re.I)
_GRIPE = re.compile(
    r"(?<![a-z])(?:why|what|whatever|how many|you|ur|asking|asked|ask|told|tell|already|don'?t know|dont know|not know|no idea|idk|not sure|again and again|same (?:thing|question)|enough|irritat\w*|annoy\w*|frustrat\w*|find it yourself|figure it out|check (?:your|the|in)|kyu|kyun|kyon|baar baar|bar bar|kitni ba+r|bata ?(?:ya|di|diya|chuka|chuki|dunga|raha)|bataya\w*|bola|bol diya|pooch\w*|puch\w*|pata nahi|nahi pata|pta nhi|nhi pta|malu?m nahi|maloom nahi|yen|yethuku|ethuku|sonnen|sollit?ten|theriya\w*|theriya+dh?u|kekk?\w*|ketk?\w*)(?![a-z])"
    r"|क्यों|क्यूं|क्यूँ|बार[- ]बार|कितनी बार|बताया|बता (?:दिया|चुका|चुकी)|बोला|पूछ|पता नहीं|नहीं पता|मालूम नहीं|नहीं मालूम|ஏன்|எதுக்கு|எத்தனை (?:தடவை|முறை)|திரும்ப திரும்ப|சொன்னேன்|சொல்லிட்டேன்|கேட்கிற|கேக்குற|கேக்கிற|கேட்டுக்|தெரியாது|தெரியல|தெரியவில்லை", re.I)


def has_address(text, awaiting=()):
    """Could this message carry address text? If so it must not go to the LLM."""
    text = _URL.sub(" ", _MAP.sub(" ", normalise(text)))
    if re.search(r"\botp\b", text, re.I) and not awaiting:
        return False
    if _PIN6.search(text) or re.search(rf"{_PIN_WORD}\W{{0,6}}\d", text, re.I):
        return True
    if _ADDR_WORD.search(text) and (re.search(r"\d", text) or awaiting):
        return True
    if awaiting and _NO_LM.search(text):
        return True
    return bool(awaiting) and bool(_LM_PRE.search(text) or _LM_POST.search(text) or re.search(r"\d", text)
                                   or not _has_other_intent(text))


def may_hold_address(text):
    """Stricter than has_address: anything that even resembles an address. Used to gate the LLM."""
    text = normalise(text)
    return bool(_URL.search(text) or _MAP.search(text) or _LEAVE.search(text)) or has_address(text) or any(p.search(text) for p in (_ADDR_WORD, _LM_PRE, _LM_POST, _PIN_BAD))


def _has_other_intent(text):
    p = Parsed()
    _intents(text, p)
    return bool(p.intents or p.yes or p.no or p.hedge or find_slot(text) or find_dates(text, date.today()) or _FAR.search(text))


def _clean(s):
    return _TAIL.sub("", s.strip(" ,.;:-–\n")).strip(" ,.;:-–\n")


def parse_address(text, awaiting=()):
    """Return any of line1, landmark, pincode, bad_pincode, city. `awaiting` lists fields we asked for."""
    # "ghar ke samne hanuman mandir hai" names the landmark after the relation.
    text = re.sub(r"\b(?:mere |hamare |humare )?(?:ghar|makan|building|house) ke (samne|saamne|paas|pass|peeche|bagal mein) ([^,.;\n]+?)(?: hai)?(?=[,.;\n]|$)", r"\2 ke \1", text, flags=re.I)
    out, rest = {}, re.sub(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{9}(?!\d)", " ", text)

    pins = [m for m in _PIN6.finditer(rest)
            if not re.search(r"(?:not|instead of|nahi|नहीं)\s*$", rest[:m.start()], re.I)
            and not re.match(r"\s*(?:nahi|galat|is wrong|wrong|नहीं|गलत|தவறு|இல்லை)", rest[m.end():], re.I)]
    if pins:
        out["pincode"] = pins[-1][1] + pins[-1][2]
    else:
        bad = None
        for bad in _PIN_BAD.finditer(_PIN6.sub(" ", rest)):
            pass
        if bad:
            out["bad_pincode"] = re.sub(r"\s", "", bad[1] or bad[2])
        elif awaiting and set(awaiting) == {"pincode"} and re.search(r"\d", rest):
            out["bad_pincode"] = "".join(re.findall(r"\d", rest))[:8]

    if _NO_LM.search(rest):
        out["landmark"] = ""
        rest = _NO_LM.sub(" ", rest)
    m = _LM_PRE.search(rest)
    if m:
        name, relation = _clean(m[2]), m[1]
        post = _LM_POST.match(name + " ")
        name = _clean(post[1]) if post else re.sub(r"^(?:near|is|the)\s+", "", name, flags=re.I)
    else:
        m = _LM_POST.search(rest)
        name, relation = (_clean(m[1]), m[0]) if m else ("", "")
        name = re.sub(r"^\s*(?:ghar|address|पता|घर)\s+", "", name, flags=re.I)
        # "H.no 45 gali no 3 shiv mandir ke pass": what stands before the last number is the address.
        numbered = re.match(r"(.*\d\w*)\s+(\D{3,})$", name)
        if numbered and _ADDR_WORD.search(rest[:m.start(1)] + numbered[1]):
            name = numbered[2].strip()
            rest = f"{rest[:m.start(1)]}{numbered[1]} , {rest[m.end():]}"
            m = re.match("", rest)  # already cut out
    if name and not find_slot(name) and not (_GRIPE.search(name) and not _PLACE.search(name)) and not re.match(r"^(?:mere|humare|mera|मेरे|हमारे|here|by|you|me)$", name, re.I):
        prefix = "Opposite " if _OPP.search(relation) else "Behind " if _BEHIND.search(relation) else ""
        out["landmark"] = (prefix + name)[:120]
        rest = rest[:m.start()] + " , " + rest[m.end():]

    rest = _PIN6.sub(" , ", rest)
    rest = re.sub(rf"(?:and |the |my )?{_PIN_WORD}(?![a-z])\W{{0,4}}(?:is|hai|code|no|number|है)?\W*(?:\d[\d ]*)?", " , ", rest, flags=re.I)
    if out.get("bad_pincode"):
        rest = rest.replace(out["bad_pincode"], " ")

    rest = re.sub(r"(?:,?\s*(?:and )?(?:not|instead of))\s+(?:flat |house |plot )?(?:no\.? )?\d+\w*", " ", rest, flags=re.I)
    rest = re.sub(r"\b(house|flat|plot|door) (?:number|no)\.? (?:is|hai)\s+(?=\w*\d)", r"\1 no ", rest, flags=re.I)
    protected = re.sub(r"\b(h|d|s|no|st|rd|opp|dr|mt|apt|bldg|sec)\.(?=\s*\w)", r"\1<dot>", rest, flags=re.I)
    pieces = []
    for sentence in re.split(r"(?:\.(?!\d)|[!?\n।])\s*", protected):
        sentence = sentence.replace("<dot>", ".")
        body = sentence
        if ":" in body and _COMPLAINT.search(body.split(":", 1)[0]):
            body = body.split(":", 1)[1]
        for i, piece in enumerate(body.split(",")):
            piece = _clean(_LEAD.sub("", piece, count=1) if i == 0 or _LEAD.match(piece)[0].strip(" ,-") else piece)
            if not piece:
                continue
            number, word = bool(re.search(r"\d", piece)), bool(_ADDR_WORD.search(piece))
            if _CITY.match(piece):
                out["city_named"] = piece
                continue
            if (_COMPLAINT.search(piece) or _GRIPE.search(piece) and not _PLACE.search(piece)) and not number or _GRIPE.search(piece) and not word:
                continue
            if not word and (find_dates(piece, date.today()) or find_slot(piece) or _FAR.search(piece)):
                continue
            if not word and not number and _has_other_intent(piece):
                continue
            if re.fullmatch(r"\W*(?:\w{1,2}|sorry|haan|hello|hi|wala|bhaiya|so|also|sir|madam)\W*", piece, re.I) and not number:
                continue
            pieces.append(piece)
    line = ", ".join(pieces)[:200]
    line = line[:1].upper() + line[1:]
    place = bool(_PLACE.search(line) or _ADDR_WORD.search(line))
    if line and (re.search(r"\d", line) or _ADDR_WORD.search(line) or "line1" in awaiting):
        if awaiting and "line1" not in awaiting and not place and "pincode" not in out:
            pass  # "it has been 3 days": a number, but no address
        elif awaiting and set(awaiting) <= {"landmark", "pincode"} and "landmark" in awaiting and "landmark" not in out \
                and not re.search(rf"(?<![a-z]){_HOUSE}(?![a-z])", line, re.I):
            out["landmark"] = line
        else:
            out["line1"] = line
    elif place and "landmark" in awaiting and "landmark" not in out:
        out["landmark"] = line
    return out


def merge_line1(old, new):
    """Combine a correction with what we have: "Flat 303" over "Flat 302, Shanti Apartments"."""
    if not old or new.lower() == old.lower():
        return new
    if not re.search(r"\d", old) and re.search(r"\d", new):
        return new if old.lower() in new.lower() else f"{new}, {old}"
    if "," not in new and "," in old:
        head, tail = old.split(",", 1)
        key = re.match(r"\s*([^\W\d]+)", new)
        if key and re.search(rf"(?<!\w){re.escape(key[1])}(?!\w)", head, re.I):
            return f"{new},{tail}"
        if not re.search(r"\d", new):
            return f"{old}, {new}"
        if re.fullmatch(r"[\w/-]{1,8}", new):
            return f"{new},{tail}"
    return new


# ---------------------------------------------------------------- entry point

_IF = re.compile(r"\b(?:if|agar|warna|varna|otherwise|unless|or else|nahi to+h?)\b(?! (?:possible|you can|ho sake))|अगर|वरना|नहीं तो|இல்லைன்னா|இல்லாவிட்டால்", re.I)
_RETURN_LATER = re.compile(r"\breturn\b[^.!?\n]{0,24}\b(?:later|after|policy|if i (?:do|did)|baad me|possible after)\b|\breturn (?:ho jayega|hota hai|milega|ho sakta)", re.I)


_FLAT_WRONG = re.compile(r"\b(?:flat|house|ghar|makaa?n|door|plot)(?: ka| ki)? (?:number|no\.?)(?= (?:is |hi |to )?(?:galat|wrong|incorrect)\b)", re.I)
# "Meeting at 11, come after that": the hour is when they are busy.
_AFTER_THAT = re.compile(r"(?<![a-z])(?:(?:uske|iske|us ke|is ke) (?:baad|bad)|after (?:that|it))(?![a-z])|(?:उसके|इसके) बाद|அதுக்கு அப்புறம்|அதன் பிறகு", re.I)


# "I don't need a call": about the call, not about the parcel.
_NO_CALLS = re.compile(r"\b(?:do not|don'?t|dont|no|not) (?:want|need|need for)(?: \w+){0,3}? (?:calls?|phone|otp|bill|invoice)\b|\b(?:calls?|phone|otp|bill|invoice)(?: ki| ka)? (?:(?:nahi|nahin|nhi) chah?iye|(?:zaroorat|jarurat) nahi|venam|vendam|venaam)\b|(?:कॉल|फोन|फ़ोन) नहीं (?:चाहिए|चाहिये)", re.I)


def _intents(text, p, no_visit=False):
    add = p.intents.add
    text = _FLAT_WRONG.sub("address", text)
    caps = _STOP_CAPS.search(text)
    if OPT_OUT.search(text) or _NO_MSG.search(text) or caps and not _STOP_PART.match(text[caps.start():]):
        add("opt_out")
    elif _OPT_WEAK.search(text):
        add("opt_out_weak")
    elif _UNCLEAR_STOP.search(text) or any(
            _MSG_WORD.search(text[a:b]) and _RTO_WEAK.search(text[a:b]) and not _GOODS_WORD.search(text[a:b])
            and not re.search(r"\b(?:it|this|ye|yeh|isko)\b|यह|ये|இது", text[a:b], re.I) for a, b in _clauses(text)):
        add("stop_or_return")
    if _ABUSE.search(text):
        add("abuse")
    if _PAY_PROBLEM.search(_NOT_NO.sub(" . ", text)):
        add("pay_problem")
        text = _PAY_PROBLEM.sub(" ", text)
    if _MONEY.search(text):
        add("discount")
        if _REFUND.search(text) and not _PRICE.search(_REFUND.sub(" ", text)):
            add("refund")
            if re.search(r"\?|(?<![a-z])(?:if|how|agar)(?![a-z])|अगर", text, re.I):
                text = _ONLINE.sub(" ", text)  # they ask about paying online, they have not chosen it
        text = _MONEY.sub(" ", text)
    if _FEE.search(text):
        add("desk")
        text = _FEE.sub(" ", text)
    if _COLLECT.search(text):
        add("desk")
        text = _COLLECT.sub(" ", text)
    if _MISCONDUCT.search(text):
        add("misconduct")
        text = re.sub(r"\b(?:cancel|refuse|reject)\w*", " ", _MISCONDUCT.sub(" ", text), flags=re.I)
    elif _OTP.search(text):
        add("problem")
    if _DESK.search(text):
        add("desk")
        text = _DESK.sub(" ", text)
    if _ORDER_CANCELLED.search(text):
        add("info")
        text = _ORDER_CANCELLED.sub(" ", text)
    if _DOOR_UPI.search(text):
        add("cash")
        add("door_upi")
        text = _DOOR_UPI.sub(" ", text)
    if _SEND_MAP.search(text):
        add("send_map")
        text = _SEND_MAP.sub(" ", text)
    keep = bool(_KEEP.search(text))
    body = _NO_CALLS.sub(" ", _KEEP.sub(" ", text))
    if keep:
        add("want")
    if no_visit:  # "it says refused, but nobody called": the word belongs to the report
        body = re.sub(r"\b(?:refus\w*|reject\w*|cancell?ed|returned|denied)\b", " ", body, flags=re.I)
    if _RETURN_LATER.search(body):
        add("desk")
    elif _IF.search(body) and _RTO_STRONG.search(body):
        add("want")  # "come tomorrow or I cancel" is still a wish to get it
    elif _RTO_STRONG.search(body) or _DONT_SEND.search(text):
        add("rto")
    elif _RTO_WEAK.search(body):
        add("rto_weak")
    elif _WANT.search(body):
        add("want")
    if _FAMILY.search(text):
        add("family")
    if _NO_ONLINE.search(text):
        add("no_online")
    elif _ONLINE.search(text):
        add("prepaid")
    if _NO_CASH.search(text):
        add("no_cash")
    elif _CASH.search(text):
        add("cash")
    if _PROBLEM.search(text):
        add("problem")
    if _WRONG_NUMBER.search(text):
        add("wrong_number")
    if _HUMAN.search(text):
        add("human")
    if _TRUST.search(text) and "abuse" not in p.intents:
        add("trust")
    if _INFO.search(text):
        add("info")
    if _OFF_TOPIC.search(text):
        add("off_topic")
    if _THANKS.search(text):
        add("thanks")
    if _ADDR_CHANGE.search(text):
        add("address_change")
    elif _ADDR_OK.search(text):
        add("address_ok")
    p.call_first = bool(_CALL_FIRST.search(text))
    if p.call_first and not _HUMAN.search(_CALL_FIRST.sub(" ", text)):
        p.intents.discard("human")  # the courier should call, not our desk

    plain = _NOT_NO.sub(" ", _KEEP.sub(" ", text))
    p.no = bool(_NO.search(plain))
    p.yes = bool(_YES.search(plain) or _EMOJI_YES.search(text))
    if re.search(r"(?:not|isn'?t|nahi|नहीं)\s+(?:ok|okay|correct|right|sure|fine|sahi|theek|सही|ठीक)|(?:sahi|theek|correct|सही|ठीक|சரி)\s*(?:nahi|nhi|नहीं|இல்லை|யில்லை)", plain, re.I):
        p.yes, p.no = False, True
    p.hedge = bool(_HEDGE.search(plain))
    p.mixed |= "discount" in p.intents and bool(p.intents & {"rto", "rto_weak"})
    left = re.sub(f"[{TAML}]{{1,4}}", " ", _POLITE.sub(" ", _NO.sub(" ", plain)))
    p.bare_no = p.no and not re.search(r"\w", left)
    if p.bare_no:  # the "ji" in "nahi ji" is manners, not a yes
        p.yes = False


# "Back in 10 days", "10 din baad aaunga": the customer comes back, not the courier.
_BACK = re.compile(r"(?<![a-z])(?:(?:i'?ll be |i am |i'?m |be |come |coming )?back (?:in|on|by|after|next|only)|return(?:ing)? (?:in|on|by|after|next|only)|(?:wapas |wapis |laut ?kar |ghar )?(?:aaunga|aaungi|aunga|aungi|aayenge|lautunga|lautungi|pahunchunga|pahunchungi)|thirumbi va\w*)(?![a-z])"
                   r"|(?:आऊंगा|आऊँगा|आऊंगी|आऊँगी|लौटूंगा|लौटूँगा|लौटूंगी|लौटूँगी|पहुंचूंगा|पहुँचूँगा)|(?:திரும்பி )?வருவேன்", re.I)


_LONG_AWAY = re.compile(r"(?<![a-z])(?:away|out|travell?ing|not (?:home|here|in town)) (?:of town )?for (?:a|an|one|two|three|\d+) (?:weeks?|months?)|(?:ek|do|teen|\d+) (?:hafte|hafta|mahine|mahina|week|month)s? (?:ke liye |tak )?(?:bahar|baahar|gaon|nahi)"
                        r"|(?:एक|दो|तीन|\d+) (?:हफ्ते|हफ़्ते|हफ्ता|महीने|महीना) (?:के लिए |तक )?(?:बाहर|गाँव|गांव|नहीं)", re.I)


def _hours_not_date(m, text):
    """"Tuesday 10-12" gives hours, "10-12" on its own a date."""
    rest = text[:m.start()] + " " + text[m.end():]
    return int(m[1]) <= 12 and int(m[2]) <= 12 and int(m[1]) != int(m[2]) and any(p.search(rest) for p in (*(q for _, q in _REL), *_WEEKDAYS))


def _asked(text, p, no_visit):
    """Note what they ask about, and take back what the question only seems to say."""
    if p.intents & {"opt_out", "stop_or_return", "abuse", "rto", "wrong_number", "pay_problem", "trust", "other_language", "family"}:
        return
    p.ask = questions.topic(text)
    if "human" in p.intents and p.ask != "call" or "off_topic" in p.intents and p.ask not in ("status", "late", "when"):
        p.ask = ""
    if p.ask:
        p.intents.discard("off_topic")
    if p.ask == "home":
        if p.leave:
            p.ask = ""
        elif questions.WHAT_IF.search(text):
            p.avoid, p.dates, p.slot = [], [], None
    if p.ask == "late" and questions.SINCE.search(text):
        p.dates, p.slot = [], None  # "waiting since yesterday morning"
    if p.ask == "late" and not p.dates:
        p.slot = None
    if p.ask == "missed" and not p.dates:
        p.slot = None
    if p.ask in ("later", "ack"):
        p.no = False  # "not sure"
    if p.ask == "coins":
        p.wants_change = False
    if p.ask == "call":
        p.call_first = True
        p.intents.discard("human")
    if p.ask == "cost" and re.search(r"\b(?:will|do|would|should) (?:i|we)\b|\b(?:dena|dene|lagega|lagenge)\b", text, re.I):
        p.intents.discard("misconduct")
    if p.ask in ("status", "late") and not re.search(r"\balready\b", text, re.I) and re.search(r"\b(?:not|never|yet)\b|n'?t\b", text, re.I):
        p.intents.discard("problem")  # "I haven't received it"


def understand(text, today, awaiting=(), expect_address=False):
    """Parse one customer message. `awaiting`: address fields we just asked for."""
    text, p = normalise(text), Parsed()
    link = _MAP.search(text)
    if link and len(link[0]) <= 300:
        p.map_link = link[0] if link[0].startswith("http") else "https://" + link[0]
    text = _URL.sub(" ", _MAP.sub(" ", text)).strip()
    # What they say about the courier, or about a neighbour's flat, is not their address.
    no_visit = bool(_NO_VISIT.search(text)) and not _ORDER_NOT_HERE.search(text)
    if no_visit:
        text = _NO_VISIT.sub(" ", text)
    m = _LEAVE.search(text)
    if m:
        who = next(v for v in (m["a"], m["b"], m["c"], m["d"]) if v)
        near = re.match(r"neigh|next|pado|पड़ो|பக்க", who, re.I)
        flat = re.search(r"\b(?:flat|house|door|room)(?: no\.?)? ?[\w-]*\d\w*", (m["x"] or m["y"] or "") if near else "", re.I)
        refused = re.search(r"\b(?:don'?t|do not|dont|never|not|mat|nahi)\b|मत|नहीं|வேண்டாம்", text[max(0, m.start() - 12):m.end()], re.I)
        p.leave = None if refused else ("neighbour" if near else "guard") + (f", {flat[0]}" if flat else "")
        cut = m.end() if flat or refused else m.start("x") if m["a"] else m.start("y") if m["b"] else m.end()
        text = (re.sub(r"\b(?:don'?t|do not|dont|never)\s*$", "", text[:m.start()], flags=re.I) if refused else text[:m.start()]) + " " + text[cut:]
    if not text.strip() and (p.map_link or p.leave):
        return p
    rest = text
    landmark = _LM_PRE.search(text) or _LM_POST.search(text)
    if has_address(text, awaiting) or (landmark and (expect_address or not _has_other_intent(text))):
        p.address = parse_address(text, awaiting)
        for value in p.address.values():  # so that "House No 24, May Street" is neither a "no" nor a date
            if value:
                rest = re.sub(re.escape(value), " ", rest, flags=re.I)
        if "line1" in p.address:
            for piece in p.address["line1"].split(", "):
                rest = re.sub(re.escape(piece), " ", rest, flags=re.I)
        rest = re.sub(r"\d{5,}", " ", rest)
        p.address.pop("city_named", None)
    cut = _STOP_PART.search(rest)
    if cut and not (OPT_OUT.search(rest) or _NO_MSG.search(rest) or _OPT_WEAK.search(rest) or _RTO_STRONG.search(rest)):
        # Only the named thing should stop. What is left of the message is what they do want.
        stopped = _GREET.sub(" ", cut[0])
        p.avoid = read_dates(stopped, today)[0]
        rest = rest[:cut.start()] + " . " + rest[cut.end():]
        p.intents |= {"want", "stop_part"}
        if _PLACE_IN_STOP.search(stopped):
            p.intents.add("address_change")
        p.no_late = bool(_LATE.search(stopped))
    stopped_days = p.avoid
    _intents(rest, p, no_visit)
    dated = fix_typos(re.sub(r"\bwhy not\b|\bnot (?:an? |any )(?:problem|issue)\b", " ", _GREET.sub(" ", rest), flags=re.I))
    dated = re.sub(r"(?<![\d/-])(\d{1,2})-(\d{1,2})(?![\d/-])", lambda m: f"{m[1]} to {m[2]}" if _hours_not_date(m, dated) else m[0], dated)
    spans = []
    p.dates, p.avoid = read_dates(dated, today, spans)
    if stopped_days:
        p.avoid = sorted({*p.avoid, *stopped_days} - set(p.dates))
    p.slot, p.too_far = find_slot(dated, spans), bool(_FAR.search(dated))
    if p.leave and not p.dates and len(p.avoid) == 1 and not _DO_NOT_COME.search(dated) \
            and any(x.search(dated) for x in (_BUSY_ALONE, _TIED_UP, _GOING_OUT, _CANNOT, _ABSENT)):
        p.dates, p.avoid = p.avoid, []  # "I am out tomorrow, give it to the guard" still means tomorrow
    if not p.dates and not p.too_far and len(p.avoid) == 1 and _someone_home(dated):
        p.dates, p.avoid = p.avoid, []  # "I won't be there tomorrow but my mother will"
    if p.slot in ("morning", "afternoon") and _AFTER_THAT.search(dated):
        p.slot = None
    if not (p.dates or p.avoid or p.slot or p.too_far or p.address or p.leave) and "rto" not in p.intents and _turned_down(dated, []) \
            and not re.search(r"\bcould ?(?:n'?t|not)\b", dated, re.I) \
            and not _someone_home(dated):
        p.no, p.yes, p.wants_change = True, False, True  # "I can't take it in the evening": the visit does not suit
    slots = {name for name, pattern in _SLOTS.items() if pattern.search(_before(dated))}
    p.mixed |= len({h[2] for h, _ in spans}) > 1 or len(slots) > 1
    days = list(dict.fromkeys(p.dates))
    if len(days) > 1 and not _CORRECTS.search(dated):
        p.dates, p.choice = [], days
    if _LONG_AWAY.search(dated) and not p.dates and not p.choice:
        p.too_far = p.returns_later = True
    away = _AWAY.search(dated) or _BACK.search(dated)
    p.returns_later = bool(_BACK.search(dated) and (p.too_far or away and p.date and p.date > today + timedelta(days=3))) or p.returns_later
    if p.date and p.date > today + timedelta(days=3) and re.search(rf"(?<![a-z]){_WEEK_AHEAD}", dated, re.I):
        p.returns_later = True  # they have named a day we cannot book, so a person takes over
    p.asks_visit = bool(_ASKS_VISIT.search(rest)) and not _ASKS_CHANGE.search(rest)
    p.wants_change = bool(re.search(r"\b(?:change|resched\w*|postpone|prepone|badal\w*|shift|(?:some|any|an)? ?other (?:day|time|date|slot)|(?:different|later) (?:day|time|date|slot)|(?:koi|kisi|kissi) (?:aur|dusre|doosre|dusra|doosra) (?:din|time|samay)|(?:aur|dusre|doosre) (?:kisi )?din|vera na+l\w*)\b"
                                r"|बदल|(?:किसी|कोई) (?:और|दूसरे|दूसरा) (?:दिन|समय)|மாற்ற|மாத்த|(?:வேற|வேறு|வேறொரு) (?:ஒரு )?(?:நாள்|நேர)", rest, re.I))
    p.fed_up = bool(awaiting) and not p.address and bool(_GRIPE.search(text))
    if "opt_out_weak" in p.intents:
        p.intents.discard("opt_out_weak")
        if not (p.dates or p.slot or p.avoid):
            p.intents.add("opt_out")
    if "opt_out" in p.intents and p.date and _LATE.search(rest) and not _STOP_CAPS.search(text) and any(
            _LATE.search(rest[a:b]) and (OPT_OUT.search(rest[a:b]) or _NO_MSG.search(rest[a:b])) for a, b in _clauses(rest)):
        p.intents.discard("opt_out")  # "don't message at night, come tomorrow morning"
        p.no_late = True
    if "stop_or_return" in p.intents:
        p.intents -= {"rto", "rto_weak"}
        if p.dates or p.slot or "opt_out" in p.intents:
            p.intents.discard("stop_or_return")
    if "pay_problem" in p.intents:
        p.intents -= {"prepaid", "no_online", "no_cash", "problem", "refund", "discount"} if not _PRICE.search(rest) else {"prepaid", "no_online", "no_cash", "problem"}
    alone = re.fullmatch(r"\W*(\d{1,2})\W*", dated)
    if alone and not awaiting and not p.dates:  # "24" after "which day?"
        d = _next_dom(today, int(alone[1])) if int(alone[1]) else None
        if d and d <= today + timedelta(days=3):
            p.dates = [d]
    if p.avoid and not p.dates:
        p.no = p.bare_no = False  # they turned down a day, not the parcel
        p.too_far = p.too_far or p.avoid[-1] >= today + timedelta(days=3) and bool(_AWAY.search(dated))
    if no_visit:
        p.intents.add("no_visit")
        if p.slot == "any" and not p.dates:  # "I was home all day" is not a slot
            p.slot = None
    if p.address:
        p.intents.discard("address_change")
        p.intents.discard("info")
    # "Who won the match today?" names a day but is not about delivery.
    question = re.search(r"\?|(?<![a-z])(?:who|what|kaun|kya)(?![a-z])|कौन|क्या|யார்|என்ன", rest, re.I)
    if (p.dates or p.slot) and not p.intents & {"want", "rto", "rto_weak", "prepaid", "cash"} and not _COME.search(rest) \
            and ("off_topic" in p.intents or question and len(rest.split()) > 4 and not p.slot):
        p.dates, p.slot = [], None
        p.intents.add("off_topic")
    # "I don't want it tomorrow, come Friday" is a reschedule; "don't want it, don't come tomorrow" is not.
    if "rto_weak" in p.intents:
        p.intents.discard("rto_weak")
        day_only = any(_RTO_WEAK.search(rest[a:b]) and read_dates(rest[a:b], today)[1] for a, b in _clauses(rest))
        p.intents.add("want" if p.date or day_only else "rto")
    if "rto" in p.intents and p.address.get("line1"):
        p.intents.discard("rto")
    _asked(rest, p, no_visit)
    if _OTHER_SCRIPT.search(text) and (p.empty or p.intents <= {"other_language"}):
        p.intents.add("other_language")
    return p
