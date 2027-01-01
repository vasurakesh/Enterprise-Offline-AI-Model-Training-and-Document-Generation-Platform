"""Style profiles, terms and writing through the API."""

import json
from datetime import timedelta

import httpx
import pytest
from asgiref.sync import async_to_sync
from django.utils import timezone

from ai.ollama import OllamaClient
from ai.style.text import parts_from_text
from apps.accounts.models import Department, User
from apps.audit.models import AuditLog
from apps.documents.models import Document, DocumentBlock, DocumentCategory, DocumentVersion
from apps.model_registry.models import LLMModel, ModelVersion
from apps.styles import analysis, tasks, terminology
from apps.styles.models import StyleProfile, StyleVersion, Term, TermUse

from .style_samples import INFORMAL, LETTERS, REPORTS, texts
from .test_chat import FakeModel

V1 = "/api/v1"


@pytest.fixture
def people(api, make_user):
    result = {"root": api("ai_admin")}
    for code in ("hr", "it"):
        department = Department.objects.create(code=code, name=code.upper())
        for role in ("department_admin", "user"):
            name = f"{code}_{'admin' if role == 'department_admin' else 'user'}"
            make_user(role, name, department=department)
            result[name] = api(name)
        result[code] = department.pk
    return result


@pytest.fixture
def letters():
    category, _ = DocumentCategory.objects.get_or_create(slug="t-letter", defaults={"name": "Test letter"})
    return category


def add_version(document, text):
    number = document.versions.count() + 1
    version = DocumentVersion.objects.create(
        document=document,
        number=number,
        filename="a.txt",
        format="txt",
        size_bytes=1,
        status="ready",
        word_count=len(text.split()),
        headers=["Meridian Water Authority"],
        created_by=document.owner,
    )
    for position, part in enumerate(parts_from_text(text)):
        DocumentBlock.objects.create(
            version=version,
            position=position,
            kind=part.kind,
            text=part.text,
            marker=part.marker,
            level=part.level,
            table={"header": part.header, "rows": []} if part.kind == "table" else None,
        )
    document.current_version = document.latest_version = version
    document.save()


@pytest.fixture
def write_documents(people):
    def write(names, category=None, owner="ai_admin", visibility="organization", **fields):
        rows = []
        for name in names:
            text = texts().get(name, name)
            document = Document.objects.create(
                owner=User.objects.get(username=owner),
                title=name[:60],
                category=category,
                visibility=visibility,
                **fields,
            )
            add_version(document, text)
            rows.append(document)
        return rows

    return write


@pytest.fixture
def call(django_capture_on_commit_callbacks):
    """Sends a request, runs the tasks it starts, and returns the answer."""

    def send(client, method, path, body=None, expect=200):
        with django_capture_on_commit_callbacks(execute=True):
            response = getattr(client, method)(f"{V1}{path}", body)
        assert response.status_code == expect, getattr(response, "data", response.content)
        return getattr(response, "data", None)

    return send


@pytest.fixture
def profile(people, write_documents, letters, call):
    """A profile of the organization with an approved version, made from the sample letters."""
    write_documents(LETTERS, letters)
    made = call(
        people["root"],
        "post",
        "/style-profiles/",
        {"name": "Letters", "category": letters.pk, "use_category": True},
        201,
    )
    call(people["root"], "post", f"/style-profiles/{made['id']}/versions/1/approve/", {"note": "First"})
    return StyleProfile.objects.get(pk=made["id"])


def rules_of(data):
    return {rule["kind"]: rule for rule in data["rules"]}


# ---------------------------------------------------------------- profiles and analysis


