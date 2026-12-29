"""Reads real files of every supported type. LibreOffice and Tesseract must be installed."""

import shutil
import zipfile

import docx
import openpyxl
import pymupdf
import pytest

from ai.documents import ocr, runner
from ai.documents.blocks import Block, ExtractionError, Table, clean, section_trails
from ai.documents.classify import classify
from ai.documents.formats import FORMATS, check_file
from ai.documents.metadata import find_date, find_details
from ai.documents.runner import run_extraction

from . import samples

pytestmark = pytest.mark.skipif(
    not shutil.which("soffice") or not shutil.which("tesseract"), reason="needs LibreOffice and Tesseract"
)


@pytest.fixture(scope="session")
def collection(tmp_path_factory):
    return samples.build(tmp_path_factory.mktemp("samples"))


@pytest.fixture
def read(tmp_path):
    def run(path, **options):
        output = tmp_path / f"out-{path.name}"
        output.mkdir()
        steps = []
        content = run_extraction(
            path, check_file(path, path.name), output, report=lambda *step: steps.append(step), **options
        )
        run.output, run.steps = output, steps
        return content

    return run


def outline(content):
    return [(b.level, b.marker, b.text, b.page) for b in content.blocks if b.kind == "heading"]


def tables(content):
    return [b.table for b in content.blocks if b.table]


SOR_OUTLINE = [
    (1, "", "Statement of Requirements", 1),
    (1, "1", "Introduction", 1),
    (1, "2", "Scope", 1),
    (2, "2.1", "Functional requirements", 1),
    (2, "2.2", "Delivery", 1),
    (1, "3", "Quantities", 2),
    (1, "4", "Acceptance criteria", 2),
]


@pytest.mark.parametrize("kind", ["docx", "doc", "odt", "rtf"])
def test_word_formats_keep_numbering_pages_and_tables(collection, read, tmp_path, kind):
    path = collection / "flow-metering-sor.docx"
    if kind != "docx":
        path = samples.convert(path, kind, tmp_path)
    content = read(path)
    assert outline(content) == SOR_OUTLINE
    assert tables(content)[0].header == ["Item", "Site", "Quantity"]
    # A merged label is repeated, so that the second row still says what it is about.
    assert tables(content)[0].rows[1] == ["Flow meter", "Hilltop", "2"]
    assert content.page_count == content.preview_count == 2
    assert (read.output / "pages" / "0002.jpg").read_bytes().startswith(b"\xff\xd8")


def test_letter_details_headers_and_lists(collection, read):
    content = read(collection / "approval-letter.docx")
    assert content.headers == [samples.ORGANIZATION]
    assert content.footers == ["14 Reservoir Road, Lakeside"]
    assert find_details(content.blocks) == {
        "reference": "MWA/ENG/2026/118",
        "document_date": "2026-03-12",
        "subject_line": "Replacement of pump set no. 3 at Lakeside pumping station",
    }
    assert [b.marker for b in content.blocks if b.kind == "list_item"] == ["•", "•"]


def test_word_keeps_text_that_python_docx_skips(read, tmp_path):
    """Tracked insertions, content controls and links are text; tracked deletions are not."""
    document = docx.Document()
    paragraph = document.add_paragraph("Kept")._p
    space = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    from docx.oxml import parse_xml

    paragraph.append(parse_xml(f'<w:ins {space} w:id="1"><w:r><w:t> inserted</w:t></w:r></w:ins>'))
    paragraph.append(parse_xml(f'<w:del {space} w:id="2"><w:r><w:delText> gone</w:delText></w:r></w:del>'))
    paragraph.addnext(
        parse_xml(
            f"<w:sdt {space}><w:sdtContent><w:p><w:r><w:t>In a control</w:t></w:r></w:p></w:sdtContent></w:sdt>"
        )
    )
    document.save(tmp_path / "a.docx")
    assert [b.text for b in read(tmp_path / "a.docx").blocks] == ["Kept inserted", "In a control"]


