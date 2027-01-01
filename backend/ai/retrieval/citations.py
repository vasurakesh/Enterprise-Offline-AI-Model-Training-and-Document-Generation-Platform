"""Checks an answer against its sources after the model has written it.

Language models, above all small ones, forget citations or make them up. So each sentence is compared with
the sources: unknown numbers are removed, missing ones are added where a source clearly says the same, and
what no source supports is reported. The comparison uses words and numbers. It catches invented figures,
names and sources, but not every wrong conclusion drawn from the right words.
"""

import re
from dataclasses import asdict, dataclass, field

from .keywords import terms
from .passages import SENTENCE_END
from .prompts import REFUSAL

SUPPORTED = 0.5  # share of a sentence's words that its source must contain
ATTRIBUTED = 0.65  # stricter when the platform adds the citation itself

_marker = re.compile(r"\s*\[((?:\d{1,3})(?:\s*[,;]\s*\d{1,3})*)\]")
_sentence = re.compile(SENTENCE_END + r"(?=\s)|(?<=\])(?=\s+[A-Z\u0900-\u097f])|\n")
_number = re.compile(r"\d+(?:[.,]\d+)*")
_list_number = re.compile(r"^\s*(?:\d+[.)]|[-*•])\s+")


@dataclass
class Issue:
    kind: str  # unsupported, number, uncited, or outdated
    sentence: str
    detail: str = ""


@dataclass
class Check:
    text: str
    cited: list[int] = field(default_factory=list)
    refused: bool = False
    removed: int = 0  # markers that pointed to no source
    added: int = 0
    issues: list[Issue] = field(default_factory=list)

    @property
    def status(self) -> str:
        if self.refused:
            return "refused"
        if not self.cited:
            return "unsupported"
        return "partly" if self.issues else "supported"

    def as_dict(self) -> dict:
        data = asdict(self) | {"status": self.status}
        data.pop("text")
        return data


def _numbers(text: str) -> set[str]:
    return {re.sub(r"[.,]0+$", "", value).replace(",", "") for value in _number.findall(text)}


def _coverage(sentence_terms: set[str], source_terms: set[str]) -> float:
    return len(sentence_terms & source_terms) / len(sentence_terms) if sentence_terms else 0.0


def has_words(answer: str) -> bool:
    """Small models sometimes write only the source numbers."""
    return bool(re.search(r"[^\W\d_]|\d", _marker.sub("", answer)))


def check_answer(answer: str, sources: dict[int, str]) -> Check:
    """`sources` maps each number to everything the model was shown for it."""
    check = Check(text=answer.strip())
    plain = _marker.sub("", answer).strip()
    if REFUSAL.rstrip(".").lower() in plain.lower() and len(plain) < len(REFUSAL) + 40:
        check.text, check.refused = REFUSAL, True
        return check
    source_terms = {number: set(terms(text)) for number, text in sources.items()}
    source_numbers = {number: _numbers(text) for number, text in sources.items()}

    def handle(sentence: str) -> str:
        cited = []
        for match in _marker.finditer(sentence):
            for value in re.findall(r"\d+", match[1]):
                if int(value) in sources:
                    cited.append(int(value))
                else:
                    check.removed += 1
        cited = list(dict.fromkeys(cited))
        bare = _marker.sub("", sentence).rstrip()
        words = set(terms(_list_number.sub("", bare)))
        numbers = _numbers(_list_number.sub("", bare))
        # Headings, introductions such as "The main points are:", and fragments state nothing to check.
        states_something = len(words) >= 3 and not bare.endswith(":") and not bare.lstrip().startswith("#")
        if not states_something and not cited:
            return bare
        if not cited:
            best = max(source_terms, key=lambda n: _coverage(words, source_terms[n]), default=None)
            if (
                best is not None
                and _coverage(words, source_terms[best]) >= ATTRIBUTED
                and numbers <= source_numbers[best]
            ):
                cited = [best]
                check.added += 1
            else:
                check.issues.append(Issue("uncited", bare.strip()))
                return bare
        else:
            seen = set().union(*(source_numbers[number] for number in cited))
            known = set().union(*(source_terms[number] for number in cited))
            if missing := sorted(numbers - seen):
                check.issues.append(Issue("number", bare.strip(), ", ".join(missing)))
            elif words and _coverage(words, known) < SUPPORTED:
                check.issues.append(Issue("unsupported", bare.strip()))
        check.cited += [number for number in cited if number not in check.cited]
        marks = "".join(f"[{number}]" for number in cited)
        ending = re.search(r"[.!?।]$", bare)
        return f"{bare[:-1]} {marks}{ending[0]}" if ending else f"{bare} {marks}"

    pieces, position = [], 0
    for match in _sentence.finditer(check.text):
        pieces.append((check.text[position : match.start()], match[0]))
        position = match.end()
    pieces.append((check.text[position:], ""))
    # "It is approved. [1]": a marker behind the full stop belongs to the sentence before it.
    joined: list[list[str]] = []
    for text, separator in pieces:
        leading = re.match(rf"(?:{_marker.pattern})+", text)
        if leading and joined and "\n" not in joined[-1][1]:
            joined[-1][0] += leading[0]
            text = text[leading.end() :]
            if not text:
                joined[-1][1] += separator
                continue
        joined.append([text, separator])
    check.text = "".join(
        (text[: len(text) - len(text.lstrip())] + handle(text.lstrip()) if text.strip() else text) + separator
        for text, separator in joined
    ).strip()
    check.cited.sort()
    return check
