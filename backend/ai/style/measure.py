"""Measures how one document is written.

The result has one entry for each kind of rule that the document says something about. What can't be seen in
it, such as the form of dates in a document without dates, is missing, and never counts for or against.
English only: other languages are measured for structure, lengths and conventions, not for grammar.
"""

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from ai.retrieval.graph import find_terms
from ai.retrieval.keywords import terms as stems

from .text import Part, sentences, words

MIN_SENTENCES = 3  # fewer say nothing about averages and habits
EXAMPLES = 2


@dataclass
class Example:
    position: int
    text: str


@dataclass
class Measurement:
    """`values` holds a choice, a number, or a list, depending on the kind of rule."""

    words: int = 0
    sentences: int = 0
    values: dict[str, Any] = field(default_factory=dict)
    examples: dict[str, list[Example]] = field(default_factory=dict)
    # Figures for people, which no rule needs: the share of passive sentences and so on.
    figures: dict[str, float] = field(default_factory=dict)
    prose: list[str] = field(default_factory=list)  # paragraphs of running text

    def put(self, kind: str, value, *examples: tuple[int, str]):
        if value is None or value == []:
            return
        self.values[kind] = value
        found = [Example(position, " ".join(text.split())[:300]) for position, text in examples if text]
        if found:
            self.examples[kind] = found[:EXAMPLES]


# ---------------------------------------------------------------- letters and memoranda

_date = (
    r"(?:\d{1,2}(?:st|nd|rd|th)?[\s./-]+(?:\d{1,2}|[A-Za-z]{3,9})[\s.,/-]+\d{4}|[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4}"
    r"|\d{4}-\d\d-\d\d)"
)
_LINES = {
    "reference": re.compile(
        r"^(?:(?:our\s+)?ref(?:erence)?|file|letter|memo|no)\b\.?\s*(?:no|number)?\.?\s*[:.]\s*(?=\S*\d|\[)",  # "[": a placeholder
        re.I,
    ),
    "date": re.compile(
        rf"^(?:dated?\b\W*(?:.{{0,25}}\d|\[)|(?:[A-Z][a-z]+,\s*)?(?:the\s+)?{_date}\.?$)", re.I
    ),
    "from": re.compile(r"^from\s*:", re.I),
    "addressee": re.compile(r"^to\s*(?:[,:]|$)", re.I),
    "subject": re.compile(r"^(?:sub(?:ject)?)\s*[:.–-]", re.I),
    "salutation": re.compile(
        r"^(?:(?:dear|respected|hi|hello)\b(?=.{0,60}$)|(?:sir|madam)(?:\s*(?:/|or)\s*(?:sir|madam))?\s*[,:]?$)",
        re.I,
    ),
    "sign_off": re.compile(
        r"^(?:yours\s+\w+|(?:with\s+)?(?:(?:kind|best|warm)\s+)?regards|sincerely|cheers|thanking\s+you)\s*[,.]?$",
        re.I,
    ),
    "enclosures": re.compile(r"^(?:encl(?:osures?)?|enclosed)\b\s*[:.–-]", re.I),
    "copies": re.compile(r"^(?:copy\s+(?:to|forwarded)|copies\s+to|cc|distribution)\b", re.I),
}


def letter_line(line: str) -> str | None:
    """Which part of a letter begins with this line."""
    return next((name for name, pattern in _LINES.items() if pattern.search(line)), None)


_TOP, _BOTTOM = 30, 25  # lines in which these parts can stand


