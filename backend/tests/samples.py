"""Creates the sample document collection. The tests use it, and so can a new installation:

    uv run python -m tests.samples ../samples

The organization and everything in the documents is invented.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import docx
import openpyxl
import pptx
import pymupdf
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches

ORGANIZATION = "Meridian Water Authority"
LONG = (
    "The pumping station at Lakeside supplies treated water to the northern districts and has been in "
    "continuous service since its commissioning. "
)


def letter(path: Path):
    document = docx.Document()
    document.sections[0].header.paragraphs[0].text = ORGANIZATION
    document.sections[0].footer.paragraphs[0].text = "14 Reservoir Road, Lakeside"
    document.add_paragraph("Ref. No: MWA/ENG/2026/118")
    document.add_paragraph("Date: 12 March 2026")
    document.add_paragraph("To,\nThe Regional Manager,\nNorthern District")
    document.add_paragraph("Subject: Replacement of pump set no. 3 at Lakeside pumping station")
    document.add_paragraph("Dear Sir or Madam,")
    document.add_paragraph(
        "1. I am directed to refer to your letter dated 2 March 2026 on the subject cited above."
    )
    document.add_paragraph(
        "2. The proposal has been examined and is approved, subject to the conditions below."
    )
    for item in ("The work is completed before 30 June 2026.", "The old pump set is returned to stores."):
        document.add_paragraph(item, style="List Bullet")
    document.add_paragraph("Yours faithfully,\nChief Engineer")
    document.save(path)


def _number_headings(document):
    """Gives the heading styles automatic numbers: 1, 1.1, 1.1.1."""
    numbering = document.part.numbering_part.element
    abstract = OxmlElement("w:abstractNum")
    abstract.set(qn("w:abstractNumId"), "90")
    for level in range(3):
        node = OxmlElement("w:lvl")
        node.set(qn("w:ilvl"), str(level))
        pattern = ".".join(f"%{n + 1}" for n in range(level + 1))
        for tag, value in (("w:start", "1"), ("w:numFmt", "decimal"), ("w:lvlText", pattern)):
            child = OxmlElement(tag)
            child.set(qn("w:val"), value)
            node.append(child)
        abstract.append(node)
    numbering.insert(0, abstract)
    number = OxmlElement("w:num")
    number.set(qn("w:numId"), "90")
    reference = OxmlElement("w:abstractNumId")
    reference.set(qn("w:val"), "90")
    number.append(reference)
    numbering.append(number)
    for level in range(3):
        settings = document.styles[f"Heading {level + 1}"].element.get_or_add_pPr()
        properties = OxmlElement("w:numPr")
        for tag, value in (("w:ilvl", str(level)), ("w:numId", "90")):
            child = OxmlElement(tag)
            child.set(qn("w:val"), value)
            properties.append(child)
        settings.insert(0, properties)


def requirements(path: Path):
    document = docx.Document()
    _number_headings(document)
    document.core_properties.title = "Statement of Requirements: Flow Metering"
    document.core_properties.author = "Planning Cell"
    document.add_paragraph("Statement of Requirements", style="Title")
    document.add_heading("Introduction", 1)
    document.add_paragraph(LONG * 6)
    document.add_heading("Scope", 1)
    document.add_heading("Functional requirements", 2)
    document.add_paragraph("The system shall measure flow with an error below 0.5 percent.")
    document.add_heading("Delivery", 2)
    document.add_paragraph(LONG * 12)
    document.add_page_break()
    document.add_heading("Quantities", 1)
    table = document.add_table(rows=4, cols=3, style="Table Grid")
    rows = [
        ("Item", "Site", "Quantity"),
        ("Flow meter", "Lakeside", "4"),
        ("", "Hilltop", "2"),
        ("Data logger", "Lakeside", "1"),
    ]
    for row, values in zip(table.rows, rows, strict=True):
        for cell, value in zip(row.cells, values, strict=True):
            cell.text = value
    table.cell(1, 0).merge(table.cell(2, 0))
    document.add_heading("Acceptance criteria", 1)
    document.add_paragraph("Each meter is tested for 72 hours before acceptance.")
    document.save(path)


def minutes(path: Path):
    document = docx.Document()
    document.add_heading("Minutes of the Meeting", 0)
    document.add_paragraph(
        "Minutes of the meeting on leak detection held on 5 February 2026 in the conference room."
    )
    document.add_heading("Members present", 1)
    for name in ("Chief Engineer (Chair)", "Manager, Operations", "Manager, Finance"):
        document.add_paragraph(name, style="List Number")
    document.add_heading("Points discussed", 1)
    document.add_paragraph(
        "The quorum was present. The action taken report of the previous meeting was accepted."
    )
    document.add_heading("Decisions", 1)
    document.add_paragraph("Acoustic loggers will be tried in two districts. Action by: Manager, Operations.")
    document.save(path)


def report(path: Path):
    """A PDF with repeated headers and footers, headings by size, a ruled table and two columns."""
    document = pymupdf.open()
    document.set_metadata({"title": "Technical Report on Network Losses", "author": "Network Cell"})
    sections = [
        (
            "1 Introduction",
            "This technical report presents the findings of a study of losses in the distribution network.",
        ),
        ("2 Methodology", "Night flows were recorded in eleven zones and compared with the billed volume."),
        ("3 Results and analysis", "Losses fell from 31 percent to 24 percent during the study period."),
        ("4 Conclusion", "The analysis shows that pressure control is the most effective single measure."),
    ]
    for number, (title, text) in enumerate(sections, 1):
        page = document.new_page()
        page.insert_text((72, 40), f"{ORGANIZATION}  |  Restricted", fontsize=8)
        page.insert_text((270, 810), f"Page {number} of 4", fontsize=8)
        top = 90
        if number == 1:
            page.insert_text((72, top), "Technical Report on Network Losses", fontsize=22, fontname="hebo")
            top += 45
        page.insert_text((72, top), title, fontsize=15, fontname="hebo")
        page.insert_textbox((72, top + 15, 520, top + 160), f"{text} {LONG * 3}", fontsize=11)
        if number == 3:
            page.insert_text((72, 300), "3.1 Losses by zone", fontsize=12.5, fontname="hebo")
            rows = [("Zone", "Before", "After"), ("North", "34", "25"), ("South", "28", "23")]
            for r in range(4):
                page.draw_line((72, 320 + r * 24), (372, 320 + r * 24))
            for c in range(4):
                page.draw_line((72 + c * 100, 320), (72 + c * 100, 392))
            for r, row in enumerate(rows):
                for c, cell in enumerate(row):
                    page.insert_text((80 + c * 100, 336 + r * 24), cell, fontsize=10)
    document.save(path)


MEMO = [
    ("OFFICE MEMORANDUM", 20),
    ("File No: MWA-ADM-2026-07", 13),
    ("Dated 9 January 2026", 13),
    ("The undersigned is directed to say that all field offices must submit", 13),
    ("their annual stock statements before the end of February.", 13),
    ("This issues with the approval of the competent authority.", 13),
]


def scan(path: Path):
    """A page that is only a picture, as a scanner makes it. PDF or PNG by file name."""
    source = pymupdf.open()
    page = source.new_page()
    top = 100
    for text, size in MEMO:
        page.insert_text((80, top), text, fontsize=size)
        top += 45 if size > 13 or text.startswith(("Dated", "their")) else 24
    picture = page.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
    if path.suffix != ".pdf":
        picture.save(path)
        return
    result = pymupdf.open()
    result.new_page().insert_image(page.rect, stream=picture.tobytes("png"))
    result.save(path)


def comparison(path: Path):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Comparative Statement"
    sheet.append(["Comparative statement of quotations for flow meters"])
    sheet.append([])
    sheet.append(["Bidder", "Unit price", "Quantity", "Total"])
    for row, (bidder, price) in enumerate([("Alder Instruments", 410.5), ("Birch Controls", 389.0)], 4):
        sheet.append([bidder, price, 6, f"=B{row}*C{row}"])
    notes = book.create_sheet("Remarks")
    notes.append(["Bidder", "Remark"])
    notes.append(["Birch Controls", "Lowest bidder (L1), technically compliant"])
    book.save(path)


def briefing(path: Path):
    deck = pptx.Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[1])
    slide.shapes.title.text = "Executive summary"
    body = slide.placeholders[1].text_frame
    body.text = "Losses are down by seven points"
    body.add_paragraph().text = "Pressure control works best"
    slide.notes_slide.notes_text_frame.text = "Mention the pilot in the south zone."
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = "Budget"
    table = slide.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(5), Inches(1)).table
    for index, value in enumerate(("Year", "Amount", "2026", "1.2 million")):
        table.cell(index // 2, index % 2).text = value
    deck.save(path)


TEXTS = {
    "internal-note.txt": (
        "INTERNAL NOTE\n\nFrom: Stores Section\nThis note is put up for kind perusal and orders.\n\n"
        "1. Stock position\nThe stock of repair clamps is below the minimum level.\n\n"
        "2. Proposal\n- Order 200 clamps\n- Review the minimum level\n\nSubmitted for approval please.\n"
    ),
    "leave-policy.md": (
        "# Leave Policy\n\nThis policy applies to all staff.\n\n## Eligibility\n\n1. Regular staff\n2. Staff on "
        "contract\n   - after one year\n\n## Entitlement\n\n| Type | Days |\n|---|---|\n| Annual | 30 |\n| Medical | 12 |\n"
    ),
    "travel-policy-2023.txt": (
        "TRAVEL POLICY\n\nRef: HR/POL/2023/4\n\n1. Daily allowance\nThe daily allowance for official travel is 800 "
        "rupees.\n\n2. Mode of travel\nStaff travel by rail. Air travel needs the approval of the Director.\n"
    ),
    "travel-policy-2026.txt": (
        "TRAVEL POLICY\n\nRef: HR/POL/2026/9\n\nThis policy supersedes HR/POL/2023/4 with effect from 1 April 2026.\n\n"
        "1. Daily allowance\nThe daily allowance for official travel is 1200 rupees.\n\n2. Mode of travel\nStaff may "
        "travel by air when the journey by rail takes longer than eight hours.\n"
    ),
    "lakeside-progress-note.txt": (
        "INTERNAL NOTE\n\nSubject: Progress at the Lakeside Pumping Station\n\nThis refers to letter MWA/ENG/2026/118. The "
        "new pump set has arrived at the Lakeside Pumping Station. The Statement of Requirements (SOR) for flow "
        "meters was sent to the bidders.\n\nThe work is delayed by three weeks because the foundation has cracks. The "
        "contractor repairs the foundation at their own cost.\n"
    ),
    "notice.html": (
        "<html><head><title>Water supply notice</title><script>alert(1)</script></head><body><nav>Menu</nav>"
        "<h1>Water supply notice</h1><p>Supply stops on <b>4 May 2026</b> from 10:00 to 14:00.</p><ul><li>Zone "
        "North</li><li>Zone South</li></ul><table><tr><th>Zone</th><th>Tanker</th></tr><tr><td>North</td><td>3</td>"
        "</tr></table></body></html>"
    ),
    "readings.csv": "Station;Date;Flow\nLakeside;2026-01-01;412.5\nHilltop;2026-01-01;198.0\n",
    "assets.json": json.dumps(
        {
            "register": "Assets 2026",
            "pumps": [
                {"id": "P1", "power_kw": 55, "active": True},
                {"id": "P2", "power_kw": 75, "active": False},
            ],
        }
    ),
    "stations.xml": "<stations><station code='L'><name>Lakeside</name></station><station code='H'><name>Hilltop</name></station></stations>",
}

FILES = {
    "approval-letter.docx": letter,
    "flow-metering-sor.docx": requirements,
    "leak-detection-minutes.docx": minutes,
    "network-losses-report.pdf": report,
    "stock-memorandum-scan.pdf": scan,
    "stock-memorandum-photo.png": scan,
    "flow-meter-quotations.xlsx": comparison,
    "losses-briefing.pptx": briefing,
}


def build(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name, create in FILES.items():
        create(folder / name)
    for name, text in TEXTS.items():
        (folder / name).write_text(text, encoding="utf-8")
    return folder


def convert(source: Path, target: str, folder: Path) -> Path:
    """Saves a sample in an older or open format with LibreOffice."""
    with tempfile.TemporaryDirectory() as profile:
        subprocess.run(
            ["soffice", f"-env:UserInstallation=file://{profile}", "--headless", "--convert-to", target, "--outdir", str(folder), str(source)],
            check=True, capture_output=True, timeout=120,
        )  # fmt: skip
    return folder / f"{source.stem}.{target}"


if __name__ == "__main__":
    print(build(Path(sys.argv[1])))
