"""Let the tests import the backend package from the project folder."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture(autouse=True)
def no_real_state_files(monkeypatch, tmp_path):
    """Tests never read or write the real data/ files (usage counts, rate-limit marks)."""
    from backend import config
    from backend.audio import failover
    from backend.observability.usage import SarvamUsage

    monkeypatch.setattr(config, "GROQ_LIMITS_FILE", tmp_path / "groq_limits.json")
    monkeypatch.setattr(config, "SARVAM_USAGE_FILE", tmp_path / "usage.json")
    monkeypatch.setattr(failover, "_health", failover.SarvamHealth(SarvamUsage()))
