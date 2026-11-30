# Shared test isolation.

from __future__ import annotations

import pytest

from rag.provider_health import shared_health


@pytest.fixture(autouse=True)
def _reset_shared_provider_health():
    """The process-wide cooldown state must never leak from one test into the next."""
    shared_health().reset()
    yield
    shared_health().reset()