def _letter_parts(parts: list[Part], result: Measurement) -> set[int]:
    """Finds the parts of a letter. Returns the numbers of the parts of the text that are not prose."""
    lines = [
        (index, part, line.strip())
        for index, part in enumerate(parts)
        if part.kind != "table"
        for line in f"{part.marker} {part.text}".strip().split("\n")
        if line.strip()
    ]
    found: dict[str, tuple[int, str]] = {}
    formal: set[int] = set()
    signed = False
    for number, (index, part, line) in enumerate(lines):
        if number >= _TOP and number < len(lines) - _BOTTOM:
            continue
        for name, pattern in _LINES.items():
            if name in found or not pattern.search(line) or len(line) > 250:
                continue
            if name in ("from", "addressee", "salutation", "reference", "subject") and number >= _TOP:
                continue
            found[name] = (part.position, line)
            formal.add(index)
            signed = signed or name == "sign_off"
            break
        else:
            # What stands below "Yours faithfully" is who signs, until a list of copies or enclosures.
            if signed and "signatory" not in found and not {"enclosures", "copies"} & set(found):
                found["signatory"] = (part.position, line)
                formal.add(index)
    # The words "To" and "From" alone also start a table of a meeting, so a letter needs a second sign.
    if len(found) >= 2:
        result.put("parts", list(found), *([found["subject"]] if "subject" in found else []))
        for name in ("salutation", "sign_off"):
            if name in found:
                result.put(name, [found[name][1]], found[name])
    return formal


# ---------------------------------------------------------------- structure

_SMALL = {
    "a",
    "an",
    "and",
    "as",
    "at",
    "by",
    "for",
    "from",
    "in",
    "of",
    "on",
    "or",
    "the",
    "to",
    "with",
    "vs",
    "per",
}
_summary = re.compile(r"\bsummary\b|\bhighlights\b|\bat a glance\b", re.I)
_conclusion = re.compile(r"\bconclu", re.I)
_recommend = re.compile(r"\brecommend", re.I)
_recommend_sentence = re.compile(r"\brecommend(?:s|ed)?\b", re.I)


def heading_case(text: str) -> str | None:
    found = [word for word in words(text) if word[0].isascii() and word[0].isalpha()]
    if not found:
        return None
    if all(word.isupper() for word in found) and sum(map(len, found)) >= 4:
        return "upper"
    rest = [word for word in found[1:] if word.lower() not in _SMALL]
    if not rest or not found[0][0].isupper():
        return None  # one word looks the same in both
    return "title" if all(word[0].isupper() for word in rest) else "sentence"


def _majority(values: list, share=0.7):
    values = [value for value in values if value is not None]
    if not values:
        return None
    value, count = Counter(values).most_common(1)[0]
    return value if count >= share * len(values) else None


def marker_kind(marker: str) -> str:
    bare = marker.strip("().")
    if not bare or not bare[0].isalnum():
        return "bullets"
    if bare[0].isdigit():
        return "numbers"
    return "roman" if re.fullmatch(r"[IVXL]+", bare) and bare != "L" else "letters"


def first_heading_is_title(parts: list[Part]) -> bool:
    """The first heading is the title of the document when nothing but it stands at the top, and when it has no
    number while others do."""
    headings = [part for part in parts if part.kind == "heading"]
    if not headings or parts[0] is not headings[0]:
        return False
    first, rest = headings[0], headings[1:]
    if first.marker:
        return False
    return (
        not rest
        or any(part.marker for part in rest)
        or (first.level or 1) <= min(part.level or 1 for part in rest)
    )


