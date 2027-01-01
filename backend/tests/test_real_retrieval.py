"""Measures retrieval on the sample collection with the real models. Set AI_SERVICE_TEST_URL to enable:

MODEL_DIR=/models uv run uvicorn ai.retrieval.server:app --port 8100
"""

import os

import pytest

from ai.documents.blocks import section_trails
from ai.documents.context import Context
from ai.documents.extract import extract
from ai.documents.formats import check_file
from ai.documents.metadata import find_date, find_details
from ai.retrieval.client import EncoderClient
from ai.retrieval.planner import make_plan
from ai.retrieval.qdrant import QdrantClient
from apps.documents.models import Document, DocumentBlock, DocumentVersion
from apps.retrieval import indexing, services
from apps.retrieval.models import DocumentIndex
from apps.retrieval.search import Scope, retrieve

from . import samples
from .retrieval_questions import QUESTIONS

URL = os.environ.get("AI_SERVICE_TEST_URL")
pytestmark = [
    pytest.mark.encoder,
    pytest.mark.skipif(not URL, reason="AI_SERVICE_TEST_URL is not set"),
]


@pytest.fixture
def collection(make_user, settings, monkeypatch, tmp_path):
    """The sample files, read and indexed without the queue."""
    encoder, vectors = EncoderClient(URL), QdrantClient(settings.QDRANT_URL)
    monkeypatch.setattr(services, "encoder", lambda: encoder)
    monkeypatch.setattr(services, "vectors", lambda: vectors)
    name = encoder.info().collection
    vectors.drop_collection(name)
    user = make_user("ai_admin")
    folder = samples.build(tmp_path / "samples")
    # The photo has the same text as the scan, which would make the right answer ambiguous.
    for path in sorted(path for path in folder.iterdir() if path.suffix != ".png"):
        output = tmp_path / path.name
        output.mkdir()
        context = Context(source=path, output=output, work=output)
        extract(context, check_file(path, path.name))
        blocks = context.result.blocks
        details = find_details(blocks)
        document = Document.objects.create(
            title=path.stem.replace("-", " "),
            owner=user,
            visibility="organization",
            source_path=path.name,
            reference=details.get("reference", ""),
            document_date=find_date(details.get("document_date", "")),
        )
        document.current_version = DocumentVersion.objects.create(
            document=document, number=1, filename=path.name, format="txt", size_bytes=1, created_by=user
        )
        document.save()
        trails = section_trails(blocks)
        DocumentBlock.objects.bulk_create(
            DocumentBlock(
                version=document.current_version,
                position=position,
                section=trails[position],
                table=block.table.model_dump() if block.table else None,
                **{key: getattr(block, key) for key in ("kind", "level", "marker", "text", "page")},
            )
            for position, block in enumerate(blocks)
        )
    indexing.queue_outdated()
    indexing.run_pending()
    assert not DocumentIndex.objects.exclude(status="ready").exists()
    yield user
    vectors.drop_collection(name)


def test_questions_about_the_samples(collection):
    first = top = answerable = 0
    wrongly_answered, wrongly_refused = [], []
    for question, file, words in QUESTIONS:
        result = retrieve(collection, make_plan(question), Scope(), limit=10)
        best = result.hits[0]
        sources = [hit.passage for hit in result.relevant()[:5]]
        print(f"{best.relevance:.4f} {best.similarity:.2f} {best.passage.document.source_path} {question}")
        if file is None:
            if sources:
                wrongly_answered.append(question)
            continue
        answerable += 1
        files = file.split()
        first += best.passage.document.source_path in files
        found = any(p.document.source_path in files and words.lower() in p.text.lower() for p in sources)
        top += found
        if not found:
            wrongly_refused.append(question)
    print(f"right document first: {first}/{answerable}, answer among the sources: {top}/{answerable}")
    print("not found:", wrongly_refused, "\nsources although nothing fits:", wrongly_answered)
    assert first >= 0.8 * answerable
    assert top >= 0.9 * answerable
