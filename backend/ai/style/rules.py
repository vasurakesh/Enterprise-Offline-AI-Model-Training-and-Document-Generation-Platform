"""The catalogue of style rules.

A rule has a kind and a value, and its wording is made from both. So what people read, what the language
model is told and what the check looks for can never drift apart. Rules that fit no kind are free text.
"""

from dataclasses import dataclass, field
from typing import Any, Literal

LANGUAGE, STRUCTURE, CONVENTIONS, VOCABULARY = "language", "structure", "conventions", "vocabulary"
GROUPS = {
    STRUCTURE: "Document structure",
    LANGUAGE: "Language and sentences",
    CONVENTIONS: "Numbers, dates and lists",
    VOCABULARY: "Words and phrases",
}
MAX_ITEMS, MAX_ITEM_LENGTH, MAX_TEXT = 60, 200, 1000
CUSTOM = "custom"


@dataclass(frozen=True)
class Kind:
    key: str
    group: str
    label: str
    input: Literal["choice", "range", "list", "text"]
    # For lists and ranges, with {} for the value. For choices, each option has its own sentence.
    sentence: str = ""
    options: dict[str, tuple[str, str]] = field(default_factory=dict)  # value -> (name, sentence)
    ordered: bool = False
    # Whether a program can tell if a text follows it.
    checked: bool = True
    # Applies only to a complete document, not to a paragraph of one.
    whole: bool = False


PARTS = {
    "reference": "reference number",
    "date": "date",
    "from": "sender",
    "addressee": "addressee",
    "subject": "subject line",
    "salutation": "salutation",
    "sign_off": "closing words",
    "signatory": "name or post of the signatory",
    "enclosures": "list of enclosures",
    "copies": "list of copies",
}

