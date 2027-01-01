"""What the analysis finds in documents, and what the checks say about a text. No database is needed."""

import re
from types import SimpleNamespace

import pytest

from ai.documents.headings import split_marker
from ai.style.check import check_style
from ai.style.derive import Sample, derive
from ai.style.facts import compare_facts
from ai.style.measure import heading_case, measure, short_forms
from ai.style.prompts import brief, masked, split_text, without_wrapping
from ai.style.rules import KINDS, catalogue, clean_value, sentence
from ai.style.terms import Term, check_terms, find_term_uses, relevant_terms, term_key
from ai.style.text import parts_from_blocks, parts_from_text

from .style_samples import INFORMAL, LETTERS, MEETINGS, ODD_LETTER, REPORTS, texts

TEXTS = texts()


def rules_of(names, *more):
    found = [Sample(measure(parts_from_text(text))) for text in [*(TEXTS[name] for name in names), *more]]
    return {rule.kind: rule for rule in derive(found)}


def values(text):
    return measure(parts_from_text(text)).values


def check(text, rules, terms=(), **options):
    return check_style(parts_from_text(text), rules, terms, **options)


def status(text, kind, value, **options):
    return check(text, [(kind, value)], **options).findings[0].status


# ---------------------------------------------------------------- finding rules


def test_letters_have_the_style_of_letters():
    rules = rules_of(LETTERS, ODD_LETTER)
    assert rules["parts"].value == [
        "reference", "date", "addressee", "subject", "salutation", "sign_off", "signatory", "copies",
    ]  # fmt: skip
    assert rules["salutation"].value == ["Dear Sir or Madam,"]
    assert rules["sign_off"].value == ["Yours faithfully,"]
    assert rules["opening"].value == ["I am directed to refer to your letter"]
    expected = {
        "person": "i",
        "voice": "passive",
        "contractions": "avoid",
        "obligation": "shall",
        "numbered_paragraphs": "numbered",
        "dates": "day_month_year",
        "explain_abbreviations": "first_use",
    }
    assert {kind: rules[kind].value for kind in expected} == expected
    assert (rules["person"].support, rules["person"].measured) == (5, 6)
    assert "has been examined in this office" in rules["phrases"].value
    assert rules["abbreviations"].value == [
        "SOP: Standard Operating Procedure",
        "SOR: Statement of Requirements",
    ]
    assert "sections" not in rules and "tables" not in rules
    example = rules["contractions"]
    assert example.examples == []  # nothing can be shown for what is absent
    assert rules["opening"].examples[0].text.startswith("I am directed")


def test_reports_and_minutes_have_their_own_styles():
    report, minutes = rules_of(REPORTS), rules_of(MEETINGS)
    assert report["sections"].value == [
        "Introduction", "Methodology", "Results and analysis", "Conclusion", "Recommendations",
    ]  # fmt: skip
    assert report["conclusion"].value == ["It is concluded that"]
    expected = {
        "person": "impersonal",
        "heading_case": "sentence",
        "heading_numbering": "number",
        "recommendations": "numbered",
        "tables": "used",
        "table_caption": "above",
        "obligation": "should",
    }
    assert {kind: report[kind].value for kind in expected} == expected
    assert minutes["heading_case"].value == "upper" and minutes["heading_numbering"].value == "none"
    assert minutes["dates"].value == "dots" and minutes["lists"].value == "bullets"
    assert "salutation" not in report and "salutation" not in minutes


def test_documents_follow_their_own_style_and_others_do_not():
    for group in (LETTERS, REPORTS, MEETINGS):
        pairs = [(rule.kind, rule.value) for rule in rules_of(group).values()]
        for name in group:
            assert check(TEXTS[name], pairs).score >= 90, name
    letters = [(rule.kind, rule.value) for rule in rules_of(LETTERS).values()]
    assert check(ODD_LETTER, letters).score < 40
    assert check(TEXTS["report-energy"], letters).score < 60