def test_a_category_becomes_a_style(people, write_documents, letters, call):
    write_documents(LETTERS, letters)
    write_documents(["A private note with some words."], letters, visibility="private")
    root = people["root"]
    suggested = call(root, "get", "/style-profiles/suggestions/")
    assert {"id": letters.pk, "name": "Test letter", "documents": 5} in suggested

    body = {"name": "Letters", "category": letters.pk, "use_category": True}
    made = call(root, "post", "/style-profiles/", body, 201)
    assert (made["document_count"], made["approved"]) == (5, None)
    detail = call(root, "get", f"/style-profiles/{made['id']}/")
    assert (detail["analysis"], detail["draft"], detail["unassigned"], detail["restricted"]) == (
        "idle",
        1,
        0,
        0,
    )
    version = call(root, "get", f"/style-profiles/{made['id']}/versions/1/")
    rules = rules_of(version)
    assert rules["sign_off"]["value"] == ["Yours faithfully,"] and rules["sign_off"]["support"] == 5
    assert rules["page_header"]["value"] == ["Meridian Water Authority"]
    example = rules["sign_off"]["examples"][0]
    assert example["title"] in LETTERS and "Yours faithfully" in example["text"]
    assert [item["score"] for item in version["sources"]] == [100] * 5
    assert version["figures"]["documents"] == 5
    assert letters.pk not in [item["id"] for item in call(root, "get", "/style-profiles/suggestions/")]
    assert AuditLog.objects.filter(action="style.analyzed").exists()
    call(root, "post", "/style-profiles/", body | {"name": "letters"}, 400)


def test_a_document_of_another_style_is_pointed_out(people, write_documents, letters, call):
    write_documents([*LETTERS, INFORMAL], letters)
    made = call(
        people["root"],
        "post",
        "/style-profiles/",
        {"name": "Letters", "category": letters.pk, "use_category": True},
        201,
    )
    version = call(people["root"], "get", f"/style-profiles/{made['id']}/versions/1/")
    assert any(item.startswith("1 document follows less than") for item in version["notices"])
    assert min(item["score"] for item in version["sources"]) < 60


def test_a_new_analysis_keeps_what_people_decided(people, profile, call, write_documents, letters):
    root, url = people["root"], f"/style-profiles/{profile.pk}"
    draft = call(root, "post", f"{url}/draft/")
    assert draft["number"] == 2 and len(draft["rules"]) == len(
        call(root, "get", f"{url}/versions/1/")["rules"]
    )
    rules = rules_of(draft)
    changed = call(root, "patch", f"/style-rules/{rules['sign_off']['id']}/", {"value": ["Yours sincerely"]})
    assert (changed["origin"], changed["support"], changed["examples"]) == ("person", 0, [])
    call(root, "patch", f"/style-rules/{rules['voice']['id']}/", {"is_enabled": False})
    call(root, "post", f"{url}/rules/", {"kind": "custom", "value": "Never use capitals for emphasis."}, 201)
    call(root, "post", f"{url}/rules/", {"kind": "dates", "value": "dots"}, 400)

    write_documents(["letter-odd"], letters)
    assert call(root, "get", f"{url}/")["unassigned"] == 1
    assert call(root, "post", f"{url}/documents/from-category/")["document_count"] == 6
    call(root, "post", f"{url}/analyze/", expect=202)
    version = call(root, "get", f"{url}/versions/2/")
    rules = rules_of(version)
    assert rules["sign_off"]["value"] == ["Yours sincerely"]
    assert rules["voice"]["is_enabled"] is False
    assert rules["custom"]["text"] == "Never use capitals for emphasis."
    assert len(version["sources"]) == 6


def test_versions(people, profile, call):
    root, url = people["root"], f"/style-profiles/{profile.pk}"
    first = rules_of(call(root, "get", f"{url}/versions/1/"))
    call(root, "patch", f"/style-rules/{first['sign_off']['id']}/", {"value": ["Regards"]}, 400)
    call(root, "delete", f"/style-rules/{first['sign_off']['id']}/", expect=400)
    call(root, "post", f"{url}/rules/", {"kind": "custom", "value": "x"}, 400)  # no draft
    call(root, "post", f"{url}/versions/1/approve/", expect=400)  # already in use

    second = rules_of(call(root, "post", f"{url}/draft/"))
    assert call(root, "post", f"{url}/draft/")["number"] == 2  # the same draft
    call(root, "delete", f"/style-rules/{second['sign_off']['id']}/", expect=204)
    call(root, "post", f"{url}/versions/2/approve/", {"note": "No closing words"})
    rows = call(root, "get", f"{url}/versions/")
    assert [(row["number"], row["status"], row["note"]) for row in rows] == [
        (2, "approved", "No closing words"),
        (1, "retired", "First"),
    ]
    call(root, "post", f"{url}/versions/1/approve/")  # back to the first
    assert call(root, "get", f"{url}/")["approved"] == 1
    call(root, "delete", f"{url}/versions/2/", expect=400)  # was in use once, so it stays

    call(root, "post", f"{url}/draft/")
    call(root, "delete", f"{url}/versions/3/", expect=204)
    assert call(root, "get", f"{url}/")["draft"] is None


