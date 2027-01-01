"""Documents of one organization in three kinds, for the writing-style tests and for a new installation:

    uv run python -m tests.style_samples ../samples/style

Each kind has its own style, and one letter does not follow it. Everything in them is invented.
A line starts with "#" for a heading, "-" or "1." for a list, and "|" for a table.
"""

import sys
from pathlib import Path

LETTER = """Ref. No: MWA/{number}
Date: {date}
To,
{to}
Subject: {subject}
Dear Sir or Madam,
1. I am directed to refer to your letter dated {theirs} on the subject cited above.
{body}
{last}. In view of the above, it is requested that {request}.
Yours faithfully,
{who}
Copy to: {copy}"""

LETTERS = {
    "letter-pump-replacement": dict(
        number="ENG/2026/118", date="12 March 2026", to="The Regional Manager, Northern District", theirs="2 March 2026",
        subject="Replacement of pump set at Lakeside pumping station",
        body="2. The proposal has been examined in this office and is approved by the competent authority. The pump set shall be installed before 30 June 2026.\n3. The old pump set shall be returned to the central store. A certificate of completion shall be submitted within seven days of the work.",
        last=4, request="necessary action may kindly be taken at the earliest", who="Chief Engineer", copy="The Accounts Section",
    ),
    "letter-flow-meters": dict(
        number="ENG/2026/131", date="2 April 2026", to="The Regional Manager, Southern District", theirs="20 March 2026",
        subject="Supply of flow meters",
        body="2. The requirement of six flow meters has been examined in this office. The Statement of Requirements (SOR) has been prepared and is enclosed for kind perusal.\n3. The flow meters shall be tested for 72 hours before acceptance. The test report shall be sent to this office without delay.",
        last=4, request="necessary action may kindly be taken at the earliest", who="Chief Engineer", copy="The Central Store",
    ),
    "letter-water-quality": dict(
        number="LAB/2026/17", date="21 April 2026", to="The Director, State Laboratory", theirs="9 April 2026",
        subject="Testing of water samples",
        body="2. The results of the water samples have been examined in this office and were found to be in order. The samples were collected from eleven stations.\n3. The next set of samples shall be collected in July 2026. The Standard Operating Procedure (SOP) shall be followed at every station.",
        last=4, request="the test report may kindly be furnished to this office", who="Chief Chemist", copy="The Chief Engineer",
    ),
    "letter-training": dict(
        number="ADM/2026/52", date="4 May 2026", to="The Principal, Institute of Water Management", theirs="18 April 2026",
        subject="Nomination of officers for training",
        body="2. The proposal has been examined in this office and four officers have been nominated by the competent authority. The list of officers is enclosed for kind perusal.\n3. The officers shall report to the institute on 1 June 2026. The cost of travel shall be borne by this organization.",
        last=4, request="necessary arrangements may kindly be made at the earliest", who="Administrative Officer", copy="The Accounts Section",
    ),
    "letter-land": dict(
        number="EST/2026/9", date="15 May 2026", to="The District Collector", theirs="30 April 2026",
        subject="Transfer of land for the new pumping station",
        body="2. The matter has been examined in this office. The land measuring two hectares has been surveyed and was found to be suitable for the pumping station.\n3. The boundary wall shall be built by this organization. The cost has been approved by the competent authority.",
        last=4, request="the transfer of land may kindly be completed at the earliest", who="Estate Officer", copy="The Chief Engineer",
    ),
}  # fmt: skip

ODD_LETTER = """March 3rd, 2026
Hi Tom,
Thanks for your note! We're happy to help, and we'll send someone over next week to look at the leaking valve. Don't worry about the paperwork.
We think it won't take long. Our team can fix it in a day or so, and you don't need to be there.
Just call us if anything comes up.
Cheers,
Priya"""

REPORT = """# {title}
# 1 Introduction
This report presents the findings of {what}. The study was carried out by the {cell} between {start} and {end}. The work covered {scope}.
# 2 Methodology
{method} All readings were checked twice, and doubtful values were measured again.
# 3 Results and analysis
{result}
Table 1: {caption}
{table}
# 4 Conclusion
It is concluded that {conclusion}. The results of the study are in agreement with earlier work.
# 5 Recommendations
{advice}"""

