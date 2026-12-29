import pytest
from django.db import transaction

from ai.documents.blocks import Block, Extraction, ExtractionError
from ai.documents.formats import FORMATS, check_file
from apps.accounts.models import Department, User
from apps.audit.models import AuditLog
from apps.documents import tasks
from apps.documents.models import Document, DocumentCategory, DocumentVersion, KnowledgeBase

from . import samples

V1 = "/api/v1"
TEXT = b"Dear Sir,\n\nRef: AB/12/2026\n\nThe pump is approved.\n\nYours faithfully"


@pytest.fixture(autouse=True)
def reader(monkeypatch):
    """Reads documents in-process and without LibreOffice. `test_extraction` covers the real thing."""

    def run(source, key, output, *, report, **options):
        run.options = options
        if run.error:
            raise run.error
        report(50, "Reading")
        text = source.read_text(errors="replace")
        (output / "pages").mkdir()
        (output / "pages" / "0001.jpg").write_bytes(b"\xff\xd8page")
        blocks = [Block(kind="heading", text="Approval", level=1, page=1)]
        blocks += [Block(kind="paragraph", text=part, page=1) for part in text.split("\n\n")]
        return Extraction(blocks=blocks, page_count=1, preview_count=1, metadata={"author": "Asha"})

    run.error = None
    monkeypatch.setattr(tasks, "run_extraction", run)
    return run


@pytest.fixture
def people(api, make_user):
    """Two departments, each with an administrator and a user, and an AI administrator."""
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
def add(django_capture_on_commit_callbacks):
    def send(client, data=TEXT, name="letter.txt", expect=201, url="/documents/", **body):
        item = client.post(f"{V1}/document-uploads/", {"filename": name, "size": len(data)})
        assert item.status_code == 201, item.data
        client.put(
            f"{V1}/document-uploads/{item.data['id']}/chunk/",
            data,
            content_type="application/octet-stream",
            headers={"Upload-Offset": "0"},
        )
        if url == "/documents/":
            body = {"visibility": "private"} | body
        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(f"{V1}{url}", {"upload": item.data["id"], **body})
        assert response.status_code == expect, response.data
        return response.data

    return send


def get(client, path, **query):
    return client.get(f"{V1}{path}", query)


def body_of(response):
    import asyncio

    async def collect():
        return b"".join([part async for part in response.streaming_content])

    return asyncio.run(collect())


# ---------------------------------------------------------------- upload and processing


def test_upload_is_read_described_and_stored(people, add, settings):
    client = people["hr_user"]
    document = add(client, source_path="2026/letters/letter.txt", tags=["Pump ", "pump", "Urgent"])
    detail = get(client, f"/documents/{document['id']}/").data
    assert detail["title"] == "letter" and detail["tags"] == ["pump", "urgent"]
    assert (detail["reference"], detail["author"]) == ("AB/12/2026", "Asha")
    assert detail["category_name"] == "Official letter"
    assert "yours faithfully" in detail["category_evidence"]
    assert detail["latest"]["status"] == "ready" and detail["current"] == 1
    base = f"/documents/{document['id']}/versions/1"
    blocks = get(client, f"{base}/blocks/", search="pump").data
    assert blocks["count"] == 1 and blocks["results"][0]["section"] == ["Approval"]
    assert get(client, f"{base}/outline/").data[0]["text"] == "Approval"
    assert body_of(get(client, f"{base}/pages/1/")) == b"\xff\xd8page"
    assert get(client, f"{base}/pages/2/").status_code == 404
    download = get(client, f"{base}/file/")
    assert body_of(download) == TEXT
    assert download["Content-Disposition"] == 'attachment; filename="letter.txt"'
    assert not list(settings.UPLOAD_DIR.iterdir())
    assert AuditLog.objects.filter(action="document.uploaded", actor__username="hr_user").exists()