def test_pdf_structure(collection, read):
    content = read(collection / "network-losses-report.pdf")
    assert outline(content) == [
        (1, "", "Technical Report on Network Losses", 1),
        (2, "1", "Introduction", 1),
        (2, "2", "Methodology", 2),
        (2, "3", "Results and analysis", 3),
        (3, "3.1", "Losses by zone", 3),
        (2, "4", "Conclusion", 4),
    ]
    assert content.headers == [f"{samples.ORGANIZATION} | Restricted"]
    assert content.footers == ["Page 1 of 4"]
    assert not any("Restricted" in b.text or "Page 2" in b.text for b in content.blocks)
    (table,) = tables(content)
    assert (table.header, table.rows) == (
        ["Zone", "Before", "After"],
        [["North", "34", "25"], ["South", "28", "23"]],
    )
    position = next(i for i, b in enumerate(content.blocks) if b.table)
    assert content.blocks[position - 1].text == "Losses by zone"
    assert content.ocr_pages == 0


def test_pdf_columns_and_paragraphs_over_pages(read, tmp_path):
    document = pymupdf.open()
    words = "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu "
    page = document.new_page()
    page.insert_textbox((50, 80, 280, 700), "Left starts. " + words * 3 + "left ends.", fontsize=10)
    page.insert_textbox((310, 80, 540, 700), "Right starts. " + words * 3 + "and goes on", fontsize=10)
    document.new_page().insert_textbox((50, 80, 540, 300), "to the next page. " + words, fontsize=10)
    document.save(tmp_path / "columns.pdf")
    first, second = read(tmp_path / "columns.pdf").blocks
    assert first.text.startswith("Left starts.") and first.text.endswith("left ends.")
    assert "and goes on to the next page." in second.text and second.page == 1


@pytest.mark.parametrize("name", ["stock-memorandum-scan.pdf", "stock-memorandum-photo.png"])
def test_scans_are_recognized(collection, read, name):
    content = read(collection / name)
    text = "\n".join(b.text for b in content.blocks)
    assert "OFFICE MEMORANDUM" in text and "annual stock statements" in text
    assert content.ocr_pages == 1 and content.ocr_confidence > 80
    assert all(b.ocr for b in content.blocks)
    assert find_details(content.blocks)["reference"] == "MWA-ADM-2026-07"


def test_sideways_scan_and_forced_ocr(collection, read, tmp_path):
    document = pymupdf.open(collection / "network-losses-report.pdf")
    picture = document[0].get_pixmap(dpi=200)
    turned = pymupdf.open()
    page = turned.new_page(width=842, height=595)
    page.insert_image(page.rect, stream=picture.tobytes("png"), rotate=90)
    turned.save(tmp_path / "sideways.pdf")
    assert "Introduction" in " ".join(b.text for b in read(tmp_path / "sideways.pdf").blocks)
    assert read(collection / "network-losses-report.pdf", force_ocr=True).ocr_pages == 4


@pytest.mark.parametrize("kind", ["xlsx", "xls", "ods"])
def test_spreadsheets_keep_sheets_headers_and_formulas(collection, read, tmp_path, kind):
    path = collection / "flow-meter-quotations.xlsx"
    if kind != "xlsx":
        path = samples.convert(path, kind, tmp_path)
    content = read(path)
    assert [item[2:] for item in outline(content)] == [("Comparative Statement", 1), ("Remarks", 2)]
    table = tables(content)[0]
    assert table.header == ["Bidder", "Unit price", "Quantity", "Total"]
    assert (table.sheet, table.range) == ("Comparative Statement", "A4:D5")
    assert table.formulas["D4"] == "=B4*C4"
    assert table.rows[0][3] == ("=B4*C4" if kind == "xlsx" else "2463")


def test_long_sheets_repeat_the_header(read, tmp_path):
    book = openpyxl.Workbook()
    book.active.append(["Station", "Flow"])
    book.active["H1"].font = openpyxl.styles.Font(bold=True)  # formatting is not content
    for number in range(250):
        book.active.append([f"S{number}", number])
    book.save(tmp_path / "long.xlsx")
    parts = tables(read(tmp_path / "long.xlsx"))
    assert [part.range for part in parts] == ["A2:B101", "A102:B201", "A202:B251"]
    assert all(part.header == ["Station", "Flow"] for part in parts)


