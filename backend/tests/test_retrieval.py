"""Indexing, search, access and connections, with a predictable encoder and a real Qdrant."""

import pytest

from ai.retrieval.planner import make_plan
from apps.accounts.models import Department, User
from apps.documents.models import Document, DocumentBlock, DocumentVersion
from apps.retrieval import indexing, services, tasks
from apps.retrieval.models import DocumentIndex, GraphEntity, Passage
from apps.retrieval.search import Scope, retrieve

V1 = "/api/v1"


@pytest.fixture
def write(search_services, django_capture_on_commit_callbacks):
    """Creates a document that has been read, and indexes it."""

    def create(owner, title, text, *, index=True, **fields):
        fields = {"visibility": "organization"} | fields
        document = Document.objects.create(owner=owner, title=title, **fields)
        document.current_version = document.latest_version = add_version(document, text, owner)
        document.save()
        if index:
            with django_capture_on_commit_callbacks(execute=True):
                indexing.request_index(document.pk)
        return document

    return create


def add_version(document, text, owner):
    version = DocumentVersion.objects.create(
        document=document,
        number=document.versions.count() + 1,
        filename="a.txt",
        format="txt",
        size_bytes=1,
        sha256=str(document.pk) * 2,
        status="ready",
        processed_at="2026-01-01T00:00Z",
        created_by=owner,
    )
    section = []
    for position, line in enumerate(text.strip().split("\n")):
        heading = line.startswith("# ")
        section = [line[2:]] if heading else section
        DocumentBlock.objects.create(
            version=version,
            position=position,
            kind="heading" if heading else "paragraph",
            level=1 if heading else None,
            text=line.removeprefix("# "),
            page=position // 4 + 1,
            section=section,
        )
    return version


@pytest.fixture
def staff(make_user):
    """An administrator, and one user in each of two departments."""
    result = {"root": make_user("ai_admin")}
    for code in ("hr", "it"):
        result[code] = make_user(
            "user", code, department=Department.objects.create(code=code, name=code.upper())
        )
    return result


def find(user, query, scope=None, **options):
    return retrieve(user, make_plan(query), scope or Scope(), **options)


def found(user, query, scope=None, **options):
    return list(dict.fromkeys(hit.passage.document.title for hit in find(user, query, scope, **options).hits))


# ---------------------------------------------------------------- search


def test_search_finds_the_passage_with_its_place(staff, write, api):
    write(
        staff["root"],
        "Leave rules",
        "# Annual leave\nStaff receive thirty days.\n# Travel\nTravel by rail is paid.",
    )
    write(staff["root"], "Pump manual", "# Service\nCheck the bearings every month.")
    response = api("hr").post(f"{V1}/search/", {"query": "How many days of annual leave do staff receive?"})
    assert response.status_code == 200, response.data
    hit = response.data["hits"][0]
    assert (hit["title"], hit["section"], hit["page"]) == ("Leave rules", ["Annual leave"], 1)
    assert hit["text"] == "Staff receive thirty days." and hit["position"] == 1
    assert set(hit["found_by"]) == {"meaning", "words"} and hit["relevance"] > 0.5
    assert hit["is_relevant"] is True
    assert response.data["searched_documents"] == 2 and not response.data["notices"]


def test_search_never_shows_what_the_user_cannot_open(staff, write):
    hr, it = staff["hr"], staff["it"]
    secret = write(
        hr, "Salary plan", "Salaries rise by ten percent.", visibility="department", department=hr.department
    )
    write(hr, "Private draft", "Salaries of my dreams.", visibility="private")
    assert found(hr, "salaries") and "Private draft" in found(hr, "salaries")
    assert found(it, "salaries") == []
    assert found(staff["root"], "salaries")
    # A change of access works at once, without indexing again and in spite of the cache.
    secret.shared_departments.add(it.department)
    assert found(it, "salaries") == ["Salary plan"]
    secret.shared_departments.clear()
    assert found(it, "salaries") == []
    User.objects.filter(pk=hr.pk).update(department=it.department)
    assert "Salary plan" not in found(User.objects.get(pk=hr.pk), "salaries")