def test_refused_uploads(people, add, settings):
    client = people["hr_user"]
    assert "not a PDF" in add(client, b"hello", "a.pdf", expect=400)["detail"]
    post = lambda **body: client.post(f"{V1}/document-uploads/", body)  # noqa: E731
    assert post(filename="run.exe", size=5).status_code == 400
    assert post(filename="big.pdf", size=settings.MAX_DOCUMENT_BYTES + 1).status_code == 400
    assert Document.objects.count() == 0
    # Someone else's upload can't be claimed.
    item = post(filename="a.txt", size=1).data
    other = people["it_user"].post(f"{V1}/documents/", {"upload": item["id"], "visibility": "private"})
    assert other.status_code == 400


def test_duplicates_are_found_without_revealing_hidden_documents(people, add):
    first = add(people["hr_user"])
    answer = add(people["hr_user"], expect=409)
    assert int(answer["duplicate"]["id"]) == first["id"]
    add(people["hr_user"], allow_duplicate=True)
    # The same file from someone who can't see the first one is simply accepted.
    add(people["it_user"])


def test_failure_retry_and_forced_ocr(people, add, reader, django_capture_on_commit_callbacks):
    client = people["hr_user"]
    reader.error = ExtractionError("The file is damaged.")
    document = add(client)
    row = get(client, "/documents/", status="failed").data["results"][0]
    assert row["latest"]["error"] == "The file is damaged." and row["current"] is None
    url = f"{V1}/documents/{document['id']}/reprocess/"
    reader.error = None
    with django_capture_on_commit_callbacks(execute=True):
        assert client.post(url, {"force_ocr": True}).status_code == 200
    assert reader.options["force_ocr"] is True
    detail = get(client, f"/documents/{document['id']}/").data
    assert detail["latest"]["status"] == "ready" and detail["current"] == 1
    # A later failure keeps what was read before.
    reader.error = RuntimeError("boom")
    with django_capture_on_commit_callbacks(execute=True):
        client.post(url, {})
    detail = get(client, f"/documents/{document['id']}/").data
    assert detail["latest"]["status"] == "failed" and detail["current"] == 1
    assert get(client, f"/documents/{document['id']}/versions/1/blocks/").data["count"] == 5


def test_busy_documents_and_dead_workers(people, add):
    document = add(people["hr_user"])
    version = DocumentVersion.objects.get()
    DocumentVersion.objects.update(status="processing", updated_at="2020-01-01T00:00Z")
    response = people["hr_user"].post(f"{V1}/documents/{document['id']}/reprocess/", {})
    assert response.status_code == 400
    tasks.process_document(version.pk)  # a redelivered message does nothing
    tasks.housekeeping()
    version.refresh_from_db()
    assert version.status == "failed" and "stopped" in version.error


def test_document_deleted_during_processing(people, add, reader, monkeypatch, settings):
    def run(source, key, output, *, report, **options):
        Document.objects.all().delete()
        report(50, "Reading")

    monkeypatch.setattr(tasks, "run_extraction", run)
    add(people["hr_user"])
    assert not [path for path in settings.DOCUMENT_DIR.rglob("*") if path.is_file()]


# ---------------------------------------------------------------- metadata and versions


def test_people_have_the_last_word_on_metadata(people, add, django_capture_on_commit_callbacks):
    client = people["hr_user"]
    document = add(client)
    url = f"{V1}/documents/{document['id']}/"
    memo = DocumentCategory.objects.get(slug="office-memorandum")
    changed = client.patch(url, {"category": memo.pk, "author": "Ravi", "title": "Pump approval"})
    assert changed.status_code == 200, changed.data
    assert changed.data["category_confidence"] is None
    with django_capture_on_commit_callbacks(execute=True):
        client.post(f"{url}reprocess/", {})
    detail = client.get(url).data
    assert (detail["category"], detail["author"], detail["title"]) == (memo.pk, "Ravi", "Pump approval")
    assert detail["reference"] == "AB/12/2026"
    assert client.patch(url, {"owner": 1, "source_path": "x", "current": 5}).data["source_path"] == ""


