from pathlib import Path
from types import SimpleNamespace

from opspilot.retrieval import chunk_markdown, reciprocal_rank_fusion


def test_long_section_has_overlap_and_keeps_heading(tmp_path: Path) -> None:
    path = tmp_path / "RB-99.md"
    path.write_text("# Root\n## Diagnosis\n" + " ".join(f"word{i}" for i in range(30)))
    chunks = chunk_markdown(path, max_words=20, overlap_words=5)
    assert len(chunks) == 2
    assert chunks[0].heading == chunks[1].heading == "Diagnosis"
    assert chunks[0].body.split()[-5:] == chunks[1].body.split()[:5]
    assert all(chunk.source_id == "RB-99" for chunk in chunks)


def test_rrf_rewards_documents_found_by_both_searches() -> None:
    a, b, c = (SimpleNamespace(id=i) for i in (1, 2, 3))
    ranked = reciprocal_rank_fusion([a, b], [c, b])
    assert [row.id for row in ranked] == [2, 1, 3]


def _chunk_session():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    from opspilot.storage import KnowledgeChunk

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    KnowledgeChunk.__table__.create(engine)
    session = Session(engine)
    session.add_all(
        [
            KnowledgeChunk(
                source_id="RB-1",
                source_type="runbook",
                heading="Payment errors",
                body="Check the gateway 5xx rate and roll back the latest deploy.",
            ),
            KnowledgeChunk(
                source_id="RB-2",
                source_type="runbook",
                heading="Backup failures",
                body="A backup job failed because the disk is full.",
            ),
            KnowledgeChunk(
                source_id="INC-1",
                source_type="incident",
                heading="Checkout outage",
                body="Payment requests returned errors after a deploy.",
            ),
        ]
    )
    session.commit()
    return session


def test_bm25_weights_headings_and_filters_by_source_type() -> None:
    from opspilot.retrieval import bm25_search

    with _chunk_session() as session:
        ranked = [row.source_id for row in bm25_search(session, "payment errors")]
        # Both chunks mention the terms; the runbook has them in its heading,
        # which counts three times, so it ranks first. The backup runbook has
        # neither term and is not returned at all.
        assert ranked == ["RB-1", "INC-1"]
        only_incidents = bm25_search(session, "payment errors", source_type="incident")
        assert [row.source_id for row in only_incidents] == ["INC-1"]
        assert bm25_search(session, "kubernetes", limit=5) == []
        assert [row.source_id for row in bm25_search(session, "payment errors", limit=1)] == [
            "RB-1"
        ]


def test_bm25_on_empty_corpus_returns_nothing() -> None:
    from sqlalchemy import delete

    from opspilot.retrieval import bm25_search
    from opspilot.storage import KnowledgeChunk

    with _chunk_session() as session:
        session.execute(delete(KnowledgeChunk))
        session.commit()
        assert bm25_search(session, "payment errors") == []


def test_unknown_mode_is_rejected_before_any_search(monkeypatch) -> None:
    import pytest

    from opspilot import retrieval

    def fail(*_args, **_kwargs):
        raise AssertionError("no search should run for an unknown mode")

    for name in ("lexical_search", "bm25_search", "vector_search"):
        monkeypatch.setattr(retrieval, name, fail)
    with pytest.raises(ValueError, match="Unknown retrieval mode"):
        retrieval.search(SimpleNamespace(), "payment errors", mode="semantic")


def test_search_runs_only_the_searches_its_mode_uses(monkeypatch) -> None:
    from opspilot import retrieval

    a, b, c = (
        SimpleNamespace(id=i, source_id=f"RB-{i}", source_type="runbook", heading="h", body="b")
        for i in (1, 2, 3)
    )
    calls: list[str] = []

    def fake(name, rows):
        def run(*_args, **_kwargs):
            calls.append(name)
            return rows

        return run

    monkeypatch.setattr(retrieval, "lexical_search", fake("lexical", [c]))
    monkeypatch.setattr(retrieval, "bm25_search", fake("bm25", [a, b]))
    monkeypatch.setattr(retrieval, "vector_search", fake("vector", [c, b]))
    expected = {
        "lexical": (["lexical"], [3]),
        "bm25": (["bm25"], [1, 2]),
        "vector": (["vector"], [3, 2]),
        "hybrid": (["bm25", "vector"], [2, 1, 3]),
    }
    for mode, (searches, ids) in expected.items():
        calls.clear()
        results = retrieval.search(SimpleNamespace(), "q", mode=mode)
        assert calls == searches, mode
        assert [row["chunk_id"] for row in results] == ids, mode
        assert set(results[0]) == {"source_id", "source_type", "heading", "body", "chunk_id"}


def test_rerank_reorders_fused_results_by_cross_encoder_score(monkeypatch) -> None:
    from opspilot import retrieval

    a, b, c = (
        SimpleNamespace(id=i, source_id=f"RB-{i}", source_type="runbook", heading=f"h{i}", body="b")
        for i in (1, 2, 3)
    )
    monkeypatch.setattr(retrieval, "bm25_search", lambda *_a, **_k: [a, b])
    monkeypatch.setattr(retrieval, "vector_search", lambda *_a, **_k: [c, b])
    seen: list[list[str]] = []

    class FakeReranker:
        def rerank(self, query, documents):
            seen.append(list(documents))
            return [{"h2. b": 0.1, "h1. b": 0.2, "h3. b": 0.9}[doc] for doc in documents]

    monkeypatch.setattr(retrieval, "_reranker", lambda: FakeReranker())
    results = retrieval.search(SimpleNamespace(), "q", mode="rerank", limit=2)
    assert seen == [["h2. b", "h1. b", "h3. b"]]  # fused order goes to the cross-encoder
    assert [row["chunk_id"] for row in results] == [3, 1]