@pytest.mark.parametrize("kind", ["pptx", "ppt", "odp"])
def test_presentations(collection, read, tmp_path, kind):
    path = collection / "losses-briefing.pptx"
    if kind != "pptx":
        path = samples.convert(path, kind, tmp_path)
    content = read(path)
    assert [item[2:] for item in outline(content)] == [("Executive summary", 1), ("Budget", 2)]
    assert "Pressure control works best" in [b.text for b in content.blocks]
    assert any(b.kind == "note" and "pilot" in b.text for b in content.blocks)
    assert content.page_kind == "slide" and content.preview_count == 2


def test_text_formats(collection, read):
    page = read(collection / "notice.html")
    assert not any("alert" in b.text or "Menu" in b.text for b in page.blocks)
    assert [b.text for b in page.blocks if b.kind == "list_item"] == ["Zone North", "Zone South"]
    policy = read(collection / "leave-policy.md")
    assert [(b.marker, b.level, b.text) for b in policy.blocks if b.kind == "list_item"] == [
        ("1.", 1, "Regular staff"),
        ("2.", 1, "Staff on contract"),
        ("•", 2, "after one year"),
    ]
    assert tables(policy)[0].header == ["Type", "Days"]
    note = read(collection / "internal-note.txt")
    assert [item[1:3] for item in outline(note)] == [
        ("", "INTERNAL NOTE"),
        ("1.", "Stock position"),
        ("2.", "Proposal"),
    ]
    assert tables(read(collection / "readings.csv"))[0].header == ["Station", "Date", "Flow"]
    assert tables(read(collection / "assets.json"))[0].rows[1] == ["P2", "75", "false"]
    assert tables(read(collection / "stations.xml"))[0].rows == [["L", "Lakeside"], ["H", "Hilltop"]]


def test_other_encodings(read, tmp_path):
    (tmp_path / "a.txt").write_bytes("Überprüfung der Geräte für die Förderhöhe, geprüft.".encode("cp1252"))
    assert "Geräte" in read(tmp_path / "a.txt").blocks[0].text
    (tmp_path / "b.txt").write_bytes("पानी की आपूर्ति".encode("utf-16"))
    assert read(tmp_path / "b.txt").blocks[0].text == "पानी की आपूर्ति"


# ---------------------------------------------------------------- hostile and broken files