def test_versions(people, add, reader):
    client = people["hr_user"]
    document = add(client)
    url = f"/documents/{document['id']}/versions/"
    assert "identical to version 1" in add(client, url=url, expect=400)["detail"]
    add(client, b"Second text", url=url, note="Corrected")
    reader.error = ExtractionError("no")
    add(client, b"Third text", url=url)
    detail = get(client, f"/documents/{document['id']}/").data
    # The unreadable third version does not replace the second.
    assert (detail["current"], detail["latest"]["number"], detail["latest"]["status"]) == (2, 3, "failed")
    assert client.post(f"{V1}{url}3/make-current/").status_code == 400
    assert client.post(f"{V1}{url}1/make-current/").data["current"] == 1
    assert [row["number"] for row in get(client, url).data] == [3, 2, 1]


def test_delete_removes_files(people, add, settings, django_capture_on_commit_callbacks):
    document = add(people["hr_user"])
    with django_capture_on_commit_callbacks(execute=True):
        response = people["hr_user"].delete(f"{V1}/documents/{document['id']}/")
    assert response.status_code == 204
    assert not [path for path in settings.DOCUMENT_DIR.rglob("*") if path.is_file()]
    assert AuditLog.objects.get(action="document.deleted").target_label == "letter"


# ---------------------------------------------------------------- access


def titles(client, **query):
    return {row["title"] for row in get(client, "/documents/", **query).data["results"]}


def test_who_sees_what(people, add):
    hr, it = people["hr"], people["it"]
    add(people["hr_user"], b"1", "own.txt")
    add(people["hr_user"], b"2", "hr.txt", visibility="department", department=hr)
    add(
        people["hr_admin"],
        b"3",
        "shared.txt",
        visibility="department",
        department=hr,
        shared_departments=[it],
    )
    add(people["root"], b"4", "all.txt", visibility="organization")
    assert titles(people["hr_user"]) == {"own", "hr", "shared", "all"}
    assert titles(people["hr_admin"]) == {"hr", "shared", "all"}
    assert titles(people["it_user"]) == titles(people["it_admin"]) == {"shared", "all"}
    assert titles(people["root"]) == {"own", "hr", "shared", "all"}


def test_hidden_documents_are_closed_on_every_route(people, add):
    document = add(people["hr_user"], visibility="department", department=people["hr"])
    path, stranger = f"/documents/{document['id']}", people["it_admin"]
    parts = ["", "/versions"]
    parts += [f"/versions/1/{name}" for name in ("blocks", "outline", "file", "pages/1", "images/0001.png")]
    for part in parts:
        assert get(stranger, f"{path}{part}/").status_code == 404, part
    for part in ("reprocess/", "versions/", "versions/1/make-current/"):
        assert stranger.post(f"{V1}{path}/{part}", {}).status_code == 404, part
    assert stranger.patch(f"{V1}{path}/", {"title": "x"}).status_code == 404
    assert stranger.delete(f"{V1}{path}/").status_code == 404
    bulk = stranger.post(f"{V1}/documents/bulk/", {"documents": [document["id"]], "action": "delete"})
    assert bulk.data == {"changed": 0, "skipped": 1}


def test_readers_cannot_change(people, add):
    document = add(people["root"], visibility="organization")
    url = f"{V1}/documents/{document['id']}/"
    client = people["hr_admin"]
    assert client.get(url).data["can_edit"] is False
    assert client.patch(url, {"title": "x"}).status_code == 403
    assert client.delete(url).status_code == 403
    assert client.post(f"{url}reprocess/", {}).status_code == 403


