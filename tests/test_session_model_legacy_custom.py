# encoding:utf-8
"""The flat ``custom`` provider must be selectable in a conversation.

``bot_type: "custom"`` with top-level ``custom_api_key`` / ``custom_api_base``
is still supported, but the conversation's model list only offered the entries
of ``custom_providers``, so on such a setup the picker opened empty.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

import pytest

import config as config_module
from config import Config
from models import model_catalog
from tests.test_session_model_catalog import _catalog_with

FLAT = {
    "bot_type": "custom",
    "custom_api_key": "sk-flat",
    "custom_api_base": "https://gateway.example/v1",
    "model": "main-model",
    "custom_providers": [],
}


@pytest.fixture(autouse=True)
def store(monkeypatch, tmp_path):
    monkeypatch.setattr(model_catalog, "_store_path", lambda: str(tmp_path / "models.json"))
    model_catalog._invalidate()
    yield
    model_catalog._invalidate()


def _chain(*links, enabled=True):
    return {"enabled": enabled, "chain": [{"provider": p, "model": m} for p, m in links]}


def _custom(overrides=None, base=FLAT):
    catalog = _catalog_with({**base, **(overrides or {})})
    return next((group for group in catalog if group["id"] == "custom"), None)


def test_the_active_flat_provider_offers_the_global_model():
    assert _catalog_with(FLAT) == [
        {"id": "custom", "label": {"zh": "自定义", "en": "Custom"}, "models": ["main-model"]}]


def test_it_is_offered_without_credentials_in_the_config_while_active():
    assert _custom({"custom_api_key": "", "custom_api_base": ""})["models"] == ["main-model"]


def test_fallback_models_of_the_same_provider_are_listed_once():
    group = _custom({"chat_fallback": _chain(
        ("custom", "backup-1"), ("openai", "gpt-other"), ("custom", " main-model "),
        ("custom:abc", "elsewhere"), ("custom", "backup-2"), ("custom", "backup-1"), ("custom", ""),
    )})
    assert group["models"] == ["main-model", "backup-1", "backup-2"]


@pytest.mark.parametrize("fallback", [
    _chain(("custom", "backup-1"), enabled=False),
    {"enabled": True},
    {"enabled": True, "chain": ["custom/backup-1", None]},
    "custom/backup-1",
    None,
])
def test_a_disabled_or_malformed_fallback_adds_nothing(fallback):
    assert _custom({"chat_fallback": fallback})["models"] == ["main-model"]


def test_the_users_catalog_is_offered_without_its_non_chat_models():
    model_catalog.save_catalog("custom", [
        {"name": "vendor/chat"},
        {"name": "vendor/embed", "capabilities": ["embedding"]},
    ])
    group = _custom({"chat_fallback": _chain(("custom", "vendor/chat"), ("custom", "backup-1"))})
    assert group["models"] == ["main-model", "vendor/chat", "backup-1"]


OTHER = {"bot_type": "deepseek", "deepseek_api_key": "sk-ds", "model": "deepseek-chat"}


@pytest.mark.parametrize("credential", [
    {"custom_api_base": "http://localhost:8000/v1"},
    {"custom_api_key": "sk-flat"},
])
def test_an_inactive_flat_provider_lists_only_its_own_models(credential):
    fallback = {"chat_fallback": _chain(("custom", "backup-1"))}
    assert _custom({**credential, **fallback}, OTHER)["models"] == ["backup-1"]
    # The global model belongs to the active provider, so nothing is left.
    assert _custom(credential, OTHER) is None


@pytest.mark.parametrize("key", ["", "YOUR API KEY"])
def test_an_unconfigured_inactive_flat_provider_is_not_offered(key):
    assert _custom({"custom_api_key": key, "chat_fallback": _chain(("custom", "backup-1"))}, OTHER) is None


def test_the_global_model_is_linkais_when_linkai_answers():
    group = _custom({"use_linkai": True, "linkai_api_key": "Link_x",
                     "chat_fallback": _chain(("custom", "backup-1"))})
    assert group["models"] == ["backup-1"]


def test_it_sits_beside_the_named_custom_providers():
    catalog = _catalog_with({**FLAT, "custom_providers": [
        {"id": "abc", "name": "Named", "api_base": "https://named.example/v1", "model": "named-model"}]})
    assert [(g["id"], g["models"]) for g in catalog] == [
        ("custom:abc", ["named-model"]), ("custom", ["main-model"])]


def test_a_catalogued_global_model_keeps_the_users_order():
    model_catalog.save_catalog("custom", [{"name": "vendor/chat"}, {"name": "main-model"}])
    assert _custom()["models"] == ["vendor/chat", "main-model"]


def test_a_task_can_name_its_model():
    from agent.task import model as task_model

    with patch.object(task_model, "available_models", return_value=_catalog_with(FLAT)):
        assert task_model.resolve("MAIN-MODEL") == ("custom", "main-model")


class _Gateway(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.seen.append((self.path, self.headers["Authorization"], body["model"]))
        reply = json.dumps({"choices": [{
            "index": 0, "finish_reason": "stop",
            "message": {"role": "assistant", "content": "hi from " + body["model"]}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)

    def log_message(self, *args):
        pass


@pytest.fixture
def gateway(monkeypatch):
    for name in ("http_proxy", "https_proxy", "all_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    server = HTTPServer(("127.0.0.1", 0), _Gateway)
    server.seen = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join()


@pytest.mark.parametrize("active", ["custom", "deepseek"])
def test_a_listed_model_can_be_pinned_and_answers(gateway, monkeypatch, tmp_path, active):
    """Pick a listed model through the settings API, then call it for real."""
    from agent.protocol.models import LLMRequest
    from agent.workspace import session_prefs
    from bridge.agent_bridge import AgentLLMModel
    from channel.web.api import sessions as sessions_api

    monkeypatch.setattr(config_module, "config", Config({
        **FLAT,
        "bot_type": active,
        "deepseek_api_key": "sk-ds",
        "custom_api_base": f"http://127.0.0.1:{gateway.server_port}/v1",
        "chat_fallback": _chain(("custom", "backup-1")),
    }))
    monkeypatch.setattr(session_prefs, "_store_file", lambda: str(tmp_path / "prefs.json"))
    monkeypatch.setattr(sessions_api, "_require_auth", lambda: None)

    group = next(g for g in sessions_api._session_model_catalog() if g["id"] == "custom")
    choice = {"provider": group["id"], "model": group["models"][-1]}
    assert choice == {"provider": "custom", "model": "backup-1"}

    monkeypatch.setattr(sessions_api.web, "header", lambda *a, **k: None)
    monkeypatch.setattr(sessions_api.web, "data", lambda: json.dumps(choice).encode())
    state = json.loads(sessions_api.SessionSettingsHandler().POST("s1"))
    assert state["status"] == "success"
    assert (state["model"]["provider"], state["model"]["model"], state["model"]["source"]) == (
        "custom", "backup-1", "session")

    prefs = session_prefs.get_prefs("s1")
    llm = AgentLLMModel(bridge=None)
    llm.set_session_override(prefs["provider"], prefs["model"])
    reply = llm.call(LLMRequest(messages=[{"role": "user", "content": "hello"}]))

    assert "hi from backup-1" in json.dumps(reply)
    assert gateway.seen == [("/v1/chat/completions", "Bearer sk-flat", "backup-1")]
