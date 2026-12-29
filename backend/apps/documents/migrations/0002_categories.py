from django.db import migrations

# A starting point. Administrators can change every phrase, so later versions don't overwrite them.
CATEGORIES = [
    ("official-letter", "Official letter", "Correspondence with people and organizations outside",
     ["yours faithfully", "yours sincerely", "dear sir", "dear madam", "subject", "ref no", "i am directed to", "with reference to your letter"]),
    ("office-memorandum", "Office memorandum", "Instructions and decisions sent within the organization",
     ["office memorandum", "memorandum", "the undersigned is directed", "this issues with the approval", "competent authority"]),
    ("internal-note", "Internal note", "Notes on a file that ask for a decision",
     ["internal note", "note sheet", "noting", "put up for", "for kind perusal", "submitted for approval", "for approval please"]),
    ("meeting-minutes", "Meeting minutes", "Record of a meeting",
     ["minutes of the meeting", "minutes of meeting", "members present", "attendees", "agenda", "action by", "action taken report", "quorum"]),
    ("technical-report", "Technical report", "Findings of a study, test or inspection",
     ["technical report", "findings", "methodology", "results and analysis", "conclusion", "analysis", "test results", "study"]),
    ("technical-specification", "Technical specification", "Technical characteristics of a product or system",
     ["technical specification", "technical specifications", "specifications", "tolerance", "operating temperature", "dimensions", "compliance matrix", "rated"]),
    ("statement-of-requirements", "Statement of Requirements", "What is needed, and why",
     ["statement of requirements", "statement of requirement", "sor", "functional requirements", "qualitative requirements", "acceptance criteria", "justification for procurement"]),
    ("statement-of-work", "Statement of Work", "Work a supplier has to carry out",
     ["statement of work", "sow", "scope of work", "deliverables", "period of performance", "milestones", "responsibilities of the contractor"]),
    ("project-proposal", "Project proposal", "Request to start or fund a project",
     ["project proposal", "proposal", "objectives", "expected outcomes", "estimated cost", "budget estimate", "project duration", "feasibility"]),
    ("executive-summary", "Executive summary", "Short overview for decision makers",
     ["executive summary", "key highlights", "at a glance", "key takeaways"]),
    ("comparative-statement", "Comparative statement", "Comparison of bids or options",
     ["comparative statement", "comparison of", "quotations", "bidder", "lowest bidder", "l1", "unit price", "technically compliant"]),
    ("recommendation", "Recommendation", "Advice on what to decide",
     ["recommendation", "recommendations", "it is recommended", "the committee recommends", "recommended that"]),
    ("policy", "Policy or procedure", "Standing rules and how to follow them",
     ["policy", "standard operating procedure", "sop", "guidelines", "applies to", "eligibility", "effective from"]),
]  # fmt: skip


def add(apps, schema_editor):
    category = apps.get_model("documents", "DocumentCategory")
    category.objects.bulk_create(
        category(slug=slug, name=name, description=description, phrases=phrases)
        for slug, name, description, phrases in CATEGORIES
    )


class Migration(migrations.Migration):
    dependencies = [("documents", "0001_initial")]
    operations = [migrations.RunPython(add, migrations.RunPython.noop)]