def test_where_people_may_put_documents(people, add):
    hr, it = people["hr"], people["it"]
    for who, body in [
        ("hr_user", {"visibility": "organization"}),
        ("hr_user", {"visibility": "department", "department": it}),
        ("hr_user", {"visibility": "department"}),
        ("hr_user", {"visibility": "department", "department": hr, "shared_departments": [it]}),
        ("hr_admin", {"visibility": "department", "department": it}),
        ("hr_admin", {"visibility": "organization"}),
        ("root", {"visibility": "organization", "shared_departments": [it]}),
    ]:
        assert "visibility" in add(people[who], expect=400, **body), (who, body)
    document = add(people["hr_user"])
    url = f"{V1}/documents/{document['id']}/"
    assert people["hr_user"].patch(url, {"visibility": "organization"}).status_code == 400
    moved = people["hr_user"].patch(url, {"visibility": "department", "department": hr})
    assert moved.status_code == 200
    shared = people["hr_admin"].patch(url, {"shared_departments": [it]})
    assert shared.data["shared_department_names"] == ["IT"]
    # Leaving department visibility ends the sharing.
    hidden = people["hr_admin"].patch(url, {"visibility": "organization"})
    assert hidden.data["shared_departments"] == []


def test_former_members_lose_department_documents(people, add):
    add(people["hr_user"], visibility="department", department=people["hr"])
    user = User.objects.get(username="hr_user")
    user.department_id = people["it"]
    user.save()
    assert titles(people["hr_user"]) == set()


def test_filters(people, add):
    client = people["root"]
    add(client, TEXT, "pump letter.txt", tags=["pump"])
    add(client, b"a;b\n1;2\n", "table.csv", visibility="organization")
    assert titles(client, search="PUMP letter") == {"pump letter"}
    assert titles(client, search="pump%") == set()
    assert titles(client, type="spreadsheet") == titles(client, category="none") == {"table"}
    assert titles(client, tag="Pump") == {"pump letter"}
    assert titles(client, ordering="title", mine="true") == {"pump letter", "table"}
    assert get(client, "/documents/", status="nonsense").status_code == 400


# ---------------------------------------------------------------- bulk changes


def test_bulk(people, add, django_capture_on_commit_callbacks):
    client = people["hr_user"]
    ids = [add(client, bytes([65 + n]), f"{n}.txt")["id"] for n in range(3)]
    other = add(people["root"], visibility="organization")["id"]
    policy = DocumentCategory.objects.get(slug="policy").pk

    def bulk(**body):
        with django_capture_on_commit_callbacks(execute=True):
            return client.post(f"{V1}/documents/bulk/", {"documents": [*ids, other], **body}).data

    assert bulk(action="category", category=policy) == {"changed": 3, "skipped": 1}
    assert bulk(action="tag", tags=["x"]) == bulk(action="reprocess") == {"changed": 3, "skipped": 1}
    assert Document.objects.filter(category=policy, tags=["x"]).count() == 3
    assert "tags" in bulk(action="tag")
    assert bulk(action="delete") == {"changed": 3, "skipped": 1}
    assert Document.objects.count() == 1


# ---------------------------------------------------------------- categories and knowledge bases


def test_categories(people):
    root = people["root"]
    body = {"slug": "tender", "name": "Tender", "phrases": ["Bid  Opening", "bid opening"]}
    created = root.post(f"{V1}/document-categories/", body)
    assert created.status_code == 201 and created.data["phrases"] == ["bid opening"]
    assert people["hr_admin"].post(f"{V1}/document-categories/", body).status_code == 403
    assert get(people["hr_user"], "/document-categories/").status_code == 200