def test_an_empty_version_cannot_be_approved(people, call):
    root = people["root"]
    made = call(root, "post", "/style-profiles/", {"name": "Own"}, 201)
    url = f"/style-profiles/{made['id']}"
    call(root, "post", f"{url}/analyze/", expect=400)  # no documents
    call(root, "post", f"{url}/documents/from-category/", expect=400)  # no category
    call(root, "post", f"{url}/draft/")
    call(root, "post", f"{url}/versions/1/approve/", expect=400)
    for kind, value in (("dates", "tomorrow"), ("length", [5, 2]), ("parts", ["hat"]), ("custom", " ")):
        call(root, "post", f"{url}/rules/", {"kind": kind, "value": value}, 400)
    call(root, "post", f"{url}/rules/", {"kind": "length", "value": [100, 200]}, 201)
    call(root, "post", f"{url}/versions/1/approve/")


def test_failed_and_lost_analyses(people, profile, call, monkeypatch):
    root, url = people["root"], f"/style-profiles/{profile.pk}"

    def broken(samples):
        raise RuntimeError("no")

    with monkeypatch.context() as patch:
        patch.setattr(analysis, "derive", broken)
        call(root, "post", f"{url}/analyze/", expect=202)
    detail = call(root, "get", f"{url}/")
    assert detail["analysis"] == "failed" and "log" in detail["analysis_error"]

    rows = StyleProfile.objects.filter(pk=profile.pk)
    rows.update(analysis="running", analysis_at=timezone.now())
    call(root, "post", f"{url}/analyze/", expect=400)
    tasks.check()
    assert rows.get().analysis == "running"  # still alive
    rows.update(analysis_at=timezone.now() - timedelta(hours=1))
    tasks.check()
    assert rows.get().analysis == "idle" and rows.get().versions.count() == 2


def test_a_run_that_was_replaced_stores_nothing(people, profile, monkeypatch):
    def replaced(samples):
        StyleProfile.objects.filter(pk=profile.pk).update(analysis_at=timezone.now() + timedelta(seconds=5))
        return []

    monkeypatch.setattr(analysis, "derive", replaced)
    StyleProfile.objects.filter(pk=profile.pk).update(analysis="queued", analysis_at=timezone.now())
    analysis.run(profile.pk)
    assert profile.versions.count() == 1


# ---------------------------------------------------------------- access


def test_who_manages_and_who_uses(people, profile, call, write_documents):
    url = f"/style-profiles/{profile.pk}/"
    user, admin = people["hr_user"], people["hr_admin"]
    for client in (user, admin):
        detail = call(client, "get", url)
        assert (detail["can_edit"], detail["draft"]) == (False, None)
        assert call(client, "get", f"{url}versions/1/")["status"] == "approved"
        call(client, "post", f"{url}draft/", expect=403)
    call(people["root"], "post", f"{url}draft/")
    call(user, "get", f"{url}versions/2/", expect=404)
    call(admin, "get", f"{url}versions/2/", expect=404)
    draft = StyleVersion.objects.get(profile=profile, number=2)
    call(admin, "patch", f"/style-rules/{draft.rules.first().pk}/", {"is_enabled": False}, 404)

    call(admin, "post", "/style-profiles/", {"name": "Ours"}, 400)  # for the organization
    call(admin, "post", "/style-profiles/", {"name": "Ours", "department": people["it"]}, 400)
    ours = call(admin, "post", "/style-profiles/", {"name": "Ours", "department": people["hr"]}, 201)
    call(user, "post", "/style-profiles/", {"name": "Mine", "department": people["hr"]}, 403)
    call(user, "get", f"/style-profiles/{ours['id']}/", expect=404)  # nothing approved yet
    call(people["it_admin"], "get", f"/style-profiles/{ours['id']}/", expect=404)
    call(admin, "patch", f"/style-profiles/{ours['id']}/", {"department": None}, 400)
    call(admin, "post", f"/style-profiles/{ours['id']}/draft/")
    call(admin, "post", f"/style-profiles/{ours['id']}/rules/", {"kind": "person", "value": "we"}, 201)
    call(admin, "post", f"/style-profiles/{ours['id']}/versions/1/approve/")
    call(user, "get", f"/style-profiles/{ours['id']}/")
    call(people["it_user"], "get", f"/style-profiles/{ours['id']}/", expect=404)
    call(admin, "delete", f"/style-profiles/{ours['id']}/", expect=204)


