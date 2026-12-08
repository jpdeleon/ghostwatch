"""Existing OAuth login is supported without weakening explicit credential failures."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import calibrate_classifier as calibration  # noqa: E402

import ghostwatch.config as config  # noqa: E402


@pytest.fixture
def fake_ee(tmp_path, monkeypatch):
    calls = []
    credentials = SimpleNamespace(quota_project_id="registered-test-project")
    ee = SimpleNamespace(
        data=SimpleNamespace(get_persistent_credentials=lambda: credentials),
        ServiceAccountCredentials=lambda email, path: (email, path),
        Initialize=lambda **kwargs: calls.append(kwargs),
    )
    monkeypatch.setitem(sys.modules, "ee", ee)
    monkeypatch.setattr(calibration, "DEFAULT_EE_KEY", tmp_path / "missing-key.json")
    monkeypatch.delenv("GHOSTWATCH_EE_KEY", raising=False)
    monkeypatch.setattr(
        config, "get_settings", lambda: SimpleNamespace(gee_project="your-gee-project-id")
    )
    return ee, credentials, calls


def test_local_oauth_uses_the_registered_project_without_a_service_key(fake_ee):
    ee, credentials, calls = fake_ee
    assert calibration.init_gee() is ee
    assert calls == [{"credentials": credentials, "project": "registered-test-project"}]


def test_explicit_missing_key_does_not_silently_switch_to_oauth(fake_ee, tmp_path, monkeypatch):
    monkeypatch.setenv("GHOSTWATCH_EE_KEY", str(tmp_path / "missing.json"))
    with pytest.raises(FileNotFoundError):
        calibration.init_gee()
    assert fake_ee[2] == []


def test_explicit_service_key_and_project_override(fake_ee, tmp_path, monkeypatch):
    key = tmp_path / "key.json"
    key.write_text(
        json.dumps({"client_email": "test@example.invalid", "project_id": "key-project"})
    )
    monkeypatch.setenv("GHOSTWATCH_EE_KEY", str(key))
    monkeypatch.setattr(
        config, "get_settings", lambda: SimpleNamespace(gee_project="approved-project")
    )
    calibration.init_gee()
    assert fake_ee[2] == [
        {"credentials": ("test@example.invalid", str(key)), "project": "approved-project"}
    ]


def test_service_failure_is_not_retried_under_a_different_identity(fake_ee, monkeypatch):
    ee, _, _ = fake_ee
    calls = []

    def denied(**kwargs):
        calls.append(kwargs)
        raise RuntimeError("permission denied")

    monkeypatch.setattr(ee, "Initialize", denied)
    with pytest.raises(RuntimeError, match="permission denied"):
        calibration.init_gee()
    assert len(calls) == 1
