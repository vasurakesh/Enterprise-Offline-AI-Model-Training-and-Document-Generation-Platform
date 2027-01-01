"""What the language model is told when it writes in a style."""

import re
from typing import Any

from ai.documents.metadata import find_dates
from ai.retrieval.graph import find_codes
from ai.retrieval.passages import estimate_tokens

from .measure import letter_line
from .rules import KINDS, sentence
from .terms import Term

LIST_LIMIT = 12  # entries of a long list; more only distract a small model
_ABOUT_FILE = ("page_header", "page_footer")
# Rules that hold at one place only, when a long text is written in several pieces.
_START = ("parts", "opening", "salutation")
_END = ("sign_off", "closing", "conclusion", "recommendations")

REWRITE = """You rewrite text in the writing style of an organization.
Rules:
- Keep every fact. Every number, date, amount, name and condition must stay exactly as it is.
- Add nothing: no new facts, reasons, names, numbers or dates.
- Write in the language of the text.
- Write only the rewritten text, without any remark before or after it."""

# For a text that lacks the structure of the document it should become.
DOCUMENT = """You turn rough text into an official document in the writing style of an organization.
Rules:
- The document says everything the text says: every number, date, amount, name and condition, exactly as it is.
- Never invent a fact, name, number, date, reference or amount.
- Where the style needs something that the text does not say, write a placeholder in square brackets, such as
  [date] or [reference number].
- Write only the document, without any remark before or after it."""

DRAFT = """You write official documents in the writing style of an organization.
Rules:
- Use only facts from the user's message. Never invent a name, number, date, reference or amount.
- Where the document needs something that the message does not say, write a placeholder in square brackets,
  such as [date] or [reference number].
- Write only the document, without any remark before or after it."""

EXAMPLES = """Examples of this style from earlier documents. Copy how they are written, never what they say: \
their names, numbers, dates and subjects do not belong in your text."""


def brief(rules: list[tuple[str, Any]], terms: list[Term] = (), *, whole=True, first=True, last=True) -> str:
    """The style as a short list of instructions."""
    lines = []
    for kind, value in rules:
        spec = KINDS[kind]
        if kind in _ABOUT_FILE or (spec.whole and not whole):
            continue
        if (
            (kind in _START and not first)
            or (kind in _END and not last)
            or (kind == "length" and not (first and last))
        ):
            continue
        lines.append(f"- {sentence(kind, value, LIST_LIMIT)}")
    for term in terms:
        line = f"- Write “{term.term}”"
        line += f" (abbreviation {term.abbreviation})" if term.abbreviation else ""
        line += f", never {', '.join(f'“{item}”' for item in term.avoid)}" if term.avoid else ""
        lines.append(f"{line}.")
    return "\n".join(["The style:", *lines]) if lines else ""


def masked(text: str) -> str:
    """An example without its figures and people, so that none of them can end up in a new document. When a
    model copies the placeholder instead, the check lists it as a gap to fill in."""
    for start, end, _ in reversed(find_dates(text)):
        text = f"{text[:start]}[date]{text[end:]}"
    for code in find_codes(text):
        text = text.replace(code, "[reference number]")
    lines, people = [], ""
    for line in text.split("\n"):
        part = letter_line(line.strip())
        if part:
            people = {"addressee": "[addressee]", "sign_off": "[name or post]"}.get(part, "")
            if part in ("addressee", "from", "copies") and (found := re.match(r"(.*?:)\s*\S", line)):
                line, people = f"{found[1]} [name or post]", ""
        elif people and line.strip():
            # An address has several lines, which one placeholder replaces.
            if lines[-1] == people or (lines[-1] == "" and lines[-2:-1] == [people]):
                continue
            line = people
        # The number in front of a paragraph or a heading belongs to the style.
        marker = re.match(r"(?:# )?(?:\d{1,2}(?:\.\d{1,2})*[.)]?\s)?", line)[0]
        lines.append(marker + re.sub(r"\d+(?:[.,]\d+)*", "[number]", line[len(marker) :]))
    return "\n".join(lines)


def system_message(task: str, style: str, examples: list[str], base: str = "") -> str:
    shown = (
        "\n\n".join([EXAMPLES, *(f"<example>\n{masked(item)}\n</example>" for item in examples)])
        if examples
        else ""
    )
    return "\n\n".join(item for item in (base, task, style, shown) if item)


def rewrite_message(
    text: str, problems: list[str], *, part: int = 1, parts: int = 1, wish: str = "", lost: list[str] = ()
) -> str:
    lines = [f"Text to rewrite:\n<text>\n{text}\n</text>"]
    if parts > 1:
        lines.append(
            f"This is part {part} of {parts} of a longer text. Rewrite only this part, and do not add an "
            "introduction or an ending of your own."
        )
    if problems:
        lines.append(
            "The text does not follow these rules yet:\n" + "\n".join(f"- {item}" for item in problems)
        )
    if lost:
        lines.append(
            "These facts were lost. Put them back where they fit:\n" + "\n".join(f"- {item}" for item in lost)
        )
    if wish:
        lines.append(f"Also do this: {wish}")
    # Repeated at the end, because small models forget what stands before a long text.
    lines.append(
        "Write the whole text again in the style. Keep every fact, number, date and name. Add nothing."
    )
    return "\n\n".join(lines)


def document_message(text: str, wish: str = "") -> str:
    wish = f"Also do this: {wish}\n\n" if wish else ""
    return (
        f"Text:\n<text>\n{text}\n</text>\n\n{wish}Write this as a complete document in the style, with all the parts "
        "that the style needs. Use only the facts of the text, keep every one of them, and put placeholders in "
        "square brackets for what is missing."
    )


def draft_message(instruction: str) -> str:
    return (
        f"{instruction}\n\nWrite the document in the style. Use only the facts above, and put placeholders in "
        "square brackets for what is missing."
    )


def split_text(text: str, limit: int) -> list[str]:
    """Pieces of at most about `limit` tokens, cut between paragraphs where possible."""
    pieces, current = [], ""
    for paragraph in re.split(r"\n\s*\n", text.strip()):
        while estimate_tokens(paragraph) > limit:
            if current:
                pieces.append(current)
                current = ""
            cut = max(1, len(paragraph) * limit // estimate_tokens(paragraph))
            ends = [paragraph.rfind(sign, 1, cut) for sign in ("\n", ". ", " ")]
            at = next((end + 1 for end in ends if end > cut // 3), cut)
            pieces.append(paragraph[:at].strip())
            paragraph = paragraph[at:].strip()
        if current and estimate_tokens(f"{current}\n\n{paragraph}") > limit:
            pieces.append(current)
            current = ""
        current = f"{current}\n\n{paragraph}".strip()
    return [item for item in [*pieces, current] if item]


def without_wrapping(text: str) -> str:
    """Removes what models put around a text although they were told not to."""
    text = re.sub(r"</?(?:text|example|document)>", "", text).strip()
    if match := re.fullmatch(r"```\w*\n(.*?)\n?```", text, re.S):
        text = match[1].strip()
    return text
