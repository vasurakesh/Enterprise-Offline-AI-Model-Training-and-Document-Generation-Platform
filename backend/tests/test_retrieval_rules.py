"""The parts of retrieval that are plain rules: passages, keywords, references, plans and citations."""

from types import SimpleNamespace

import pytest

from ai.retrieval import planner
from ai.retrieval.citations import check_answer
from ai.retrieval.graph import find_codes, find_links, find_names, find_terms
from ai.retrieval.keywords import passage_weights, query_weights, terms
from ai.retrieval.passages import PASSAGE_TOKENS, build_passages, estimate_tokens
from ai.retrieval.prompts import REFUSAL, Source, question_message, recent_history


def blocks(*items):
    """(kind, text, section) with optional extras, in reading order."""
    result = []
    for position, (kind, text, section, *extra) in enumerate(items):
        values = {"marker": "", "page": 1, "table": None} | (extra[0] if extra else {})
        result.append(SimpleNamespace(kind=kind, text=text, section=section, position=position, **values))
    return result


# ---------------------------------------------------------------- passages


def test_passages_keep_section_page_and_context():
    found = build_passages(
        blocks(
            ("heading", "Scope", ["Scope"]),
            ("paragraph", "The system measures flow.", ["Scope"]),
            ("list_item", "Accuracy 0.5 percent", ["Scope"], {"marker": "a)", "page": 2}),
            ("heading", "Delivery", ["Delivery"], {"page": 2}),
            ("paragraph", "Within 90 days.", ["Delivery"], {"page": 2}),
        ),
        title="Flow metering",
        reference="SOR/7/2026",
    )
    assert [(p.text, p.page, p.page_end, p.group) for p in found] == [
        ("The system measures flow.\na) Accuracy 0.5 percent", 1, 2, 0),
        ("Within 90 days.", 2, 2, 1),
    ]
    assert found[0].indexed_text.startswith("Flow metering (SOR/7/2026) › Scope\n")
    assert (found[0].first_block, found[0].last_block) == (1, 2)


def test_long_text_is_cut_at_sentences_and_nothing_is_lost():
    sentences = [
        f"Pump set no. {n} at station {n} was inspected and found to be in order." for n in range(90)
    ]
    found = build_passages(blocks(("paragraph", " ".join(sentences), ["A"])), title="Log")
    assert all(p.tokens <= PASSAGE_TOKENS for p in found) and len(found) > 5
    assert " ".join(p.text for p in found) == " ".join(sentences)
    assert all(p.text.endswith("order.") for p in found)
    assert len({p.group for p in found}) > 1  # a long section becomes several groups
    endless = build_passages(blocks(("paragraph", "x" * 9000, [])), title="Log")
    assert "".join(p.text for p in endless) == "x" * 9000


def test_tables_repeat_their_header_and_keep_the_sentence_before():
    table = {"header": ["Zone", "Loss"], "rows": [[f"Zone {n}", f"{n}.5"] for n in range(120)], "sheet": "Q1"}
    found = build_passages(
        blocks(
            ("paragraph", "Losses by zone in percent:", ["Results"]),
            ("table", "ignored", ["Results"], {"table": table}),
        ),
        title="Report",
    )
    tables = [p for p in found if p.kind == "table"]
    assert len(tables) > 2
    assert all(p.text.startswith("Sheet: Q1\nLosses by zone in percent:\nZone | Loss\n") for p in tables)
    assert sum(p.text.count("\nZone ") - 1 for p in tables) == 120


def test_headings_without_text_are_still_found():
    found = build_passages(
        blocks(
            ("heading", "Budget approved", ["Budget approved"]),
            ("heading", "Plan", ["Plan"]),
            ("heading", "Year one", ["Plan", "Year one"]),
            ("paragraph", "Start.", ["Plan", "Year one"]),
            ("heading", "Questions", ["Questions"]),
        ),
        title="Deck",
    )
    assert [p.text for p in found] == ["Budget approved", "Start.", "Questions"]


def test_passage_limit():
    many = blocks(*[("paragraph", f"Paragraph {n}", [str(n)]) for n in range(50)])
    assert len(build_passages(many, title="x", limit=10)) == 10


# ---------------------------------------------------------------- keywords


def test_keywords_join_word_forms_and_keep_codes():
    assert terms("The pumps were approved")[:2] == terms("approve pump")[::-1]
    assert "#mwaeng2026118" in terms("see MWA/ENG/2026/118.")
    assert "#mwaeng2026118" in terms("mwa-eng-2026-118")
    assert len(terms("पानी की आपूर्ति")) == 3  # vowel signs do not cut words apart
    weights = passage_weights("pump pump valve")
    pump, valve = (next(iter(query_weights(word))) for word in ("pump", "valve"))
    assert weights[pump] > weights[valve] > 0


# ---------------------------------------------------------------- references, terms and names


def test_document_numbers():
    text = (
        "Refer letter No. 12(3)/2020-Fin dated 12/03/2026 and MWA/ENG/2026/118, pages 3-4, 24-hour, "
        "IS-456 and/or file no. 77/2021."
    )
    assert find_codes(text) == ["12(3)/2020-Fin", "MWA/ENG/2026/118", "77/2021"]


