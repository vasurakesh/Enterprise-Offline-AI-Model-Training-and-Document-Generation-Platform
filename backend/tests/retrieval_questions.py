"""Questions about the sample collection, to measure how well retrieval works with real models.

Each: the question, the files that answer it (None when no document does), and words the best passage has.
"""

QUESTIONS = [
    ("How long may the work on the pump set take?", "approval-letter.docx", "30 June 2026"),
    ("What must happen to the old pump?", "approval-letter.docx", "returned to stores"),
    ("How accurate does flow measurement have to be?", "flow-metering-sor.docx", "0.5 percent"),
    ("How many flow meters does Hilltop get?", "flow-metering-sor.docx", "Hilltop"),
    ("How long is a meter tested before we accept it?", "flow-metering-sor.docx", "72 hours"),
    ("Who attended the leak detection meeting?", "leak-detection-minutes.docx", "Chief Engineer"),
    ("Where will acoustic loggers be tried?", "leak-detection-minutes.docx", "two districts"),
    ("By how much did water losses go down?", "network-losses-report.pdf", "31 percent"),
    (
        "Which measure against losses works best?",
        "network-losses-report.pdf losses-briefing.pptx",
        "pressure control",
    ),
    ("What was the loss in the South zone before the study?", "network-losses-report.pdf", "South"),
    ("When are stock statements due?", "stock-memorandum-scan.pdf", "February"),
    ("Which bidder is the cheapest for flow meters?", "flow-meter-quotations.xlsx", "Birch"),
    ("What is the unit price of Alder Instruments?", "flow-meter-quotations.xlsx", "410.5"),
    ("How many days of medical leave do staff get?", "leave-policy.md", "Medical"),
    ("When is the water supply interrupted?", "notice.html", "4 May 2026"),
    ("How many repair clamps should be ordered?", "internal-note.txt", "200"),
    ("What was the flow at Lakeside on 1 January?", "readings.csv", "412.5"),
    ("How much money do employees get per day when they travel?", "travel-policy-2026.txt", "1200"),
    ("May I take a flight for a business trip?", "travel-policy-2026.txt", "by air"),
    ("Why is the pump installation late?", "lakeside-progress-note.txt", "cracks"),
    ("Who pays for the foundation repair?", "lakeside-progress-note.txt", "own cost"),
    ("What does HR/POL/2023/4 say about the daily allowance?", "travel-policy-2023.txt", "800"),
    ("What is the boiling point of mercury?", None, ""),
    ("Who won the football world cup?", None, ""),
    ("What is the maternity leave entitlement?", None, ""),
    ("What is the salary of the Chief Engineer?", None, ""),
    ("How do I reset my email password?", None, ""),
    ("Which vendor supplies the office furniture?", None, ""),
]