_KINDS = [
    # Structure
    Kind("parts", STRUCTURE, "Parts of the document", "list",
         "Include these parts, in this order: {}.", ordered=True, whole=True),
    Kind("sections", STRUCTURE, "Sections", "list",
         "Use these sections, in this order: {}.", ordered=True, whole=True),
    Kind("opening", STRUCTURE, "Opening words", "list",
         "Begin the text itself with words such as: {}.", whole=True),
    Kind("conclusion", STRUCTURE, "Conclusion", "list",
         "Begin the conclusion with words such as: {}.", whole=True),
    Kind("closing", STRUCTURE, "Last sentence", "list",
         "Begin the last sentence with words such as: {}.", whole=True),
    Kind("salutation", STRUCTURE, "Salutation", "list", "Address the reader with: {}.", whole=True),
    Kind("sign_off", STRUCTURE, "Closing words", "list", "Sign off with: {}.", whole=True),
    Kind("summary_length", STRUCTURE, "Length of the summary", "range",
         "Write the summary in {} words.", whole=True),
    Kind("recommendations", STRUCTURE, "Recommendations", "choice", whole=True, options={
        "numbered": ("Numbered list", "Give recommendations as a numbered list."),
        "bullets": ("Bulleted list", "Give recommendations as a bulleted list."),
        "sentences": ("Sentences", "Write recommendations as full sentences in paragraphs, not as a list."),
    }),
    Kind("length", STRUCTURE, "Length of the document", "range", "Write {} words in total.", whole=True),
    Kind("page_header", STRUCTURE, "Page header", "list", "The page header reads: {}.", checked=False, whole=True),
    Kind("page_footer", STRUCTURE, "Page footer", "list", "The page footer reads: {}.", checked=False, whole=True),
    # Language
    Kind("person", LANGUAGE, "Who is speaking", "choice", options={
        "impersonal": ("Impersonal", "Write impersonally. Do not use “I”, “we”, “my” or “our”."),
        "we": ("We", "Speak for the organization as “we”."),
        "i": ("I", "Write in the first person singular, such as “I am directed to”."),
    }),
    Kind("voice", LANGUAGE, "Active or passive", "choice", options={
        "passive": ("Often passive", "Use the passive voice often, such as “the proposal has been examined”."),
        "active": ("Mostly active", "Prefer the active voice: say who does what."),
    }),
    Kind("sentence_length", LANGUAGE, "Sentence length", "range", "Write sentences of {} words on average."),
    Kind("paragraph_length", LANGUAGE, "Paragraph length", "range", "Write paragraphs of {} words on average."),
    Kind("contractions", LANGUAGE, "Short forms", "choice", options={
        "avoid": ("Avoid", "Do not use short forms such as “don't” or “it's”."),
        "allowed": ("Allowed", "Short forms such as “don't” are fine."),
    }),
    Kind("obligation", LANGUAGE, "Word for an obligation", "choice", options={
        "shall": ("shall", "State requirements with “shall”."),
        "must": ("must", "State requirements with “must”."),
        "should": ("should", "State requirements with “should”."),
    }),
    Kind("spelling", LANGUAGE, "Spelling", "choice", options={
        "british": ("British", "Use British spelling, such as “colour” and “centre”."),
        "american": ("American", "Use American spelling, such as “color” and “center”."),
    }),
    # Conventions
    Kind("heading_case", CONVENTIONS, "Capitals in headings", "choice", options={
        "upper": ("ALL CAPITALS", "Write headings in ALL CAPITALS."),
        "title": ("Every Main Word", "Capitalize Every Main Word in headings."),
        "sentence": ("First word only", "In headings, capitalize only the first word and names."),
    }),
    Kind("heading_numbering", CONVENTIONS, "Numbers of headings", "choice", options={
        "number": ("1, 1.1, 2", "Number the headings 1, 1.1, 2 and so on."),
        "roman": ("I, II, III", "Number the headings with Roman numerals."),
        "letter": ("A, B, C", "Number the headings with letters."),
        "none": ("No numbers", "Do not number the headings."),
    }),
    Kind("numbered_paragraphs", CONVENTIONS, "Numbers of paragraphs", "choice", whole=True, options={
        "numbered": ("Numbered", "Number the paragraphs 1., 2., 3."),
        "plain": ("Not numbered", "Do not number the paragraphs."),
    }),
    Kind("lists", CONVENTIONS, "Lists", "choice", options={
        "bullets": ("Bullets", "Use bullets for lists."),
        "numbers": ("1, 2, 3", "Number the items of a list 1, 2, 3."),
        "letters": ("(a), (b), (c)", "Mark the items of a list (a), (b), (c)."),
    }),
    Kind("tables", CONVENTIONS, "Tables", "choice", whole=True, options={
        "used": ("Usual", "Give figures and comparisons in a table with a header row."),
    }),
    Kind("table_columns", CONVENTIONS, "Columns of tables", "list",
         "Usual column headings of a table: {}.", checked=False),
    Kind("table_caption", CONVENTIONS, "Table titles", "choice", options={
        "above": ("Above the table", "Put a numbered title above each table, such as “Table 1: Quantities”."),
        "below": ("Below the table", "Put a numbered title below each table, such as “Table 1: Quantities”."),
    }),
    # The sentences carry no example date: small models copy it into the text.
    Kind("dates", CONVENTIONS, "Dates", "choice", options={
        "day_month_year": ("12 March 2026", "Write dates as day, name of the month and year, without “th” or commas."),
        "ordinal": ("12th March 2026", "Write dates as day with “th”, name of the month and year."),
        "month_day_year": ("March 12, 2026", "Write dates as name of the month, day, comma and year."),
        "dots": ("12.03.2026", "Write dates in figures as day.month.year, with dots."),
        "slashes": ("12/03/2026", "Write dates in figures as day/month/year, with slashes."),
        "dashes": ("12-03-2026", "Write dates in figures as day-month-year, with dashes."),
        "iso": ("2026-03-12", "Write dates in figures as year-month-day, with dashes."),
    }),
    Kind("currency", CONVENTIONS, "Amounts of money", "choice", options={
        "rs": ("Rs. 500", "Write amounts like Rs. 500."),
        "sign": ("₹500", "Write amounts like ₹500."),
        "inr": ("INR 500", "Write amounts like INR 500."),
        "word": ("500 rupees", "Write amounts like 500 rupees."),
        "dollar": ("$500", "Write amounts like $500."),
        "euro": ("€500", "Write amounts like €500."),
        "pound": ("£500", "Write amounts like £500."),
    }),
    Kind("digit_groups", CONVENTIONS, "Large numbers", "choice", options={
        "indian": ("12,50,000", "Group digits the Indian way: 12,50,000."),
        "western": ("1,250,000", "Group digits in threes: 1,250,000."),
    }),
    # Vocabulary
    Kind("phrases", VOCABULARY, "Standard phrases", "list", "Use these standard phrases where they fit: {}.",
         checked=False),
    Kind("vocabulary", VOCABULARY, "Usual terms", "list", "Prefer the organization's own terms: {}.",
         checked=False),
    Kind("abbreviations", VOCABULARY, "Abbreviations", "list", "Abbreviations and what they stand for: {}."),
    Kind("explain_abbreviations", VOCABULARY, "Explaining abbreviations", "choice", whole=True, options={
        "first_use": ("At first use", "Write an abbreviation out at its first use, with the short form in brackets."),
    }),
    Kind(CUSTOM, LANGUAGE, "Own rule", "text", "{}", checked=False),
]  # fmt: skip
KINDS = {kind.key: kind for kind in _KINDS}
KIND_CHOICES = [(kind.key, kind.label) for kind in _KINDS]
ORDER = {key: index for index, key in enumerate(KINDS)}