def test_one_author_makes_no_rule():
    texts = [
        "We write it so. We do it so. We like it so.",
        *["It is written so. It is done so. It is so."] * 2,
    ]
    found = rules_of([], *texts)
    assert found["person"].value == "impersonal" and found["person"].support == 2
    # Two against two is no agreement.
    assert "person" not in rules_of([], *texts, "We go there. We stay there. We like it there.")
    assert derive([]) == [] and derive([Sample(measure([]))]) == []


def test_page_headers_ignore_page_numbers():
    samples = [
        Sample(measure(parts_from_text("Some text.")), [f"Meridian | Page {n}"], ["Restricted"])
        for n in range(3)
    ]
    rules = {rule.kind: rule.value for rule in derive(samples)}
    assert rules["page_header"] == ["Meridian | Page 0"] and rules["page_footer"] == ["Restricted"]


@pytest.mark.parametrize(
    ("text", "kind", "value"),
    [
        ("Due on 12.03.2026.", "dates", "dots"),
        ("Due on 12th March 2026.", "dates", "ordinal"),
        ("Due on March 12, 2026.", "dates", "month_day_year"),
        ("Section 12.3.4 and IP 10.0.0.1 apply.", "dates", None),
        ("It costs Rs. 12,50,000.", "digit_groups", "indian"),
        ("It costs $ 1,250,000.", "digit_groups", "western"),
        ("It costs 12,500.", "digit_groups", None),
        ("It costs ₹500.", "currency", "sign"),
        ("The colour of the centre was analysed and organised.", "spelling", "british"),
        ("The color of the center.", "spelling", "american"),
        ("The organization has authorized it.", "spelling", None),
        ("The State Laboratory said so.", "spelling", None),
    ],
)
def test_conventions(text, kind, value):
    assert values(text).get(kind) == value


def test_headings_and_abbreviations():
    assert [heading_case(text) for text in ("SCOPE OF WORK", "Scope of Work", "Scope of work", "Scope")] == [
        "upper", "title", "sentence", None,
    ]  # fmt: skip
    assert short_forms("The SORs and the GPS of Part IV.\nALL CAPITALS HERE") == {"SOR", "GPS"}


def test_plain_text_and_markdown_give_the_same_parts():
    text = (
        "## 1. Scope\n\nThis is **important**\n\n- one item\n- two items\n\n| A | B |\n|---|---|\n| 1 | 2 |"
    )
    parts = [(part.kind, part.marker, part.text) for part in parts_from_text(text)]
    assert parts == [
        ("heading", "1.", "Scope"),
        ("paragraph", "", "This is important"),
        ("list_item", "-", "one item"),
        ("list_item", "-", "two items"),
        ("table", "", ""),
    ]
    assert parts_from_text(text)[-1].header == ["A", "B"]
    wrapped = "This line was broken by a mail program at a fixed width and\ngoes on here.\nShort.\nNext."
    assert [part.text.count("\n") for part in parts_from_text(wrapped)] == [1, 0, 0]


# ---------------------------------------------------------------- checking


def test_check_says_what_is_wrong():
    result = check(
        "Dear Tom,\n\nWe can't come on 3.4.2026. We are busy. We will write.\n\nCheers,",
        [("contractions", "avoid"), ("person", "impersonal"), ("dates", "day_month_year"), ("parts", ["date", "subject"]),
         ("salutation", ["Dear Sir"]), ("currency", "rs"), ("phrases", ["in view of"])],
    )  # fmt: skip
    by_kind = {item.kind: item for item in result.findings}
    assert [item.status for item in result.findings] == ["failed"] * 5 + ["open"] * 2
    assert "can't" in by_kind["contractions"].detail and "12.03.2026" in by_kind["dates"].detail
    assert by_kind["parts"].detail == "Missing: date, subject line"
    assert result.score == 0


def test_a_part_of_a_document_needs_no_salutation():
    assert status("The work is done.", "salutation", ["Dear Sir"]) == "failed"
    assert status("The work is done.", "salutation", ["Dear Sir"], whole=False) == "open"
    assert check("The work is done.", [("salutation", ["Dear Sir"])], whole=False).score is None