def test_documents_behind_a_style_keep_their_access(people, letters, call, write_documents):
    hr = {"visibility": "department", "department_id": people["hr"], "owner": "hr_admin"}
    secret = write_documents(LETTERS, letters, **hr)
    private = write_documents(["Mine alone, dear diary."], letters, owner="hr_user", visibility="private")
    root = people["root"]
    made = call(
        root, "post", "/style-profiles/", {"name": "L", "category": letters.pk, "use_category": True}, 201
    )
    url = f"/style-profiles/{made['id']}"
    call(root, "post", f"{url}/documents/", {"documents": [private[0].pk]}, 400)
    assert call(root, "get", f"{url}/")["restricted"] == 5
    call(root, "post", f"{url}/versions/1/approve/")
    seen = call(people["hr_user"], "get", f"{url}/versions/1/")
    assert seen["sources"] and rules_of(seen)["sign_off"]["examples"]
    hidden = call(people["it_user"], "get", f"{url}/versions/1/")
    assert hidden["sources"] == [] and not any(rule["examples"] for rule in hidden["rules"])
    assert call(people["it_user"], "get", f"{url}/")["document_count"] == 0

    # An administrator of another department can't add them by guessing their number either.
    own = call(people["it_admin"], "post", "/style-profiles/", {"name": "I", "department": people["it"]}, 201)
    body = {"documents": [secret[0].pk]}
    call(people["it_admin"], "post", f"/style-profiles/{own['id']}/documents/", body, 400)

    rows = call(root, "get", f"{url}/documents/")
    assert rows["count"] == 5
    assert call(root, "post", f"{url}/documents/remove/", body)["document_count"] == 4


# ---------------------------------------------------------------- terms


def test_term_suggestions_come_from_what_one_can_open(people, call, write_documents):
    line = "The {} was tested. The {} is in good order. The {} was closed."
    write_documents([line.format(*["pressure valve"] * 3), line.format(*["pressure-valve"] * 3)])
    hr = {"visibility": "department", "department_id": people["hr"], "owner": "hr_admin"}
    write_documents([line.format(*["salary slip"] * 3)] * 2, **hr)
    terminology.scan_pending()
    assert TermUse.objects.exists()

    def suggested(name):
        return {item["term"]: item for item in call(people[name], "get", "/terms/suggestions/")}

    assert {"pressure valve", "salary slip"} <= set(suggested("hr_admin"))
    found = suggested("it_admin")
    assert "salary slip" not in found
    assert (
        found["pressure valve"]["avoid"] == ["pressure-valve"] and found["pressure valve"]["documents"] == 2
    )
    call(people["hr_user"], "get", "/terms/suggestions/", expect=403)

    # A decision ends the suggestion, for the department it is made for.
    call(people["it_admin"], "post", "/terms/", {"term": "pressure valve"}, 400)
    body = {"term": "pressure valve", "status": "rejected", "department": people["it"]}
    call(people["it_admin"], "post", "/terms/", body, 201)
    assert "pressure valve" not in suggested("it_admin") and "pressure valve" in suggested("hr_admin")
    assert call(people["it_user"], "get", "/terms/") == []  # rejected ones are for managers
    call(people["it_admin"], "post", "/terms/", body | {"status": "approved"}, 201)  # changed their mind
    assert [term["status"] for term in call(people["it_user"], "get", "/terms/")] == ["approved"]

    document = Document.objects.filter(title__contains="pressure valve").first()
    add_version(document, "Something else entirely.")
    terminology.scan_pending()
    assert not TermUse.objects.filter(document=document, label="pressure valve").exists()


