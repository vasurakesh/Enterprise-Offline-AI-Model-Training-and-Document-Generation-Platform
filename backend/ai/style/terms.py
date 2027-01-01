"""Finds the terms an organization uses: groups of words that are repeated, such as "pump set".

There is no grammar behind it, only a list of words that end a term. Names of things come out well, and some
odd groups do too. That is why terms are suggestions, and a person decides.
"""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from ai.retrieval.keywords import STOPWORDS

MAX_WORDS = 4
MAX_PER_DOCUMENT = 200
_clause = re.compile(r"[.,;:!?()\[\]{}\"“”|•/\n\t।]+|\s[-–—]+\s")
_token = re.compile(r"[^\W\d_]+(?:[-'’][^\W\d_]+)*")
_participle = re.compile(r"\w\w[^e\W]ed$")
# Words that are never part of a term: grammar, common verbs, and words that only qualify.
_BREAKS = STOPWORDS | frozenset(
    """about above accordingly according across after again against all along already also although always am among
    another any anybody anyone anything around away back because become becomes before behind being below beside
    besides between beyond both but came cannot come comes day days done down during each either else enough etc
    even ever every everyone everything except far few following further get gets give given gives go goes going got
    had having he hence her here hereby herein herewith him himself his however if indeed instead itself just keep
    kept kindly last later least less let like likewise made make makes making many may maybe might month months more
    moreover most much must near need needed needs neither never next no nobody none nor not nothing now off often
    once one only onto other others otherwise ought ours out outside over own per perhaps please put puts quite
    rather really regarding said same see seen self send sent several shall she since so some somebody something
    soon still such take taken takes taking tell than thank thanking thanks their them themselves thereby therefore
    thereof though through throughout thus till together too took toward towards two three four five six seven eight
    nine ten under unless until up upon us use used uses using very via want well went whenever where whereas
    wherever whether while whom whose why within without works year years yes yet yours able available based
    certain due different first second third good great high higher highest important long low lower main
    necessary new old possible present previous recent required respective shown similar small large sufficient
    suitable total various whole carried carry carries found find finds include included includes including
    provide provided provides providing received receive receives request requested require requires say says state
    stated states submit submitted approve approved approves complete completed completes consider considered
    decided decide directed refer referred refers remain remains replace replaced start started supply supplied
    presents covers describes shows contains explains noted ended earlier concluded
    dear sir madam sincerely faithfully truly mr mrs ms dr shri smt
    january february march april june july august september october november december
    monday tuesday wednesday thursday friday saturday sunday""".split()
)


def _singular(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    return (
        word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")) else word
    )


def term_key(label: str) -> str:
    """The same for "pump set", "pump-set", "Pumpset" and "pump sets"."""
    found = _token.findall(label.lower())
    return "".join([*found[:-1], _singular(found[-1])]).replace("-", "").replace("’", "'") if found else ""


def plain(label: str) -> str:
    """Without capitals and plural. Labels that are equal in this form are written the same way."""
    head, space, last = label.lower().rpartition(" ")
    return head + space + _singular(last)


def find_term_uses(text: str) -> Counter:
    """How often each group of two to four words, and each hyphenated word, occurs in this spelling."""
    found: Counter = Counter()
    singles: Counter = Counter()

    def finish(run: list[str], starts: bool):
        if starts and run and run[0][1:].islower() and (len(run) == 1 or run[1][0].islower()):
            run = [run[0].lower(), *run[1:]]  # a capital only because the sentence starts here
        for length in range(2, MAX_WORDS + 1):
            for at in range(len(run) - length + 1):
                if _participle.search(run[at + length - 1]):
                    continue  # "readings checked" is half a sentence, "treated water" is a term
                found[" ".join(run[at : at + length])] += 1
        for word in run:
            (found if "-" in word else singles)[word] += 1

    for clause in _clause.split(text):
        letters = [char for char in clause if char.isalpha()]
        shouting = len(letters) > 6 and all(char.isupper() for char in letters)
        run, starts = [], True
        end = 0
        for match in _token.finditer(clause):
            word = match[0].lower() if shouting else match[0]
            # Anything but a space between two words, such as a number, ends the group.
            joined = clause[end : match.start()].strip() == ""
            end = match.end()
            if run and not joined:
                finish(run, starts)
                run, starts = [], False
            if word.lower() in _BREAKS or len(word) < 2 or word.lower().endswith("ly"):
                finish(run, starts)
                run, starts = [], False
            else:
                run.append(word)
        finish(run, starts)
    # "pumpset" is only worth noting because "pump set" occurs too.
    keys = {term_key(label) for label in found}
    for word, count in singles.items():
        if term_key(word) in keys:
            found[word] += count
    return _without_fragments(found)


def _without_fragments(found: Counter) -> Counter:
    """Drops "pressure control" parts that never occur outside a longer group: "regional pumping" of
    "regional pumping station"."""
    longer: dict[str, int] = defaultdict(int)
    for label, count in found.items():
        tokens = label.split(" ")
        for length in range(2, len(tokens)):
            for at in range(len(tokens) - length + 1):
                inner = " ".join(tokens[at : at + length])
                longer[inner] = max(longer[inner], count)
    kept = {
        label: count
        for label, count in found.items()
        if len(label) <= 80 and (count > longer.get(label, 0)) and (count > 1 or len(label.split(" ")) <= 3)
    }
    return Counter(dict(Counter(kept).most_common(MAX_PER_DOCUMENT)))


# ---------------------------------------------------------------- the approved list


@dataclass(frozen=True)
class Term:
    """An approved term. `avoid` holds spellings and words that should not be used for it."""

    term: str
    abbreviation: str = ""
    avoid: tuple[str, ...] = field(default=())


@dataclass
class TermIssue:
    found: str
    use: str
    count: int


def _pattern(label: str, *, exact: bool) -> re.Pattern:
    inner = r"\s+".join(re.escape(word) for word in label.split())
    return re.compile(rf"(?<![\w-]){inner}(?:e?s)?(?![\w-])", 0 if exact else re.I)


def check_terms(text: str, terms: list[Term]) -> list[TermIssue]:
    """Where the text uses a word that the approved list replaces."""
    issues = []
    for term in terms:
        rest = _pattern(term.term, exact=True).sub(" \0 ", text)  # "set" may be part of the right "pump set"
        for label in term.avoid:
            # When only the capitals differ, they are the point.
            exact = label.lower() == term.term.lower()
            if hits := _pattern(label, exact=exact).findall(rest):
                issues.append(TermIssue(" ".join(hits[0].split()), term.term, len(hits)))
    return issues


def relevant_terms(text: str, terms: list[Term], limit=30) -> list[Term]:
    """The approved terms that have to do with this text, for the instructions to a language model."""
    chosen = []
    for term in terms:
        labels = [(term.term, False), *((item, False) for item in term.avoid)]
        if term.abbreviation:
            labels.append((term.abbreviation, True))
        if any(_pattern(label, exact=exact).search(text) for label, exact in labels):
            chosen.append(term)
    return chosen[:limit]
