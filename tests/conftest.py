import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "Analysis" / "ee" / "reana"))


import pytest


@pytest.fixture
def http_tokens(monkeypatch):
    """Let the token go over plain http (the local test servers); production refuses it."""
    import records
    monkeypatch.setattr(records, "TOKEN_SCHEMES", ("https", "root", "http"))


def host_of(url):
    return url.split("://", 1)[1].split("/", 1)[0]