def test_terms(people, call):
    root, admin, user = people["root"], people["hr_admin"], people["hr_user"]
    body = {"term": "pump set", "abbreviation": "PS", "avoid": ["pump-set", "pump-set", " motor pump "]}
    term = call(root, "post", "/terms/", body, 201)
    assert term["avoid"] == ["pump-set", "motor pump"]
    call(root, "post", "/terms/", {"term": "Pump-Set"}, 400)  # the same term
    call(root, "post", "/terms/", {"term": "valve", "avoid": ["valve"]}, 400)
    call(root, "post", "/terms/", {"term": "–"}, 400)
    assert call(user, "get", "/terms/")[0]["can_edit"] is False
    call(user, "post", "/terms/", {"term": "x y"}, 403)
    call(admin, "delete", f"/terms/{term['id']}/", expect=403)
    call(admin, "post", "/terms/", {"term": "pump set", "department": people["hr"], "avoid": ["PS"]}, 201)
    call(root, "patch", f"/terms/{term['id']}/", {"avoid": []})
    call(root, "delete", f"/terms/{term['id']}/", expect=204)
    assert Term.objects.count() == 1


# ---------------------------------------------------------------- checking and writing


def test_check_without_a_model(people, profile, call):
    call(people["root"], "post", "/terms/", {"term": "flow meter", "avoid": ["flowmeter"]}, 201)
    user = people["hr_user"]
    good = call(user, "post", "/style-check/", {"text": texts()["letter-land"], "profile": profile.pk})
    assert good["score"] == 100 and good["facts"] is None
    poor = call(
        user,
        "post",
        "/style-check/",
        {
            "text": "We can't send the flowmeter.",
            "profile": profile.pk,
            "whole": False,
            "original": "Send 4 flow meters.",
        },
    )
    assert poor["score"] < 50 and poor["facts"]["missing"] == ["4"]
    assert [(item["found"], item["use"]) for item in poor["terms"]] == [("flowmeter", "flow meter")]
    call(user, "post", "/style-check/", {"text": " "}, 400)
    call(user, "post", "/style-check/", {"text": "x", "profile": 999}, 400)


@pytest.fixture
def model(monkeypatch, db):
    fake = FakeModel()
    client = OllamaClient("http://ollama", async_transport=httpx.MockTransport(fake))
    monkeypatch.setattr("apps.styles.writing.model_client", lambda: client)
    fake.row = LLMModel.objects.create(
        name="m:1", kind="runtime", origin="discovered", is_active=True, is_default=True, context_length=4096
    )
    ModelVersion.objects.create(model=fake.row, number=1, system_prompt="Be formal.", parameters={"top_k": 7})
    return fake


@pytest.fixture
def write(people):
    def send(name, body, expect=200):
        response = people[name].post(f"{V1}/write/", body)
        assert response.status_code == expect, response.content
        if expect != 200:
            return response.json()

        async def collect():
            return b"".join([part async for part in response.streaming_content])

        return [json.loads(line) for line in async_to_sync(collect)().splitlines()]

    return send


def test_rewriting_reports_style_and_facts(people, profile, write, model):
    answer = texts()["letter-land"].replace("30 April 2026", "3 June 2026")
    model.answer = f"<text>\n{answer}\n</text>"
    events = write("hr_user", {"text": INFORMAL, "profile": profile.pk})
    final = events[-1]
    assert events[0]["type"] == "profile" and events[0]["model"] == "m:1"
    assert final["type"] == "final" and final["text"].split() == answer.split()
    assert final["report"]["score"] == 100 and final["before"] < 30
    facts = final["report"]["facts"]
    assert "3 June 2026" not in facts["missing"] and "15 August 2026" in facts["missing"]
    assert "15 May 2026" in facts["added"]

    sent = model.requests[-1]
    system, asked = (message["content"] for message in sent["messages"])
    assert system.startswith("Be formal.") and "Sign off with: “Yours faithfully,”" in system
    assert sent["options"]["top_k"] == 7 and sent["options"]["num_ctx"] == 4096
    assert INFORMAL in asked
    # The text has none of the parts of a letter, so the model sees one, without its facts.
    assert "<example>" in system and "[addressee]" in system and "2026" not in system.split("<example>")[1]

    # A text that has its parts is improved rule by rule.
    write(
        "hr_user",
        {
            "text": answer.replace("is requested", "isn't requested"),
            "profile": profile.pk,
            "wish": "Be brief",
        },
    )
    system, asked = (message["content"] for message in model.requests[-1]["messages"])
    assert system.count("<example>") == 1 and "does not follow these rules" in asked and "Be brief" in asked


def test_another_round_brings_lost_facts_back(people, profile, write, model):
    text = texts()["letter-land"]
    model.answer = text
    write("hr_user", {"text": text, "original": INFORMAL, "profile": profile.pk})
    assert "These facts were lost" in model.prompt and "45,000" in model.prompt
    assert "Let us know" not in model.prompt
    write("hr_user", {"text": text, "original": text, "profile": profile.pk})
    assert "were lost" not in model.prompt