def test_content_must_match_the_name(tmp_path):
    def attempt(name, data):
        path = tmp_path / name
        path.write_bytes(data)
        with pytest.raises(ExtractionError) as caught:
            check_file(path, name)
        return str(caught.value)

    assert "not supported" in attempt("run.exe", b"MZ")
    assert "not a PDF" in attempt("a.pdf", b"<html>")
    assert "not a Plain text" in attempt("a.txt", b"\x7fELF\0\0")
    assert "empty" in attempt("b.txt", b"")
    assert "password-protected" in attempt("a.docx", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1rest")
    assert "damaged" in attempt("b.docx", b"PK\x03\x04rest")
    with zipfile.ZipFile(tmp_path / "c.docx", "w") as archive:
        archive.writestr("xl/workbook.xml", "x")
    assert "not a Word" in attempt("c.docx", (tmp_path / "c.docx").read_bytes())
    with zipfile.ZipFile(tmp_path / "bomb.docx", "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", b"\0" * (120 * 1024**2))
    assert "unreasonable size" in attempt("bomb.docx", (tmp_path / "bomb.docx").read_bytes())


def test_broken_files_fail_with_a_reason(collection, read, tmp_path):
    for name, data in {
        "a.pdf": b"%PDF-1.7 nothing",
        "a.json": b"{oops",
        "deep.json": b"[" * 100_000,
        "a.xml": b"<a><b></a>",
        "bomb.xml": b'<!DOCTYPE a [<!ENTITY x "y"><!ENTITY z "&x;&x;">]><a>&z;</a>',
        "a.png": b"\x89PNG\r\n\x1a\n broken",
    }.items():
        (tmp_path / name).write_bytes(data)
        with pytest.raises(ExtractionError):
            read(tmp_path / name)
    locked = pymupdf.open(collection / "network-losses-report.pdf")
    locked.save(tmp_path / "locked.pdf", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")
    with pytest.raises(ExtractionError, match="password"):
        read(tmp_path / "locked.pdf")


def test_documents_cannot_pull_in_files_from_the_server(read, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET-LINE")
    kind = "application/vnd.oasis.opendocument.text"
    names = " ".join(
        f'xmlns:{name}="urn:oasis:names:tc:opendocument:xmlns:{path}:1.0"'
        for name, path in {"office": "office", "text": "text"}.items()
    )
    body = (
        f'<office:document-content {names} xmlns:xlink="http://www.w3.org/1999/xlink"><office:body><office:text>'
        f'<text:p>Harmless</text:p><text:section text:name="s"><text:section-source xlink:href="{secret.as_uri()}"/>'
        f"</text:section></office:text></office:body></office:document-content>"
    )
    with zipfile.ZipFile(tmp_path / "evil.odt", "w") as archive:
        archive.writestr("mimetype", kind)
        archive.writestr("content.xml", body)
        archive.writestr(
            "META-INF/manifest.xml",
            '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0">'
            f'<manifest:file-entry manifest:full-path="/" manifest:media-type="{kind}"/>'
            '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
            "</manifest:manifest>",
        )
    content = read(tmp_path / "evil.odt")
    assert "Harmless" in content.blocks[0].text
    assert "TOP-SECRET" not in content.model_dump_json()


def test_runner_limits_time_and_hides_secrets(monkeypatch, tmp_path):
    fake = tmp_path / "python"
    monkeypatch.setattr(runner.sys, "executable", str(fake))
    monkeypatch.setenv("SECRET_KEY", "do-not-leak")
    output = tmp_path / "out"
    output.mkdir()
    (tmp_path / "a.txt").write_text("x")

    def run(script, **options):
        fake.write_text(f"#!/bin/sh\n{script}\n")
        fake.chmod(0o755)
        with pytest.raises(ExtractionError) as caught:
            run_extraction(tmp_path / "a.txt", "txt", output, report=lambda *step: None, **options)
        return str(caught.value)

    assert "longer than" in run("sleep 30 & sleep 30", timeout=1)
    assert "could not be read" in run("exit 139")
    run(f"env > {tmp_path}/env.txt")
    assert "do-not-leak" not in (tmp_path / "env.txt").read_text()


# ---------------------------------------------------------------- rules


def test_clean_removes_what_the_database_refuses():
    assert clean("a\0b\ud800 \u200bc\u00a0 d\n\n\n\ne") == "ab c d\n\ne"


def test_section_trails():
    blocks = [Block(kind="heading", text=t, level=n) for t, n in [("A", 1), ("B", 2), ("C", 2), ("D", 1)]]
    blocks.insert(2, Block(kind="paragraph", text="x"))
    assert section_trails(blocks) == [["A"], ["A", "B"], ["A", "B"], ["A", "C"], ["D"]]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Dated 5th Feb, 2026", "2026-02-05"),
        ("on March 3, 2025", "2025-03-03"),
        ("31/12/2025", "2025-12-31"),
        ("2026-02-30", None),
        ("version 1.2.2020", "2020-02-01"),
        ("nothing", None),
    ],
)
def test_find_date(text, expected):
    assert find_date(text) == expected


def test_classify_explains_itself_and_admits_doubt():
    rules = [("letter", ["yours faithfully", "dear sir"]), ("minutes", ["members present", "quorum"])]
    blocks = [Block(kind="paragraph", text="Dear Sir,\nplease note the change. Yours   faithfully")]
    choice = classify(blocks, "a.docx", rules)
    assert (choice.category, choice.evidence) == ("letter", ["yours faithfully", "dear sir"])
    assert classify([Block(kind="paragraph", text="Weather was fine")], "b.docx", rules) is None
    assert classify([Block(kind="paragraph", text="Dear Sir, quorum")], "b.docx", rules) is None


def test_ocr_output_parsing_and_language_check():
    head = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
    page = ocr.parse(
        head + '5\t1\t1\t1\t1\t1\t0\t0\t9\t20\t90\t"Hi\n5\t1\t1\t1\t1\t2\t0\t0\t9\t20\t70\tyou\n'
    )
    assert (page.lines[0].text, page.confidence, page.word_count) == ('"Hi you', 80, 2)
    with pytest.raises(ExtractionError):
        ocr.recognize(None, "eng; rm -rf /")


def test_every_format_has_a_reader():
    assert set(FORMATS) >= {"pdf", "doc", "docx", "txt", "rtf", "odt", "xls", "xlsx", "csv", "ods", "ppt"}
    assert Table(header=["a"], rows=[["b"]]).as_text() == "a\nb"
