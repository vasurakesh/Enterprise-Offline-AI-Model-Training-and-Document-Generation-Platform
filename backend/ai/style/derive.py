"""Derives style rules from the measurements of several documents.

A rule is proposed when most of the documents that say something about it agree. What only one of them does
is its author's habit, not the organization's style.
"""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from statistics import mean
from typing import Any

from ai.retrieval.graph import normalize_title

from .measure import Measurement, heading_key
from .rules import KINDS, MAX_ITEM_LENGTH, ORDER
from .terms import find_term_uses, plain, term_key
from .text import sentences, words

AGREE = 0.6  # share of the documents that must agree
COMMON = 0.5  # share of the documents that must have a section, part or column
PHRASE_SHARE = 0.3
PHRASE_WORDS = range(3, 15)
BEGINNING_WORDS = 8
MAX_PHRASES, MAX_VOCABULARY, MAX_ABBREVIATIONS = 15, 30, 40
PROSE_WORDS = 6000  # of each document, for finding phrases
MAX_SPREAD = 3.5  # a wider range is no rule


@dataclass
class Evidence:
    document: int  # index in the list of measurements
    position: int
    text: str


@dataclass
class Rule:
    kind: str
    value: Any
    support: int  # documents that do this
    measured: int  # documents that say something about it
    examples: list[Evidence] = field(default_factory=list)


@dataclass
class Sample:
    """What is known about one document."""

    measurement: Measurement
    headers: list[str] = field(default_factory=list)
    footers: list[str] = field(default_factory=list)


def _enough(support: int, measured: int, total: int, share: float) -> bool:
    return support >= share * measured and support >= (2 if total >= 3 else 1)


def _examples(samples, kind, fits=lambda value: True, limit=3) -> list[Evidence]:
    """One from each document first, so that they show the habit and not one author."""
    found = []
    for turn in range(2):
        for number, sample in enumerate(samples):
            entries = sample.measurement.examples.get(kind, [])
            if len(entries) > turn and fits(sample.measurement.values.get(kind)):
                found.append(Evidence(number, entries[turn].position, entries[turn].text))
    return found[:limit]


def derive(samples: list[Sample]) -> list[Rule]:
    total = len(samples)
    rules = []
    for key, kind in KINDS.items():
        values = [
            (n, s.measurement.values[key]) for n, s in enumerate(samples) if key in s.measurement.values
        ]
        rule = None
        if kind.input == "choice" and values:
            rule = _choice(samples, key, values, total)
        elif kind.input == "range" and values:
            rule = _range(samples, key, values, total)
        elif key in ("parts", "sections", "table_columns"):
            rule = _sequence(samples, key, values, total)
        elif key in ("salutation", "sign_off"):
            rule = _wordings(samples, key, values, total)
        elif key in ("opening", "closing", "conclusion"):
            rule = _beginnings(samples, key, values, total)
        elif key in ("page_header", "page_footer"):
            texts = [(n, getattr(s, f"{key[5:]}s")) for n, s in enumerate(samples)]
            rule = _running_text(key, [item for item in texts if item[1]], total)
        if rule:
            rules.append(rule)
    rules += _phrases(samples, rules)
    rules += _vocabulary(samples, rules)
    rules += _abbreviations(samples)
    return sorted(rules, key=lambda rule: ORDER[rule.kind])


def _choice(samples, key, values, total) -> Rule | None:
    counts = Counter(value for _, value in values)
    value, support = counts.most_common(1)[0]
    # A table in some documents is no reason to ask for one in each.
    measured = total if key == "tables" else len(values)
    if value not in KINDS[key].options or not _enough(support, measured, total, AGREE):
        return None
    return Rule(key, value, support, measured, _examples(samples, key, lambda found: found == value))