def clean_value(key: str, value: Any) -> Any:
    """The value in its stored form. Raises ValueError with a message for the person who entered it."""
    kind = KINDS.get(key)
    if kind is None:
        raise ValueError("This kind of rule does not exist.")
    if kind.input == "choice":
        if not isinstance(value, str) or value not in kind.options:
            raise ValueError("Choose one of the options.")
        return value
    if kind.input == "text":
        text = " ".join(value.split()) if isinstance(value, str) else ""
        if not text or len(text) > MAX_TEXT:
            raise ValueError(f"Write the rule in at most {MAX_TEXT} characters.")
        return text
    if kind.input == "range":
        good = isinstance(value, list) and len(value) == 2
        if not good or any(type(item) is not int or not 1 <= item <= 1_000_000 for item in value):
            raise ValueError("Enter two whole numbers above 0.")
        if value[0] > value[1]:
            raise ValueError("The first number can't be larger than the second.")
        return value
    items = (
        [" ".join(item.split()) for item in value if isinstance(item, str)] if isinstance(value, list) else []
    )
    items = list(dict.fromkeys(item for item in items if item))
    if not items:
        raise ValueError("Enter at least one entry.")
    if len(items) > MAX_ITEMS or any(len(item) > MAX_ITEM_LENGTH for item in items):
        raise ValueError(f"Enter at most {MAX_ITEMS} entries of at most {MAX_ITEM_LENGTH} characters.")
    if key == "parts" and not set(items) <= set(PARTS):
        raise ValueError("Choose the parts from the list.")
    return items


def sentence(key: str, value: Any, limit: int | None = None) -> str:
    """The rule in words. `limit` shortens long lists, for models with little room."""
    kind = KINDS[key]
    if kind.input == "choice":
        return kind.options[value][1]
    if kind.input == "range":
        low, high = value
        return kind.sentence.format(f"about {low}" if low == high else f"{low} to {high}")
    if kind.input == "text":
        return value
    items = [PARTS[item] for item in value] if key == "parts" else value
    if kind.group == VOCABULARY or key in ("opening", "conclusion", "closing", "salutation", "sign_off"):
        items = [f"“{item}”" for item in items]
    return kind.sentence.format("; ".join(items[:limit]))


def catalogue() -> list[dict]:
    """What a form needs to offer every kind."""
    return [
        {
            "key": kind.key,
            "group": kind.group,
            "group_label": GROUPS[kind.group],
            "label": kind.label,
            "input": kind.input,
            "checked": kind.checked,
            "whole": kind.whole,
            "ordered": kind.ordered,
            "options": [{"value": value, "label": name} for value, (name, _) in kind.options.items()]
            if kind.input == "choice"
            else [{"value": value, "label": name} for value, name in PARTS.items()]
            if kind.key == "parts"
            else [],
        }
        for kind in _KINDS
    ]