def test_the_database_decides_even_when_the_index_is_wrong(staff, write, monkeypatch):
    hidden = write(staff["hr"], "Hidden", "The code is swordfish.", visibility="private")
    write(staff["root"], "Open", "The code of conduct.")
    passage = Passage.objects.get(document=hidden)
    monkeypatch.setattr(
        type(services.vectors()),
        "search",
        lambda self, name, searches, limit: [[(passage.pk, 1.0)]] * len(searches),
    )
    assert find(staff["it"], "code swordfish").hits == []


def test_scope(staff, write, api):
    first = write(staff["root"], "A", "The valve is open.", document_date="2025-05-01")
    second = write(staff["root"], "B", "The valve is shut.", document_date="2026-05-01")
    base = (
        api("ai_admin").post(f"{V1}/knowledge-bases/", {"name": "Valves", "visibility": "organization"}).data
    )
    api("ai_admin").post(f"{V1}/knowledge-bases/{base['id']}/add/", {"documents": [second.pk]})
    user = staff["it"]
    assert set(found(user, "valve")) == {"A", "B"}
    assert found(user, "valve", Scope(knowledge_bases=[base["id"]])) == ["B"]
    assert found(user, "valve", Scope(documents=[first.pk])) == ["A"]
    assert found(user, "valve", Scope(date_from="2026-01-01")) == ["B"]
    # A knowledge base that the user can't see gives nothing, instead of being ignored.
    api("ai_admin").patch(
        f"{V1}/knowledge-bases/{base['id']}/",
        {"visibility": "department", "department": staff["hr"].department_id},
    )
    assert found(user, "valve", Scope(knowledge_bases=[base["id"]])) == []


def test_codes_abbreviations_and_question_parts(staff, write):
    write(staff["root"], "Letter 118", "The pump is approved.", reference="MWA/ENG/2026/118")
    write(staff["root"], "Letter 119", "The pump is approved.", reference="MWA/ENG/2026/119")
    write(staff["root"], "Guide", "The Statement of Requirements (SOR) comes first.")
    write(staff["root"], "Annex", "The statement of requirements lists quantities.")
    assert found(staff["it"], "what does mwa-eng-2026-119 say about the pump")[0] == "Letter 119"
    assert "Annex" in found(staff["it"], "SOR")
    titles = found(staff["it"], "Which pump is approved and what lists the quantities?")
    assert "Annex" in titles[:3] and "Letter 118" in titles


def test_search_gets_by_without_the_ai_service(staff, write, search_services, api):
    write(staff["root"], "Notes", "The valve is open.")
    services.model_info()
    search_services.down = {"embed"}
    result = find(staff["it"], "valve")
    assert [hit.found_by for hit in result.hits] == [["words"]] and "exact words" in result.notices[0]
    search_services.down = {"embed", "rerank"}
    assert find(staff["it"], "open valve").hits[0].relevance is None
    search_services.down = set()
    assert not find(staff["it"], "valve").notices  # the reduced result was not cached


def test_search_reports_that_it_is_down(staff, write, api, monkeypatch):
    write(staff["root"], "Notes", "The valve is open.")

    def down():
        raise indexing.ServiceError("no")

    monkeypatch.setattr(services, "vectors", down)
    response = api("it").post(f"{V1}/search/", {"query": "valve"})
    assert response.status_code == 503 and "System health" in response.data["detail"]


def test_repeated_searches_use_the_cache_until_something_changes(staff, write, search_services):
    write(staff["root"], "One", "The valve is open.")
    search_services.calls.clear()
    assert find(staff["it"], "valve").hits and find(staff["it"], "valve").hits
    assert search_services.calls.count("embed") == 1
    write(staff["root"], "Two", "Another valve.")
    assert set(found(staff["it"], "valve")) == {"One", "Two"}


# ---------------------------------------------------------------- keeping the index up to date


def points():
    return services.vectors().count(services.model_info().collection)


