"""Decides how a question is answered: which kind of retrieval it needs, and which searches to run.

The rules read English. Questions in other languages are treated as an ordinary lookup, which works the
same way. In a thorough search, a language model adds other wordings (see `prompts.VARIANTS`).
"""

import re
from dataclasses import dataclass, field

CHAT, LOOKUP, COMPARE, SUMMARIZE, CONNECTIONS = "chat", "lookup", "compare", "summarize", "connections"
MAX_QUERIES = 4

_greeting = re.compile(
    r"^\W*(?:hi|hello|hey|namaste|good (?:morning|afternoon|evening)|thanks?"
    r"|thank you(?: very much| so much)?|ok(?:ay)?|great|bye|who are you|what can you do)"
    r"(?:\s+(?:there|all|sir|madam))?\W*$",
    re.IGNORECASE,
)
_compare = re.compile(
    r"\b(?:compare|contrast|comparison|differences?\s+between|differ(?:s|ent)?\s+from|versus|vs\.?)\b", re.I
)
_pair = re.compile(
    r"\b(?:compare|contrast|(?:comparison|differences?)\s+(?:between|of))\s+(?P<a>.+?)\s+(?:and|with|to|versus|vs\.?)\s+"
    r"(?P<b>[^?.]+)",
    re.I,
)
_summarize = re.compile(r"\b(?:summari[sz]e|summary|overview|outline|key points|main points|gist)\b", re.I)
_connections = re.compile(
    r"\b(?:related\s+(?:to|documents?|reports?|letters?|files?)|relat(?:es|ionships?)|connect(?:ed|ions?)|linked\s+to"
    r"|which\s+(?:\w+\s+)?(?:documents?|reports?|letters?|files?|orders?|circulars?)|(?:all|other|every)\s+(?:the\s+)?"
    r"(?:documents?|reports?|letters?|correspondence|files?)|supersed\w*|replaced\s+by|replaces|everything\s+(?:about|on)"
    r"|refer(?:s|red)?\s+to|history\s+of)\b",
    re.I,
)
_question_start = (
    r"(?:what|who|whom|when|where|why|how|which|is|are|was|were|does|do|did|can|should|must|will)"
)
_split = re.compile(rf"\?\s+|;\s+|,?\s+and\s+(?={_question_start}\b)", re.I)
_dependent = re.compile(
    r"^(?:and|but|so|then|also|what about|how about|why|explain|more|elaborate|continue)\b"
    r"|\b(?:it|its|they|them|their|this|that|these|those|he|she|him|her|his)\b"
    r"|\b(?:the same|above|previous|former|latter)\b",
    re.I,
)


@dataclass
class Plan:
    intent: str
    # The first search is the question itself. Passages are judged against the search that found them.
    queries: list[str] = field(default_factory=list)


def classify(question: str, *, scoped_documents: int = 0) -> str:
    if _greeting.match(question):
        return CHAT
    if _compare.search(question):
        return COMPARE
    # Without a chosen document there is nothing to read from start to end, so search instead.
    if _summarize.search(question) and scoped_documents:
        return SUMMARIZE
    if _connections.search(question):
        return CONNECTIONS
    return LOOKUP


def make_plan(question: str, *, scoped_documents: int = 0) -> Plan:
    question = " ".join(question.split())
    intent = classify(question, scoped_documents=scoped_documents)
    queries = [question]
    if intent == COMPARE and (pair := _pair.search(question)):
        queries += [pair["a"], pair["b"]]
    else:
        parts = [part.strip(" ?.") for part in _split.split(question)]
        parts = [part for part in parts if len(part.split()) >= 3]
        if len(parts) > 1:
            queries += parts
    return Plan(intent, list(dict.fromkeys(queries))[:MAX_QUERIES])


def standalone(question: str, previous: str | None) -> str:
    """Adds the previous question to a follow-up that makes no sense alone: "And when is it due?"."""
    if not previous or _greeting.match(question):
        return question
    if len(question.split()) <= 3 or _dependent.search(question):
        return f"{previous.strip()} {question.strip()}"
    return question