def _structure(parts: list[Part], result: Measurement):
    headings = [part for part in parts if part.kind == "heading"]
    body = headings[1:] if first_heading_is_title(parts) else headings
    result.put("sections", [part.text for part in body])
    shown = [(part.position, f"{part.marker} {part.text}") for part in body]
    result.put("heading_case", _majority([heading_case(part.text) for part in body]), *shown)
    if len(body) >= 2:
        names = {"numbers": "number", "roman": "roman", "letters": "letter"}
        marks = [names.get(marker_kind(part.marker), "none") if part.marker else "none" for part in body]
        result.put("heading_numbering", _majority(marks), *shown)

    items = [part for part in parts if part.kind == "list_item" and part.marker]
    marks = [marker_kind(part.marker) for part in items]
    result.put(
        "lists",
        _majority(["letters" if mark == "roman" else mark for mark in marks], 0.6),
        *((part.position, f"{part.marker} {part.text}") for part in items),
    )

    tables = [index for index, part in enumerate(parts) if part.kind == "table"]
    if tables:
        result.put("tables", "used")
        result.put(
            "table_columns", list(dict.fromkeys(name for index in tables for name in parts[index].header))
        )
        places, shown = [], []
        for index in tables:
            for place, near in (("above", index - 1), ("below", index + 1)):
                if 0 <= near < len(parts) and re.match(r"table\s*[-–.]?\s*[\dIVX]+", parts[near].text, re.I):
                    places.append(place)
                    shown.append((parts[near].position, parts[near].text))
                    break
        result.put("table_caption", _majority(places), *shown)

    # What stands under a heading, until the next one of the same or a higher level.
    def under(pattern) -> list[Part]:
        for index, part in enumerate(parts):
            if part.kind == "heading" and pattern.search(part.text):
                following = []
                for other in parts[index + 1 :]:
                    if other.kind == "heading" and (other.level or 1) <= (part.level or 1):
                        break
                    following.append(other)
                return following
        return []

    if summary := under(_summary):
        result.put("summary_length", sum(len(words(part.text)) for part in summary) or None)
    if section := [part for part in under(_conclusion) if part.kind == "paragraph"]:
        start = sentences(section[0].text)[0]
        result.put("conclusion", [start], (section[0].position, start))
    advice = [part for part in under(_recommend) if part.kind in ("paragraph", "list_item")]
    if not advice:
        advice = [
            part for part in parts if part.kind == "paragraph" and _recommend_sentence.search(part.text)
        ]
    if advice:
        listed = [part for part in advice if part.kind == "list_item" or part.marker]
        form = "sentences"
        if len(listed) >= len(advice) / 2:
            form = "bullets" if marker_kind(listed[0].marker) == "bullets" else "numbered"
        result.put(
            "recommendations", form, *((part.position, f"{part.marker} {part.text}") for part in advice)
        )


# ---------------------------------------------------------------- sentences

_passive = re.compile(
    r"\b(?:is|are|was|were|be|been|being)\s+(?:(?:not|also|now|hereby|thus|further|duly|\w+ly)\s+)*"
    r"(?:\w+(?:ed|own|oken|osen|itten|iven|aken)|made|held|sent|put|set|kept|found|done|paid|built|laid|met|"
    r"brought|sought|shown|drawn|seen|read|left|lost|told|said|begun|borne|understood|cut)\b",
    re.I,
)
_we = re.compile(r"\b(?:we|our|ours|us)\b", re.I)
_i = re.compile(r"\b(?:I(?!\.)|my|mine|[Mm]e)\b|\bMy\b")
_contraction = re.compile(
    r"\b(?:\w+n['’]t|(?:I|you|we|they|he|she|it|that|there)['’](?:m|re|ve|ll|d|s))\b", re.I
)
_obligation = re.compile(r"\b(shall|must|should)\b", re.I)
_BRITISH = re.compile(
    r"\b(?:\w*(?:colour|favour|honour|labour|neighbour|behaviour|endeavour)\w*|(?:centre|metre|litre|fibre|theatre)s?|"
    r"programmes?|catalogues?|defence|offence|licence|cheques?|tonnes?|fulfil|enrol|instalments?|"
    r"(?:travel|cancel|label|model|signal|fuel)l(?:ed|ing)|"
    r"(?:organ|recogn|util|author|final|real|summar|standard|optim|minim|maxim|special|central|normal|modern|"
    r"emphas|priorit|categor|mobil|character|initial|general)is(?:e[ds]?|ing|ations?))\b",
    re.I,
)
# "Organize" is no sign of American spelling, because careful British writers use it too.
_AMERICAN = re.compile(
    r"\b(?:\w*(?:color|favor|honor|labor|neighbor|behavior|endeavor)(?:s|ed|ing|able|ite|al)?|"
    r"(?:center|liter|fiber|theater)s?|programs?(?=\s+of)|catalogs?|defense|offense|fulfill|enroll|installments?|"
    r"(?:travel|cancel|label|model|signal|fuel)(?:ed|ing))\b",
    re.I,
)


