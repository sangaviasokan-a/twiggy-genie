"""LLM client configuration tests (no network calls)."""
from __future__ import annotations

from app.agent import llm


def test_offline_by_default():
    """The test environment sets LLM_PROVIDER=offline, so no client is built."""
    assert llm.build_client() is None


def test_gemini_uses_google_ai_studio_openai_endpoint(monkeypatch):
    monkeypatch.setattr(llm.settings, "llm_provider", "gemini")
    monkeypatch.setattr(llm.settings, "llm_api_key", "test-key")
    monkeypatch.setattr(llm.settings, "llm_model", "")

    client = llm.build_client()
    assert client is not None
    assert client.provider == "gemini"
    assert client.base_url == "https://generativelanguage.googleapis.com/v1beta/openai"
    # empty LLM_MODEL falls back to the provider default, not an OpenAI model name
    assert client.model == "gemini-2.5-flash"


def test_explicit_model_overrides_the_default(monkeypatch):
    monkeypatch.setattr(llm.settings, "llm_provider", "gemini")
    monkeypatch.setattr(llm.settings, "llm_api_key", "test-key")
    monkeypatch.setattr(llm.settings, "llm_model", "gemini-3.5-flash")
    assert llm.build_client().model == "gemini-3.5-flash"


def test_openai_default_model(monkeypatch):
    monkeypatch.setattr(llm.settings, "llm_provider", "openai")
    monkeypatch.setattr(llm.settings, "llm_api_key", "test-key")
    monkeypatch.setattr(llm.settings, "llm_model", "")
    assert llm.build_client().model == "gpt-4o-mini"


def test_unknown_provider_raises(monkeypatch):
    monkeypatch.setattr(llm.settings, "llm_provider", "martian-llm")
    monkeypatch.setattr(llm.settings, "llm_api_key", "test-key")
    monkeypatch.setattr(llm.settings, "llm_model", "x")
    import pytest
    with pytest.raises(llm.LLMError):
        llm.build_client()


def test_tool_specs_match_the_eight_tools():
    specs = llm.openai_tool_specs()
    assert len(specs) == 8
    assert {s["name"] for s in specs} == {
        "search_restaurants", "get_menu", "add_to_cart", "view_cart",
        "preview_order", "place_order", "track_order", "cancel_order",
    }
    for spec in specs:
        assert spec["parameters"]["type"] == "object"
