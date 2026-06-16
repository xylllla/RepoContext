from pathlib import Path

from repo_context.index import RepoIndex
from repo_context.retrievers import make_retriever


def test_index_builds_chunks():
    root = Path(__file__).resolve().parents[1] / "examples" / "toy_repo"
    index = RepoIndex.build(root)
    assert len(index.chunks) >= 8
    assert any(c.symbol == "AuthService.login" for c in index.chunks)


def test_structure_retriever_returns_auth_context():
    root = Path(__file__).resolve().parents[1] / "examples" / "toy_repo"
    index = RepoIndex.build(root)
    retriever = make_retriever("structure", index)
    results = retriever.retrieve("How does login verify password?", top_k=3)
    symbols = {r.chunk.symbol for r in results}
    files = {r.chunk.file_path for r in results}
    assert "AuthService.login" in symbols or "auth.py" in files