def _prose(parts: list[Part], formal: set[int]) -> list[Part]:
    """Running text: not addresses, labels such as "From: Stores Section", or names."""
    result = []
    for index, part in enumerate(parts):
        if index in formal or part.kind not in ("paragraph", "list_item"):
            continue
        length = len(words(part.text))
        if length >= 12 or (length >= 4 and part.text.rstrip('"”’)').endswith((".", "!", "?", ";", "।"))):
            result.append(part)
    return result


def _language(prose: list[Part], result: Measurement):
    found = [(part.position, item) for part in prose for item in sentences(" ".join(part.text.split("\n")))]
    result.sentences = len(found)
    if not found:
        return
    paragraphs = [part for part in prose if part.kind == "paragraph"]
    if paragraphs:
        first = sentences(" ".join(paragraphs[0].text.split("\n")))[0]
        last = sentences(" ".join(paragraphs[-1].text.split("\n")))[-1]
        result.put("opening", [first], (paragraphs[0].position, first))
        if last != first:
            result.put("closing", [last], (paragraphs[-1].position, last))
    if len(found) < MIN_SENTENCES:
        return
    size = [len(words(item)) for _, item in found]
    result.put("sentence_length", round(sum(size) / len(size), 1))
    if len(paragraphs) >= 2:
        size = [len(words(part.text)) for part in paragraphs]
        result.put("paragraph_length", round(sum(size) / len(size), 1))

    def those(pattern) -> list[tuple[int, str]]:
        return [(position, text) for position, text in found if pattern.search(text)]

    total = len(found)
    passive, we, i = those(_passive), those(_we), those(_i)
    share = len(passive) / total
    result.figures |= {"passive": share, "we": len(we) / total, "i": len(i) / total}
    result.put("voice", "passive" if share >= 0.25 else "active" if share <= 0.1 else None, *passive)
    if max(len(we), len(i)) / total < 0.05:
        result.put("person", "impersonal")
    elif len(we) != len(i):
        result.put("person", "we" if len(we) > len(i) else "i", *(we if len(we) > len(i) else i))
    short = those(_contraction)
    result.put("contractions", "allowed" if short else "avoid", *short)


def _spelling(text: str, result: Measurement):
    british = [match[0].lower() for match in _BRITISH.finditer(text)]
    american = [match[0].lower() for match in _AMERICAN.finditer(text)]
    value = _majority(["british"] * len(british) + ["american"] * len(american), 0.75)
    shown = {"british": british, "american": american}.get(value, [])
    result.put("spelling", value, (0, ", ".join(list(dict.fromkeys(shown))[:6])))


# ---------------------------------------------------------------- conventions

_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|"
    r"Nov(?:ember)?|Dec(?:ember)?)\.?"
)
_DATES = {
    "ordinal": re.compile(rf"\b\d{{1,2}}(?:st|nd|rd|th)\s+(?:of\s+)?{_MONTH},?\s+\d{{4}}\b", re.I),
    "day_month_year": re.compile(rf"\b\d{{1,2}}\s+{_MONTH},?\s+\d{{4}}\b", re.I),
    "month_day_year": re.compile(rf"\b{_MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}\b", re.I),
    "dots": re.compile(r"(?<![\w./-])\d{1,2}\.\d{1,2}\.(?:\d\d)?\d\d(?![\w/-])"),
    "slashes": re.compile(r"(?<![\w./-])\d{1,2}/\d{1,2}/(?:\d\d)?\d\d(?![\w/-])"),
    "dashes": re.compile(r"(?<![\w./-])\d{1,2}-\d{1,2}-(?:\d\d)?\d\d(?![\w/-])"),
    "iso": re.compile(r"(?<![\w./-])\d{4}-\d\d-\d\d(?![\w/-])"),
}
_CURRENCY = {
    "rs": re.compile(r"\bRs\b\.?\s*\d", re.I),
    "sign": re.compile(r"₹\s*\d"),
    "inr": re.compile(r"\bINR\s*\d"),
    "word": re.compile(r"\b[\d,.]*\d(?:\s+(?:lakh|crore|thousand|million))?\s+rupees\b", re.I),
    "dollar": re.compile(r"\$\s*\d"),
    "euro": re.compile(r"€\s*\d"),
    "pound": re.compile(r"£\s*\d"),
}
_GROUPS = {
    "indian": re.compile(r"(?<![\d,])\d{1,2}(?:,\d\d)+,\d{3}(?![\d,])"),
    "western": re.compile(r"(?<![\d,])\d{1,3}(?:,\d{3}){2,}(?!,?\d)|(?<![\d,])\d{3},\d{3}(?!,?\d)"),
}