def _range(samples, key, values, total) -> Rule | None:
    numbers = sorted(value for _, value in values)
    if not _enough(len(numbers), len(numbers), total, AGREE):
        return None
    cut = len(numbers) // 10  # leaves out the most unusual tenth at each end
    kept = numbers[cut : len(numbers) - cut]
    low, high = kept[0] * 0.85, kept[-1] * 1.15
    if kept[-1] > MAX_SPREAD * kept[0]:
        return None
    step = 50 if high > 400 else 10 if high > 80 else 1
    value = [max(1, int(low // step * step)), max(1, int(-(-high // step) * step))]
    return Rule(key, value, len(kept), len(numbers), _examples(samples, key))


def _common(entries: list[tuple[int, list[str]]], key_of) -> tuple[dict, dict, dict]:
    """key -> documents, key -> spellings, key -> mean place from 0 to 1."""
    owners, labels, places = defaultdict(set), defaultdict(Counter), defaultdict(list)
    for number, items in entries:
        seen = set()
        for at, item in enumerate(items):
            key = key_of(item)
            if key and key not in seen:
                seen.add(key)
                owners[key].add(number)
                labels[key][item.strip()] += 1
                places[key].append(at / max(1, len(items) - 1))
    return owners, labels, {key: mean(found) for key, found in places.items()}


def _sequence(samples, key, values, total) -> Rule | None:
    """Parts, sections or columns that most documents share, in their usual order."""
    if not values:
        return None
    key_of = heading_key if key != "parts" else str
    owners, labels, places = _common(values, key_of)
    measured = len(values)
    usual = [item for item, found in owners.items() if _enough(len(found), measured, total, COMMON)]
    if len(usual) < (1 if key == "sections" else 2):
        return None
    usual.sort(key=places.get)
    usual = usual[:30]
    support = min(len(owners[item]) for item in usual)
    names = [labels[item].most_common(1)[0][0][:MAX_ITEM_LENGTH] for item in usual]
    return Rule(key, names, support, measured, _examples(samples, key))


def _wordings(samples, key, values, total) -> Rule | None:
    """Salutations and closing words: the usual ones, most frequent first."""
    owners, labels, _ = _common(values, lambda item: normalize_title(item))
    order = sorted(owners, key=lambda item: -len(owners[item]))
    usual = [item for item in order if len(owners[item]) >= max(1, 0.25 * len(values))][:3]
    support = len(set().union(*(owners[item] for item in usual))) if usual else 0
    if not usual or not _enough(support, len(values), total, AGREE):
        return None
    value = [labels[item].most_common(1)[0][0][:MAX_ITEM_LENGTH] for item in usual]
    return Rule(key, value, support, len(values), _examples(samples, key))


def _prefixes(sentence: str) -> list[tuple[str, ...]]:
    found = []
    for word in sentence.split()[:BEGINNING_WORDS]:
        if any(char.isdigit() for char in word):
            break
        found.append(word.strip(',;:“”"()'))
        if word[-1] in ".;:":
            break
    ends = (
        length for length in range(3, len(found) + 1) if found[length - 1].lower() not in ("a", "an", "the")
    )
    return [tuple(found[:length]) for length in ends]


def _beginnings(samples, key, values, total) -> Rule | None:
    """Words with which several documents start the same part."""
    owners, label = defaultdict(set), {}
    for number, (start, *_) in values:
        for prefix in _prefixes(start):
            short = tuple(word.lower() for word in prefix)
            owners[short].add(number)
            label.setdefault(short, " ".join(prefix))
    shared = {key: found for key, found in owners.items() if len(found) >= max(2, 0.25 * len(values))}
    # Of "I am directed" and "I am directed to refer", keep the longer one when as many documents use it.
    usual = [
        item
        for item, found in shared.items()
        if not any(
            other[: len(item)] == item and len(other) > len(item) and len(shared[other]) >= 0.7 * len(found)
            for other in shared
        )
    ]
    usual.sort(key=lambda item: (-len(shared[item]), -len(item)))
    chosen: list[tuple] = []
    for item in usual:
        if not any(item[: len(other)] == other or other[: len(item)] == item for other in chosen):
            chosen.append(item)
    chosen = chosen[:4]
    support = len(set().union(*(shared[item] for item in chosen))) if chosen else 0
    if not chosen or not _enough(support, len(values), total, AGREE):
        return None
    fits = lambda value: value and any(value[0].lower().startswith(label[item].lower()) for item in chosen)  # noqa: E731
    return Rule(key, [label[item] for item in chosen], support, len(values), _examples(samples, key, fits))


def _running_text(key, entries, total) -> Rule | None:
    """Page headers and footers. Page numbers differ from file to file, so digits don't count."""
    if not entries:
        return None
    owners, labels, _ = _common(entries, lambda item: re.sub(r"\d+", "#", normalize_title(item)))
    usual = [item for item, found in owners.items() if _enough(len(found), len(entries), total, COMMON)]
    if not usual or (total >= 3 and len(entries) < 2):
        return None
    value = [labels[item].most_common(1)[0][0][:MAX_ITEM_LENGTH] for item in usual[:5]]
    return Rule(key, value, min(len(owners[item]) for item in usual), len(entries))


# ---------------------------------------------------------------- phrases and terms

_SMALL = frozenset(
    "a an the and or of to in on at by for with from is are was were be as that this it its".split()
)


def _tokens(sentence: str) -> list[str]:
    return [word.strip(',;:“”"()[].!?').lower() for word in sentence.split()]


def _prose(measurement: Measurement) -> list[str]:
    """Sentences of the beginning and the end, where the standard phrases are."""
    found, count = [], 0
    paragraphs = measurement.prose
    half = len(paragraphs) // 2
    alternating = [
        p for pair in zip(paragraphs[:half], reversed(paragraphs[half:]), strict=False) for p in pair
    ]
    alternating += [p for p in paragraphs if len(paragraphs) % 2 and p is paragraphs[half]]
    for paragraph in alternating:
        found += sentences(paragraph)
        count += len(words(paragraph))
        if count > PROSE_WORDS:
            break
    return found


def _phrases(samples, rules) -> list[Rule]:
    texts = [[_tokens(sentence) for sentence in _prose(sample.measurement)] for sample in samples]
    least = max(2, round(PHRASE_SHARE * len(samples)))
    frequent: dict[tuple, set[int]] = {}
    for length in PHRASE_WORDS:
        owners = defaultdict(set)
        for number, lines in enumerate(texts):
            for tokens in lines:
                for at in range(len(tokens) - length + 1):
                    gram = tuple(tokens[at : at + length])
                    # A longer phrase can only be frequent when both shorter ones in it are.
                    if length > PHRASE_WORDS[0] and (gram[1:] not in frequent or gram[:-1] not in frequent):
                        continue
                    if length == PHRASE_WORDS[0] and any(not word or word[0].isdigit() for word in gram):
                        continue
                    owners[gram].add(number)
        found = {gram: where for gram, where in owners.items() if len(where) >= least}
        if not found:
            break
        frequent |= found

    def useful(gram) -> bool:
        return gram[-1] not in _SMALL and sum(word not in _SMALL for word in gram) >= 2

    kept = {gram: where for gram, where in frequent.items() if useful(gram)}
    inside = {
        gram[at : at + length]
        for gram, where in kept.items()
        for length in range(PHRASE_WORDS[0], len(gram))
        for at in range(len(gram) - length + 1)
        if len(where) >= 0.7 * len(frequent.get(gram[at : at + length], where))
    }
    # The same words as in the rule for the beginning would only repeat it.
    known = [
        _tokens(item)
        for rule in rules
        if rule.kind in ("opening", "closing", "conclusion")
        for item in rule.value
    ]
    ranked = sorted(kept, key=lambda gram: (-len(kept[gram]) * (len(gram) + 2), gram))
    result, shown = [], {}
    for gram in ranked:
        if gram in inside:
            continue
        if any(
            len(set(gram) & set(other)) >= 0.7 * min(len(gram), len(other)) for other in [*result, *known]
        ):
            continue
        place = _find(samples, gram)
        # "Lakeside Pumping Station" is a name and not a phrase.
        if place is None or sum(word[:1].isupper() for word in place[1].split()) > len(gram) / 2:
            continue
        result.append(gram)
        shown[gram] = place
        if len(result) == MAX_PHRASES:
            break
    if not result:
        return []
    support = len(set().union(*(kept[gram] for gram in result)))
    examples = [Evidence(number, 0, sentence) for number, _, sentence in list(shown.values())[:3]]
    return [Rule("phrases", [shown[gram][1] for gram in result], support, len(samples), examples)]


def _find(samples, gram) -> tuple[int, str, str] | None:
    """The phrase as it is written: (document, phrase, sentence)."""
    pattern = re.compile(r"(?<!\w)" + r"\W+".join(re.escape(word) for word in gram) + r"(?!\w)", re.I)
    for number, sample in enumerate(samples):
        for paragraph in sample.measurement.prose:
            for sentence in sentences(paragraph):
                if match := pattern.search(sentence):
                    text = match[0]
                    if text.split()[0].endswith(","):
                        text = text.split(maxsplit=1)[
                            1
                        ]  # "above, it is requested": the end of something else
                    if match.start() == 0 and not text.split()[0].isupper():
                        text = text[0].lower() + text[1:]
                    return number, text, sentence[:300]
    return None


def _vocabulary(samples, rules) -> list[Rule]:
    fixed = [rule.value for rule in rules if rule.kind in ("phrases", "opening", "closing", "conclusion")]
    fixed = [term_key(item) for value in fixed for item in value]
    owners, labels, counts = defaultdict(set), defaultdict(Counter), Counter()
    for number, sample in enumerate(samples):
        for label, count in find_term_uses("\n".join(sample.measurement.prose)).items():
            key = term_key(label)
            owners[key].add(number)
            labels[key][label] += count
            counts[key] += count
    least = max(2, round(PHRASE_SHARE * len(samples))) if len(samples) > 1 else 1
    usual = [key for key, found in owners.items() if len(found) >= least and counts[key] >= 2]
    usual.sort(key=lambda key: (-len(owners[key]), -counts[key], key))
    value, used = [], []
    for key in usual:
        # "pumping station" says nothing new next to "Lakeside pumping station".
        if any(key in other or other in key for other in used) or any(key in item for item in fixed):
            continue
        used.append(key)
        value.append(preferred(labels[key]))
        if len(value) == MAX_VOCABULARY:
            break
    if not value:
        return []
    support = len(set().union(*(owners[key] for key in used)))
    return [Rule("vocabulary", value, support, len(samples))]


def preferred(labels: Counter) -> str:
    """The most usual spelling, in the singular when it occurs."""
    forms = Counter()
    for label, count in labels.items():
        forms[plain(label)] += count
    best = forms.most_common(1)[0][0]
    same = [label for label in labels if plain(label) == best]
    return min(same, key=lambda label: (len(label), -labels[label], label))


def _abbreviations(samples) -> list[Rule]:
    owners, labels, _ = _common(
        [(n, s.measurement.values.get("abbreviations", [])) for n, s in enumerate(samples)], str.lower
    )
    if not owners:
        return []
    order = sorted(owners, key=lambda key: (-len(owners[key]), key))[:MAX_ABBREVIATIONS]
    support = len(set().union(*(owners[key] for key in order)))
    value = sorted(labels[key].most_common(1)[0][0][:MAX_ITEM_LENGTH] for key in order)
    return [Rule("abbreviations", value, support, len(samples))]