def test_sections_must_be_there_in_order():
    text = "# 1 Introduction\nText here.\n# 2 Conclusions\nMore text here."
    assert status(text, "sections", ["Introduction", "Conclusion"]) == "passed"
    assert status(text, "sections", ["Conclusion", "Introduction"]) == "failed"
    assert check(text, [("sections", ["Scope"])]).findings[0].detail == "Missing: “Scope”"


def test_abbreviations_are_explained_and_right():
    rules = [("abbreviations", ["SOR: Statement of Requirements"]), ("explain_abbreviations", "first_use")]
    good = check("The Statement of Requirements (SOR) is ready. Send the SOR today.", rules)
    assert [item.status for item in good.findings] == ["passed", "passed"]
    wrong = check("The Summary of Results (SOR) is ready, and so is the GPS.", rules)
    assert wrong.findings[0].detail == "SOR is Statement of Requirements, not Summary of Results"
    assert wrong.findings[1].detail == "Not explained: GPS"


def test_every_kind_has_a_sentence_and_checks_any_text():
    samples = {
        "range": [5, 10],
        "list": ["date", "subject"],
        "text": "Name the project in the first sentence.",
    }
    for kind in KINDS.values():
        options = list(kind.options) if kind.input == "choice" else [samples[kind.input]]
        for value in options:
            assert clean_value(kind.key, value) == value
            assert "{" not in sentence(kind.key, value)
            for text in ["", "Word", INFORMAL, *TEXTS.values()]:
                check(text, [(kind.key, value)])
    assert len(catalogue()) == len(KINDS)


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        ("dates", "roman"), ("dates", ["dots"]), ("length", [5]), ("length", [9, 2]), ("length", [0, 2]),
        ("length", [True, 2]), ("sections", []), ("sections", "Scope"), ("sections", ["x" * 300]),
        ("parts", ["footer"]), ("custom", " "), ("custom", None), ("nothing", "x"),
    ],
)  # fmt: skip
def test_wrong_values_are_refused(kind, value):
    with pytest.raises(ValueError, match=r"\w"):
        clean_value(kind, value)


# ---------------------------------------------------------------- terms


def test_term_groups_and_spellings():
    uses = find_term_uses(
        "The pump set is old. A pump-set was bought, and two pump sets were sold. The pumpset works. "
        "The regional pumping station is new. The regional pumping station is big."
    )
    assert {label for label in uses if term_key(label) == "pumpset"} == {
        "pump set",
        "pump-set",
        "pump sets",
        "pumpset",
    }
    assert "regional pumping station" in uses and "regional pumping" not in uses
    assert not any("old" in label for label in uses)


def test_approved_terms_are_enforced():
    terms = [
        Term("pump set", "", ("pump-set", "pumping unit")),
        Term("Director", "", ("director",)),
        Term("flow meter", "FM"),
    ]
    found = check_terms("The pump-sets and a pumping unit. The pump set is fine. Ask the director.", terms)
    assert [(item.found, item.use) for item in found] == [
        ("pump-sets", "pump set"), ("pumping unit", "pump set"), ("director", "Director"),
    ]  # fmt: skip
    assert check("The pump-set is old.", [], terms).score == 0
    assert [term.term for term in relevant_terms("An FM and a PUMP SET", terms)] == ["pump set", "flow meter"]
    # What should be avoided can be part of the right term.
    assert check_terms("The main pump set", [Term("main pump set", "", ("pump set",))]) == []


# ---------------------------------------------------------------- facts


def compare(original, text):
    return compare_facts(original, parts_from_text(text), raw=text)


def test_facts_survive_another_wording():
    result = compare(
        INFORMAL,
        "1. Reference is made to your note dated 03.06.2026 on the valve at Hilltop.\n\n"
        "2. The work shall be completed by 15 August 2026 at a cost of not more than Rs. 45,000.00.",
    )
    assert (result.missing, result.added, result.open) == ([], [], [])


def test_lost_and_invented_facts_are_found():
    result = compare(
        "Send 12 pumps and three valves to Hilltop by 5 May 2026. See MWA/ENG/2026/118.",
        "Twelve pumps and 4 valves shall be sent by 6 May 2026. Chief Engineer Ravi Kumar signs on [date].",
    )
    assert result.missing == ["MWA/ENG/2026/118", "5 May 2026"] or set(result.missing) == {
        "MWA/ENG/2026/118",
        "5 May 2026",
    }
    assert "4" in result.added and "6 May 2026" in result.added
    assert any("Ravi Kumar" in item for item in result.added)
    assert result.open == ["[date]"]