def test_new_versions_renames_and_deletion(staff, write, api, django_capture_on_commit_callbacks):
    document = write(staff["root"], "Rules", "# A\nOld text.\n# B\nMore old text.")
    assert points() == 2
    document.current_version = add_version(document, "New text.", staff["root"])
    document.save()
    with django_capture_on_commit_callbacks(execute=True):
        indexing.request_index(document.pk)
    assert points() == 1 and Passage.objects.get().text == "New text."
    client = api("ai_admin")
    with django_capture_on_commit_callbacks(execute=True):
        client.post(f"{V1}/documents/{document.pk}/versions/1/make-current/")
    assert points() == 2 and found(staff["it"], "old")
    with django_capture_on_commit_callbacks(execute=True):
        client.patch(f"{V1}/documents/{document.pk}/", {"title": "Statutes", "reference": "S/1/2"})
    assert Passage.objects.first().context.startswith("Statutes (S/1/2)")
    detail = client.get(f"{V1}/documents/{document.pk}/").data
    assert detail["search_index"] == {"status": "ready", "error": "", "passages": 2, "is_partial": False}
    with django_capture_on_commit_callbacks(execute=True):
        client.delete(f"{V1}/documents/{document.pk}/")
    assert points() == 0 and found(staff["it"], "old") == []


def test_indexing_waits_while_a_service_is_down(staff, write, search_services):
    services.model_info()
    search_services.down = {"embed"}
    document = write(staff["root"], "Notes", "The valve is open.")
    index = DocumentIndex.objects.get(document=document)
    assert index.status == "queued" and "down" in index.error
    search_services.down = set()
    tasks.check()
    index.refresh_from_db()
    assert (index.status, index.error, index.passage_count) == ("ready", "", 1)


def test_check_finds_what_was_never_indexed_or_has_another_model(staff, write, search_services):
    document = write(staff["root"], "Notes", "The valve is open.", index=False)  # as after an upgrade
    tasks.check()
    assert found(staff["it"], "valve") == ["Notes"]
    DocumentIndex.objects.filter(document=document).update(embedding_model="older")
    assert indexing.queue_outdated() == 1
    DocumentIndex.objects.update(status="running", updated_at="2026-01-01T00:00Z")  # its worker died
    assert indexing.queue_outdated() == 1 and indexing.run_pending() == 1
    assert indexing.queue_outdated() == 0


def test_an_outdated_run_stores_nothing(staff, write, search_services):
    document = write(staff["root"], "Notes", "The valve is open.")
    index = DocumentIndex.objects.get(document=document)
    DocumentIndex.objects.filter(pk=index.pk).update(revision=index.revision + 1, status="queued")
    before = list(Passage.objects.values_list("pk", flat=True))
    indexing.index_document(index)
    assert list(Passage.objects.values_list("pk", flat=True)) == before
    assert DocumentIndex.objects.get(pk=index.pk).status == "queued"


def test_rebuild_and_status(staff, write, api, search_services, django_capture_on_commit_callbacks):
    write(staff["root"], "Notes", "The valve is open.")
    services.vectors().drop_collection(services.model_info().collection)
    assert found(staff["it"], "another valve") == []
    tasks.check()  # as after restoring the database without the vectors
    assert found(staff["it"], "a third valve") == ["Notes"]
    services.vectors().drop_collection(services.model_info().collection)
    client = api("ai_admin")
    assert api("it").post(f"{V1}/search-index/").status_code == 403
    assert client.post(f"{V1}/search-index/").status_code == 202
    data = client.get(f"{V1}/search-index/").data
    assert (data["indexed"], data["waiting"], data["passages"], data["vectors"]) == (1, 0, 1, 1)
    assert data["problems"] == [] and data["embedding_model"] == search_services.name


# ---------------------------------------------------------------- connections


@pytest.fixture
def policies(staff, write):
    old = write(
        staff["root"], "Travel policy 2023", "The allowance is 800 rupees.", reference="HR/POL/2023/4"
    )
    new = write(
        staff["root"],
        "Travel policy 2026",
        "This supersedes HR/POL/2023/4.\nThe allowance is 1200 rupees. The Lakeside Pumping Station is exempt.",
        reference="HR/POL/2026/9",
    )
    note = write(
        staff["root"],
        "Station note",
        "At the Lakeside Pumping Station, HR/POL/2026/9 applies.\nWork goes on.",
    )
    return old, new, note


