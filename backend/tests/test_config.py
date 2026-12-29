"""Settings pasted into a host's form still work."""

import pytest

from app.config import load_settings


@pytest.mark.parametrize("pasted", ["abc-123", " abc-123\n", '"abc-123"', "TAVILY_API_KEY=abc-123\r\n",
                                    "abc-123\nSESSION_SECRET=x", "SARVAM_API_KEY=no\nTAVILY_API_KEY=abc-123"])
def test_a_pasted_key_is_cleaned(pasted, monkeypatch, tmp_path):
    monkeypatch.setenv("TAVILY_API_KEY", pasted)
    settings = load_settings(tmp_path / "none.env")
    assert settings.tavily_api_key.get_secret_value() == "abc-123"