@pytest.mark.parametrize(
    ("text", "kind", "target"),
    [
        (
            "This policy supersedes circular HR/POL/2023/4 with effect from May.",
            "supersedes",
            "HR/POL/2023/4",
        ),
        ("This issues in supersession of OM MWA-ADM-2024-01.", "supersedes", "MWA-ADM-2024-01"),
        ("This order is superseded by HR/POL/2026/9.", "superseded_by", "HR/POL/2026/9"),
        ("Corrigendum to TEN/2026/77/A.", "amends", "TEN/2026/77/A"),
        ("With reference to your letter AB/12/2026, the pump is approved.", "references", "AB/12/2026"),
        ("It replaces the Leave Policy of 2019.", "supersedes", "the Leave Policy of 2019."),
    ],
)
def test_links(text, kind, target):
    (link,) = find_links(f"{text} The rest follows.", own_reference="ME/1/2026")
    assert (link.kind, link.text) == (kind, target)


def test_links_ignore_the_own_number_and_what_comes_before_the_cue():
    links = find_links("Ref: ME/1/2026\nWith reference to A/1/2020, this cancels B/2/2021.", "me-1-2026")
    assert [(link.kind, link.text) for link in links] == [
        ("references", "A/1/2020"),
        ("supersedes", "B/2/2021"),
    ]


def test_terms_and_names():
    found = find_terms(
        "The Statement of Requirements (SOR) and detailed project reports (DPRs). See (Annex)."
    )
    assert [(item.label, item.meaning) for item in found] == [
        ("SOR", "Statement of Requirements"),
        ("DPR", "detailed project reports"),
    ]
    names = find_names(
        "OFFICE MEMORANDUM OF THE BOARD\nThe Lakeside Pumping Station and the Chief Engineer met in "
        "March. Later the Lakeside Pumping Station closed."
    )
    assert names == {"Lakeside Pumping Station": 2, "Chief Engineer": 1}


# ---------------------------------------------------------------- plans


@pytest.mark.parametrize(
    ("question", "intent"),
    [
        ("Hello!", "chat"),
        ("Thank you very much.", "chat"),
        ("What is the delivery period?", "lookup"),
        ("Compare the leave policy with the travel policy", "compare"),
        ("Which documents mention Lakeside?", "connections"),
        ("What supersedes HR/POL/2023/4?", "connections"),
        ("Summarize the report", "lookup"),
    ],
)
def test_intents(question, intent):
    assert planner.make_plan(question).intent == intent


def test_plans_split_questions():
    assert planner.classify("Summarize the report", scoped_documents=1) == "summarize"
    plan = planner.make_plan("What is the difference between medical leave and annual leave?")
    assert plan.queries[1:] == ["medical leave", "annual leave"]
    plan = planner.make_plan("Who approved the pump and when must the work be completed?")
    assert plan.queries[1:] == ["Who approved the pump", "when must the work be completed"]
    assert planner.standalone("And when is it due?", "Who approved the pump?").startswith("Who approved")
    assert planner.standalone("What is the annual leave for staff?", "Who?").startswith("What is")
    assert planner.standalone("Thanks!", "Who?") == "Thanks!"


# ---------------------------------------------------------------- prompts and citations

SOURCES = {
    1: "Approval letter\nThe proposal for pump set no. 3 is approved. The work ends before 30 June 2026.",
    2: "Losses report\nLosses fell from 31 percent to 24 percent during the study period.",
}


def test_citations_that_hold():
    check = check_answer(
        "The proposal for pump set no. 3 is approved [1]. Losses fell to 24 percent. [2]", SOURCES
    )
    assert check.status == "supported" and check.cited == [1, 2]
    assert check.text == "The proposal for pump set no. 3 is approved [1]. Losses fell to 24 percent [2]."


def test_invented_sources_are_removed_and_missing_ones_added():
    check = check_answer(
        "Losses fell from 31 percent to 24 percent [7].\n\n- Pump set no. 3 is approved", SOURCES
    )
    assert check.text == "Losses fell from 31 percent to 24 percent [2].\n\n- Pump set no. 3 is approved [1]"
    assert (check.removed, check.added, check.status) == (1, 2, "supported")


def test_wrong_figures_and_unsupported_sentences_are_reported():
    check = check_answer(
        "Losses fell to 12 percent during the study period [2]. The minister warmly praised everyone.",
        SOURCES,
    )
    assert [(issue.kind, issue.detail) for issue in check.issues] == [("number", "12"), ("uncited", "")]
    assert check.status == "partly"
    assert check_answer("Paris is the capital of France.", SOURCES).status == "unsupported"
    assert (
        check_answer("The minister praised the team in Delhi yesterday [1].", SOURCES).issues[0].kind
        == "unsupported"
    )


def test_refusals_and_introductions():
    assert check_answer(f" {REFUSAL} [1]", SOURCES).as_dict()["status"] == "refused"
    check = check_answer("The main points are:\n1. Losses fell from 31 percent to 24 percent.", SOURCES)
    assert check.text == "The main points are:\n1. Losses fell from 31 percent to 24 percent [2]."
    assert not check.issues


def test_prompt_names_each_source():
    text = question_message(
        "Who?", [Source(1, "Letter", "Body", page="Page 2", note="Superseded by X")], "compare"
    )
    assert "[1] Letter | Page 2\n(Superseded by X)\nBody" in text and "Compare point by point" in text


def test_history_keeps_whole_recent_exchanges():
    messages = [
        {"role": r, "content": f"{n} " + "word " * 40} for n in range(4) for r in ("user", "assistant")
    ]
    kept = recent_history(messages, estimate_tokens(messages[0]["content"]) * 5)
    assert [item["content"][0] for item in kept] == ["2", "2", "3", "3"]