def _forms(kind: str, patterns: dict, parts: list[Part], result: Measurement, share=0.6):
    found = [
        (name, part.position, match[0])
        for part in parts
        for name, pattern in patterns.items()
        for match in pattern.finditer(part.text)
    ]
    value = _majority([name for name, _, _ in found], share)
    result.put(kind, value, *((position, text) for name, position, text in found if name == value))


_short_form = re.compile(r"(?<![\w/.-])[A-Z]{2,6}(?:s)?(?![\w/-]|\.\w)")


def short_forms(text: str) -> set[str]:
    """Words in capitals inside normal text: abbreviations."""
    found = set()
    for line in text.split("\n"):
        letters = [char for char in line if char.isalpha()]
        if letters and sum(char.isupper() for char in letters) <= 0.6 * len(letters):
            found |= {match[0].rstrip("s") for match in _short_form.finditer(line)}
    return {item for item in found if not re.fullmatch(r"[IVX]+", item)}


def measure(parts: list[Part]) -> Measurement:
    result = Measurement()
    formal = _letter_parts(parts, result)
    text = "\n".join(part.text for part in parts)
    result.words = len(words(text))
    if not result.words:
        return result
    result.put("length", result.words)
    _structure(parts, result)
    prose = _prose(parts, formal)
    result.prose = [" ".join(part.text.split("\n")) for part in prose]
    _language(prose, result)
    numbered = [
        part
        for part in prose
        if part.marker[:1].isdigit() and (part.kind == "paragraph" or len(words(part.text)) >= 12)
    ]
    running = [part for part in prose if part.kind == "paragraph" or part in numbered]
    if len(running) >= 2:
        share = len(numbered) / len(running)
        value = "numbered" if share >= 0.5 else "plain" if share <= 0.1 else None
        result.put(
            "numbered_paragraphs",
            value,
            *((part.position, f"{part.marker} {part.text}") for part in numbered),
        )
    _spelling(text, result)
    _forms("dates", _DATES, parts, result)
    _forms("currency", _CURRENCY, parts, result)
    _forms("digit_groups", _GROUPS, parts, result)
    duties = [
        (part.position, item, match[1].lower())
        for part in prose
        for item in sentences(part.text)
        for match in _obligation.finditer(item)
    ]
    if len(duties) >= 2:
        value = _majority([word for _, _, word in duties], 0.6)
        result.put("obligation", value, *((place, item) for place, item, word in duties if word == value))
    explained = find_terms(text)
    result.put("abbreviations", [f"{item.label}: {item.meaning}" for item in explained])
    if short_forms(text):
        known = {item.label for item in explained}
        places = [
            (part.position, part.text) for part in parts if any(f"({name})" in part.text for name in known)
        ]
        result.put("explain_abbreviations", "first_use" if known else "never", *places)
    return result


def heading_key(text: str) -> str:
    """ "Conclusion" and "3. Conclusions" are the same section."""
    return " ".join(stems(text)) or text.lower()