REPORTS = {
    "report-network-losses": dict(
        title="Technical Report on Network Losses", what="a study of losses in the distribution network", cell="Network Cell",
        start="3 January 2026", end="28 February 2026", scope="eleven zones of the distribution network",
        method="Night flows were recorded by data loggers in each zone and were compared with the billed volume.",
        result="The losses were reduced from 31 percent to 24 percent. The largest share of the losses was found in the old distribution network of the north zone.",
        caption="Losses by zone", table="| Zone | Before | After |\n| North | 34 | 25 |\n| South | 28 | 23 |",
        conclusion="pressure control is the most effective single measure against losses",
        advice="1. Pressure control should be extended to all zones.\n2. Old pipes in the north zone should be replaced first.",
    ),
    "report-pump-efficiency": dict(
        title="Technical Report on Pump Efficiency", what="an inspection of fourteen pump sets", cell="Mechanical Cell",
        start="5 March 2026", end="30 April 2026", scope="all pumping stations of the northern district",
        method="The input power and the flow of each pump set were measured at three operating points.",
        result="The efficiency was found to be between 52 percent and 78 percent. Four pump sets were operated far from their best point.",
        caption="Efficiency by station", table="| Station | Pump sets | Efficiency |\n| Lakeside | 6 | 71 |\n| Hilltop | 8 | 58 |",
        conclusion="the efficiency of the older pump sets is below the accepted limit",
        advice="1. The four pump sets should be overhauled before the summer.\n2. The input power should be recorded every month.",
    ),
    "report-water-quality": dict(
        title="Technical Report on Water Quality", what="a survey of water quality at the treatment plants", cell="Central Laboratory",
        start="1 April 2026", end="30 May 2026", scope="three treatment plants and forty sampling points",
        method="Water samples were collected every week and were analysed in the central laboratory.",
        result="The turbidity was found to be within the permitted limit in all water samples. The level of chlorine was reduced at the end of long pipes.",
        caption="Turbidity by plant", table="| Plant | Samples | Turbidity |\n| East | 120 | 0.4 |\n| West | 118 | 0.6 |",
        conclusion="the water quality meets the national standard at all treatment plants",
        advice="1. The level of chlorine should be raised at two sampling points.\n2. The survey should be repeated every year.",
    ),
    "report-energy": dict(
        title="Technical Report on Energy Use", what="a review of the energy used for pumping", cell="Planning Cell",
        start="2 June 2026", end="15 July 2026", scope="nine pumping stations and two treatment plants",
        method="The energy bills of two years were examined and were compared with the volume of water pumped.",
        result="The energy used for each unit of water was reduced by 6 percent. Most of the saving was achieved at night.",
        caption="Energy by station", table="| Station | 2024 | 2025 |\n| Lakeside | 0.62 | 0.57 |\n| Hilltop | 0.71 | 0.68 |",
        conclusion="the use of energy can be reduced further by pumping at night",
        advice="1. The storage tanks should be filled at night.\n2. A variable speed drive should be tried at one station.",
    ),
}  # fmt: skip

MINUTES = """# MINUTES OF THE MEETING
Minutes of the meeting on {topic} held on {date} at {place}.
# MEMBERS PRESENT
{members}
# POINTS DISCUSSED
{points}
# DECISIONS
{decisions}
# CLOSING
The meeting ended with a vote of thanks to the chair."""

MEETINGS = {
    "minutes-leak-detection": dict(
        topic="leak detection", date="05.02.2026", place="Lakeside",
        members="- Chief Engineer (Chair)\n- Manager, Operations\n- Manager, Finance",
        points="The action taken report of the previous meeting was accepted. The members noted that acoustic loggers are available.",
        decisions="- Acoustic loggers will be tried in two districts. Action by: Manager, Operations\n- The cost will be reported. Action by: Manager, Finance",
    ),
    "minutes-budget": dict(
        topic="the budget", date="11.03.2026", place="the head office",
        members="- Director (Chair)\n- Manager, Finance\n- Chief Engineer",
        points="The action taken report of the previous meeting was accepted. The members noted that the spending is within the budget.",
        decisions="- The budget will be revised in June. Action by: Manager, Finance\n- New works will be listed. Action by: Chief Engineer",
    ),
    "minutes-safety": dict(
        topic="safety at work", date="19.04.2026", place="Hilltop",
        members="- Manager, Operations (Chair)\n- Safety Officer\n- Chief Engineer",
        points="The action taken report of the previous meeting was accepted. The members noted that there were no accidents.",
        decisions="- Safety shoes will be issued to all staff. Action by: Safety Officer\n- A drill will be held in May. Action by: Manager, Operations",
    ),
}  # fmt: skip

# What a person might hand in to be rewritten.
INFORMAL = """Hi, got your note from 3 June 2026 about the valve at Hilltop. We've looked at it and it's fine by us, \
so go ahead. You'll have to get it done by 15 August 2026 and it can't cost more than Rs. 45,000. \
Send the old valve back to the store when you're done. Let us know if there's a problem."""


def texts() -> dict[str, str]:
    """File name without ending -> text."""
    return (
        {name: LETTER.format(**values) for name, values in LETTERS.items()}
        | {name: REPORT.format(**values) for name, values in REPORTS.items()}
        | {name: MINUTES.format(**values) for name, values in MEETINGS.items()}
    )


def write_docx(text: str, path: Path):
    import docx

    document = docx.Document()
    document.sections[0].header.paragraphs[0].text = "Meridian Water Authority"
    table = None
    for line in text.split("\n"):
        if line.startswith("|"):
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            if table is None:
                table = document.add_table(rows=0, cols=len(cells), style="Table Grid")
            for cell, value in zip(table.add_row().cells, cells, strict=True):
                cell.text = value
            continue
        table = None
        if line.startswith("# "):
            title = line[2:]
            document.add_heading(title, 2 if title[0].isdigit() else 1)
        elif line.startswith("- "):
            document.add_paragraph(line[2:], style="List Bullet")
        else:
            document.add_paragraph(line)
    document.save(path)


def build(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in (texts() | {"letter-odd": ODD_LETTER}).items():
        write_docx(text, folder / f"{name}.docx")
    return folder


if __name__ == "__main__":
    print(build(Path(sys.argv[1])))