def test_knowledge_bases_never_widen_access(people, add):
    hr_admin, it_user = people["hr_admin"], people["it_user"]
    secret = add(people["hr_user"], b"s", "secret.txt", visibility="department", department=people["hr"])
    public = add(people["root"], b"p", "public.txt", visibility="organization")
    body = {"name": "Policies", "kind": "domain", "visibility": "organization", "department": people["hr"]}
    base = hr_admin.post(f"{V1}/knowledge-bases/", body)
    assert base.status_code == 201, base.data
    url = f"{V1}/knowledge-bases/{base.data['id']}/"
    added = hr_admin.post(f"{url}add/", {"documents": [secret["id"], public["id"], public["id"], 9999]})
    assert (added.data["document_count"], added.data["ready_count"]) == (2, 2)
    seen = it_user.get(url).data
    assert seen["document_count"] == 1 and seen["can_edit"] is False
    assert titles(it_user, knowledge_base=base.data["id"]) == {"public"}
    assert titles(hr_admin, not_in_knowledge_base=base.data["id"]) == set()
    # Someone who can't see a document can't add it either.
    mine = people["it_admin"].post(
        f"{V1}/knowledge-bases/", {"name": "IT", "visibility": "department", "department": people["it"]}
    )
    grabbed = people["it_admin"].post(
        f"{V1}/knowledge-bases/{mine.data['id']}/add/", {"documents": [secret["id"]]}
    )
    assert grabbed.data["document_count"] == 0
    assert get(hr_admin, f"/knowledge-bases/{mine.data['id']}/").status_code == 404
    removed = hr_admin.post(f"{url}remove/", {"documents": [secret["id"]]})
    assert removed.data["document_count"] == 1


def test_knowledge_base_rules(people, add):
    client = people["hr_admin"]
    body = {"name": "HR rules", "visibility": "department", "department": people["hr"]}
    assert people["hr_user"].post(f"{V1}/knowledge-bases/", body).status_code == 403
    first = client.post(f"{V1}/knowledge-bases/", body)
    assert first.status_code == 201
    assert "name" in client.post(f"{V1}/knowledge-bases/", body | {"name": "hr RULES"}).data
    for wrong in ({"department": people["it"]}, {"department": None, "visibility": "organization"}):
        assert client.post(f"{V1}/knowledge-bases/", body | {"name": "x"} | wrong).status_code == 400
    # Uploading straight into a knowledge base needs the right to change it.
    shared = {"visibility": "department", "department": people["hr"], "knowledge_bases": [first.data["id"]]}
    add(people["hr_user"], expect=400, **shared)
    add(client, **shared)
    assert KnowledgeBase.objects.get().documents.count() == 1
    assert client.delete(f"{V1}/knowledge-bases/{first.data['id']}/").status_code == 204
    assert Document.objects.count() == 1


def test_options_and_dashboard_follow_the_role(people, add):
    add(people["hr_user"])
    options = get(people["hr_user"], "/documents/options/").data
    assert options["visibilities"] == ["private", "department"] and not options["can_share"]
    assert [item["id"] for item in options["departments"]] == [people["hr"]]
    assert len(get(people["hr_admin"], "/documents/options/").data["departments"]) == 2
    assert get(people["hr_user"], "/dashboard/").data["documents"]["total"] == 1
    assert get(people["it_user"], "/dashboard/").data["documents"]["total"] == 0


def test_sample_collection_is_classified(tmp_path):
    """The built-in phrases recognize the sample documents."""
    from ai.documents.classify import classify
    from ai.documents.context import Context
    from ai.documents.extract import extract

    folder = samples.build(tmp_path / "samples")
    from importlib import import_module

    rules = [
        (row[0], row[3]) for row in import_module("apps.documents.migrations.0002_categories").CATEGORIES
    ]
    expected = {
        "network-losses-report.pdf": "technical-report",
        "flow-meter-quotations.xlsx": "comparative-statement",
        "internal-note.txt": "internal-note",
        "leave-policy.md": "policy",
    }
    for name, category in expected.items():
        (tmp_path / name).mkdir()
        context = Context(source=folder / name, output=tmp_path / name, work=tmp_path)
        extract(context, check_file(folder / name, name))
        assert classify(context.result.blocks, name, rules).category == category, name


def test_formats_cover_the_specification():
    wanted = "pdf doc docx txt rtf odt xls xlsx csv ods ppt pptx odp html xml json md png jpg tiff"
    assert set(wanted.split()) <= set(FORMATS)


@pytest.mark.django_db(transaction=True)
def test_database_refuses_a_department_document_without_department(make_user):
    from django.db import IntegrityError

    with pytest.raises(IntegrityError), transaction.atomic():
        Document.objects.create(title="x", owner=make_user(), visibility="department")