def connections_of(client, document):
    response = client.get(f"{V1}/documents/{document.pk}/connections/")
    assert response.status_code == 200
    return response.data


def test_references_in_both_directions(policies, api):
    old, new, note = policies
    data = connections_of(api("it"), new)
    (link,) = data["mentions"]
    assert (link["kind"], link["documents"][0]["id"], link["page"]) == ("supersedes", old.pk, 1)
    assert [(item["kind"], item["document"]["id"]) for item in data["mentioned_by"]] == [
        ("references", note.pk)
    ]
    assert [item["label"] for item in data["entities"]] == ["Lakeside Pumping Station"]
    assert data["entities"][0]["document_count"] == 2


def test_connections_do_not_reveal_hidden_documents(policies, staff, api):
    old, new, note = policies
    Document.objects.filter(pk__in=[old.pk, note.pk]).update(visibility="private")
    data = connections_of(api("it"), new)
    # The number is in a text the user can read. That a document has it, they don't learn.
    assert data["mentions"][0]["target"] == "HR/POL/2023/4" and data["mentions"][0]["documents"] == []
    assert data["mentioned_by"] == [] and data["entities"][0]["document_count"] == 1
    assert api("it").get(f"{V1}/documents/{old.pk}/connections/").status_code == 404
    assert api("it").get(f"{V1}/entities/").data["count"] == 0
    entity = GraphEntity.objects.get(label="Lakeside Pumping Station")
    seen = api("it").get(f"{V1}/entities/{entity.pk}/mentions/").data
    assert [item["title"] for item in seen["documents"]] == ["Travel policy 2026"]
    Document.objects.filter(pk=new.pk).update(visibility="private")
    assert api("it").get(f"{V1}/entities/{entity.pk}/mentions/").status_code == 404


def test_superseded_documents_come_after_their_replacement(policies, staff):
    result = find(staff["it"], "allowance rupees")
    assert [hit.passage.document.title for hit in result.hits][:2] == [
        "Travel policy 2026",
        "Travel policy 2023",
    ]
    assert result.hits[1].superseded_by["reference"] == "HR/POL/2026/9"
    assert found(staff["it"], "allowance in HR/POL/2023/4")[0] == "Travel policy 2023"


def test_graph_search_follows_links_and_names(policies, staff):
    result = find(staff["it"], "What supersedes HR/POL/2023/4?")
    via = {hit.passage.document.title: hit.via for hit in result.hits if hit.via}
    assert "States the connection" in via["Travel policy 2026"]
    result = find(staff["it"], "Which documents are about the Lakeside Pumping Station?")
    assert {hit.passage.document.title for hit in result.hits if "Mentions" in hit.via} == {
        "Travel policy 2026",
        "Station note",
    }
    only = Scope(documents=[policies[2].pk])
    assert set(found(staff["it"], "Which documents does it supersede?", only)) <= {"Station note"}


def test_titles_resolve_links_without_a_number(staff, write, api):
    write(staff["root"], "Order", "This order replaces the Canteen Price List of last year.")
    later = write(staff["root"], "Canteen price list", "Tea costs 10 rupees.")
    assert connections_of(api("it"), later)["mentioned_by"][0]["kind"] == "supersedes"
    assert find(staff["it"], "tea costs").hits[0].superseded_by["title"] == "Order"


def test_entities(policies, api):
    client = api("it")
    rows = client.get(f"{V1}/entities/", {"search": "lakeside"}).data
    assert rows["count"] == 1 and rows["results"][0]["document_count"] == 2
    assert client.get(f"{V1}/entities/", {"kind": "term"}).data["count"] == 0
    Document.objects.all().delete()
    tasks.housekeeping()
    assert GraphEntity.objects.count() == 0


def test_similar_documents(staff, write, api):
    text = "The pump at the station delivers treated water to the northern districts."
    first = write(staff["root"], "Pump north", text)
    write(staff["root"], "Pump north copy", text + " Daily.")
    write(staff["root"], "Canteen", "Tea and lunch are served at noon in the hall.")
    write(staff["hr"], "Pump north secret", text, visibility="private")
    data = connections_of(api("it"), first)
    assert [item["title"] for item in data["similar"]] == ["Pump north copy"]