def test_a_part_of_a_text_needs_no_letter_around_it(people, profile, write, model):
    model.answer = " ".join(f"The valve at station {n} has been examined by this office." for n in "ABCDEF")
    final = write("hr_user", {"text": "We looked at the valve.", "profile": profile.pk, "whole": False})[-1]
    system = model.requests[-1]["messages"][0]["content"]
    assert "Yours faithfully" not in system and "<example>" not in system
    status = {item["kind"]: item["status"] for item in final["report"]["findings"]}
    assert status["sign_off"] == "open" and "passed" in status.values()  # not checked, and checked


def test_long_texts_are_written_in_parts(people, profile, write, model):
    model.answer = "The work has been done."
    text = "\n\n".join(f"Paragraph {n} says that the pump at station {n} was repaired." for n in range(150))
    events = write("hr_user", {"text": text, "profile": profile.pk})
    steps = [event["text"] for event in events if event["type"] == "step"]
    assert len(steps) > 1 and len(model.requests) == len(steps)
    assert "Yours faithfully" not in model.requests[0]["messages"][0]["content"]
    assert "Yours faithfully" in model.requests[-1]["messages"][0]["content"]
    for request in model.requests:
        size = sum(len(message["content"]) for message in request["messages"]) / 4
        assert size + request["options"]["num_predict"] <= 4096 * 1.1
    assert events[-1]["text"].count("The work has been done.") == len(steps)


def test_drafting_chooses_the_style_from_the_instruction(people, profile, write, model, call):
    model.answer = "Dear Sir or Madam,\n\nThe repair is approved.\n\nYours faithfully,\n\n[name]"
    body = {"mode": "draft", "text": "Write a test letter to the Collector. The repair is approved."}
    events = write("hr_user", body)
    assert events[0]["profile"]["id"] == profile.pk and "asks for this" in events[0]["profile"]["reason"]
    assert events[-1]["before"] is None and events[-1]["report"]["facts"]["open"] == ["[name]"]
    assert "Use only the facts above" in model.prompt
    assert write("hr_user", body | {"text": "Prepare a poem."}, 409)["detail"].startswith("No approved")


def test_a_department_style_goes_before_the_general_one(people, profile, call, write, model, letters):
    admin = people["hr_admin"]
    own = call(
        admin,
        "post",
        "/style-profiles/",
        {"name": "HR letters", "category": letters.pk, "department": people["hr"]},
        201,
    )
    call(admin, "post", f"/style-profiles/{own['id']}/draft/")
    call(admin, "post", f"/style-profiles/{own['id']}/rules/", {"kind": "person", "value": "we"}, 201)
    call(admin, "post", f"/style-profiles/{own['id']}/versions/1/approve/")
    model.answer = "We agree."
    body = {"mode": "draft", "text": "Write a test letter."}
    assert write("hr_user", body)[0]["profile"]["id"] == own["id"]
    assert write("it_user", body)[0]["profile"]["id"] == profile.pk
    write("it_user", body | {"profile": own["id"]}, 404)


def test_writing_problems_are_said_clearly(people, profile, write, model, client):
    body = {"text": "x y z", "profile": profile.pk}
    assert client.post(f"{V1}/write/", body, content_type="application/json").status_code == 401
    write("hr_user", {"text": ""}, 400)
    write("hr_user", body | {"unknown": 1}, 400)
    model.error = "out of memory"
    assert write("hr_user", body)[-1]["type"] == "error"
    model.error, model.answer = None, "..."
    assert "no usable text" in write("hr_user", body)[-1]["detail"]
    LLMModel.objects.update(is_default=False)
    assert "default model" in write("hr_user", body, 409)["detail"]


def test_reports_have_sections_and_tables(people, write_documents, call, letters):
    write_documents(REPORTS, letters)
    made = call(
        people["root"],
        "post",
        "/style-profiles/",
        {"name": "Reports", "category": letters.pk, "use_category": True},
        201,
    )
    rules = rules_of(call(people["root"], "get", f"/style-profiles/{made['id']}/versions/1/"))
    assert "Methodology" in rules["sections"]["value"] and "tables" in rules