def test_numbers_in_tables_count():
    table = "| Zone | Loss |\n|---|---|\n| North | 34 |"
    assert compare("North lost 34 percent.", table).missing == []
    assert compare("North lost 35 percent.", table).added == ["34"]


# ---------------------------------------------------------------- instructions


def test_instructions_follow_the_place_in_the_text():
    rules = [
        ("salutation", ["Dear Sir"]),
        ("sign_off", ["Yours faithfully"]),
        ("dates", "dots"),
        ("page_header", ["X"]),
    ]
    assert brief(rules) == (
        "The style:\n- Address the reader with: “Dear Sir”.\n- Sign off with: “Yours faithfully”.\n- Write dates in figures as day.month.year, with dots."
    )
    assert "Dear" not in brief(rules, first=False) and "faithfully" not in brief(rules, last=False)
    assert brief(rules, whole=False) == "The style:\n- Write dates in figures as day.month.year, with dots."
    assert brief([]) == ""
    assert "never “pump-set”" in brief([], [Term("pump set", "", ("pump-set",))])


def test_examples_lose_their_figures_and_people():
    assert masked("Ref MWA/2026/118 of 3 May 2026") == "Ref [reference number] of [date]"
    shown = masked(texts()["letter-pump-replacement"])
    assert "[addressee]" in shown and "Northern" not in shown and "Chief Engineer" not in shown
    assert "\n2. The proposal" in shown and "2026" not in shown
    report = masked(texts()["report-energy"])
    assert "# 1 Introduction" in report and not re.search(r"\d\d", report)


def test_typed_numbers_and_dates_at_the_start_of_a_line():
    """Word files keep numbers that were typed by hand in the text of the paragraph."""
    rows = [
        f"{n}. The matter of station {n} has been examined in this office, and is approved."
        for n in range(1, 5)
    ]
    blocks = [
        SimpleNamespace(kind="paragraph", text=text, marker="", level=None, position=n)
        for n, text in enumerate(rows)
    ]
    found = parts_from_blocks(blocks)
    assert found[0].marker == "1." and found[0].text.startswith("The matter")
    assert measure(found).values["numbered_paragraphs"] == "numbered"
    short = SimpleNamespace(kind="paragraph", text="1. Repair the valve.", marker="", level=None, position=0)
    assert parts_from_blocks([short])[0].kind == "list_item"
    assert parts_from_text("15 May 2026")[0].text == "15 May 2026"
    assert split_marker("15 May 2026") == ("", "15 May 2026")
    assert split_marker("2 Maintenance 2026")[0] == "2"
    assert compare("It is approved.", "It is approved.\n\n1 January 1999").added == ["1 January 1999"]


def test_placeholders_count_as_parts_of_a_letter():
    draft = (
        texts()["letter-land"]
        .replace("MWA/EST/2026/9", "[reference number]")
        .replace("15 May 2026", "[date]")
    )
    rules = [("parts", ["reference", "date", "addressee"])]
    assert check_style(parts_from_text(draft), rules).score == 100


def test_long_text_is_cut_between_paragraphs():
    paragraphs = [f"Paragraph {n} has some words in it." for n in range(40)]
    pieces = split_text("\n\n".join(paragraphs), 60)
    assert len(pieces) > 3 and "\n\n".join(pieces) == "\n\n".join(paragraphs)
    long = " ".join(f"Sentence {n} is here." for n in range(200))
    assert " ".join(split_text(long, 100)) == long and all(
        piece.endswith(".") for piece in split_text(long, 100)
    )
    assert split_text("x" * 5000, 100) and "".join(split_text("x" * 5000, 100)) == "x" * 5000


def test_wrapping_is_removed():
    assert without_wrapping("<text>\nDear Sir\n</text>") == "Dear Sir"
    assert without_wrapping("```markdown\n# Title\n```") == "# Title"
