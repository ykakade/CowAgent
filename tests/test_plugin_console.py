# encoding:utf-8
"""The console's plugin endpoints and the approval rules behind them."""

import json
import re
import textwrap
from pathlib import Path
from urllib.parse import urlencode

import pytest
import web

import agent.plugin as plugin_api
from agent.plugin.context import EVENTS
from agent.plugin.host import PermissionsNotApproved, PluginHost
from agent.plugin.manifest import KNOWN_PERMISSIONS
from channel.web.api import plugins as plugins_api
from tests.test_web_i18n_key_coverage import _locale_blocks

PLUGINS_JS = Path(plugins_api.__file__).parents[1] / "static/js/views/plugins.js"

MANIFEST = """
id: guard
name: Guard
version: 1.2.0
permissions: [hook.modify, network]
config:
  greeting: hello
  limit: {default: 3, title: Limit, description: How many}
  ratio: 0.5
  strict: false
  rules: {default: [a]}
  api_key: ""
"""

CODE = """
def before(ev):
    ev.refused = None

def ended(ev):
    pass

def apply(ctx):
    ctx.on("tool.before", before, modify=True)
    ctx.on("message.in", ended, channel="web")
    ctx.command("greet", lambda args, ev: ctx.config["greeting"])
"""


@pytest.fixture
def host(tmp_path, monkeypatch):
    h = PluginHost(builtin_dir=tmp_path / "builtin", user_dir=tmp_path / "user",
                   state_file=tmp_path / "plugins.json")
    h.loaded = True
    monkeypatch.setattr(plugin_api, "_host", h)
    monkeypatch.setattr(plugins_api, "_require_auth", lambda: None)
    yield h
    h._pool.shutdown(wait=False)


@pytest.fixture
def guard(host):
    return write_plugin(host.user_dir / "guard")


@pytest.fixture
def api():
    from channel.web.web_channel import build_app

    app = build_app()

    def call(method, route, body=None, **query):
        url = "/api/plugins" + route + ("?" + urlencode(query) if query else "")
        response = app.request(url, method=method, data=json.dumps(body) if body is not None else None)
        assert response.status.startswith("200"), response.status
        return json.loads(response.data)

    return call


def write_plugin(directory, manifest=MANIFEST, code=CODE):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "plugin.yaml").write_text(textwrap.dedent(manifest), encoding="utf-8")
    (directory / "__init__.py").write_text(textwrap.dedent(code), encoding="utf-8")
    return directory


def enable(api):
    data = api("POST", "/guard/enable", {"permissions": ["hook.modify", "network"]})
    assert data["status"] == "success", data
    return data["plugin"]


# -- list and detail -----------------------------------------------------------

def test_list_finds_plugins_and_leaves_them_off(api, host, guard):
    data = api("GET", "")
    assert data["directory"] == str(host.user_dir)
    (row,) = data["plugins"]
    assert (row["id"], row["name"], row["version"], row["enabled"]) == ("guard", "Guard", "1.2.0", False)
    assert row["permissions"] == ["hook.modify", "network"]
    assert row["hooks"] == []


def test_enabled_plugin_reports_each_hook(api, guard):
    api("GET", "")
    plugin = enable(api)
    assert plugin["hooks"] == [
        {"event": "tool.before", "modify": True, "channel": "", "handler": "before"},
        {"event": "message.in", "modify": False, "channel": "web", "handler": "ended"},
    ]
    assert plugin["provides"]["commands"] == ["greet"]
    assert plugin["entry"] == "__init__.py"


def test_unknown_plugin_is_an_error(api, host):
    for method, path in (("GET", "/nope"), ("DELETE", "/nope"), ("POST", "/nope/enable"),
                         ("PUT", "/nope/config"), ("GET", "/nope/source")):
        data = api(method, path)
        assert data["status"] == "error" and "not found" in data["message"], (method, path)


def test_every_endpoint_needs_the_owner_login(host, guard, monkeypatch):
    from channel.web.web_channel import build_app

    def refuse():
        raise web.HTTPError("401 Unauthorized", {}, "{}")

    monkeypatch.setattr(plugins_api, "_require_auth", refuse)
    host.discover()
    app = build_app()
    for method, path in (("GET", ""), ("GET", "/guard"), ("DELETE", "/guard"), ("POST", "/guard/enable"),
                         ("POST", "/guard/disable"), ("POST", "/guard/reload"), ("PUT", "/guard/config"),
                         ("GET", "/guard/source")):
        assert app.request("/api/plugins" + path, method=method).status.startswith("401"), (method, path)
    assert not host.records["guard"].enabled
    assert guard.is_dir()


# -- approval ------------------------------------------------------------------

def test_enable_refuses_permissions_the_owner_was_not_shown(api, host, guard):
    data = api("POST", "/guard/enable", {"permissions": ["hook.modify"]})
    assert data["code"] == "permissions_not_approved"
    assert data["missing"] == ["network"]
    assert data["plugin"]["permissions"] == ["hook.modify", "network"]
    assert host.hooks == {}
    assert not host.state_path.exists()


def test_enable_checks_the_manifest_on_disk_not_the_one_listed(api, host, guard):
    api("GET", "")
    write_plugin(guard, MANIFEST.replace("network]", "network, shell]"))
    data = api("POST", "/guard/enable", {"permissions": ["hook.modify", "network"]})
    assert data["missing"] == ["shell"]
    assert not host.records["guard"].enabled


def test_reload_asks_only_for_what_is_new(api, host, guard):
    enable(api)
    write_plugin(guard, code=CODE.replace('"greet"', '"hi"'))
    assert api("POST", "/guard/reload")["plugin"]["provides"]["commands"] == ["hi"]

    write_plugin(guard, MANIFEST.replace("network]", "network, shell]"))
    data = api("POST", "/guard/reload")
    assert data["missing"] == ["shell"]
    assert data["plugin"]["new_permissions"] == ["shell"]
    assert "hi" in host.commands, "a refused reload must leave the running plugin alone"

    data = api("POST", "/guard/reload", {"permissions": ["hook.modify", "network", "shell"]})
    assert data["status"] == "success"
    assert data["plugin"]["new_permissions"] == []


def test_reload_does_not_switch_a_plugin_on(api, host, guard):
    data = api("POST", "/guard/reload", {"permissions": ["hook.modify", "network"]})
    assert data["status"] == "error"
    assert not host.records["guard"].enabled


def test_the_slash_command_path_is_not_asked(host, guard):
    assert host.enable("guard") == (True, "")
    write_plugin(guard, MANIFEST.replace("network]", "network, shell]"))
    assert host.reload("guard") == (True, "")
    host.disable("guard")
    with pytest.raises(PermissionsNotApproved):
        host.enable("guard", approved=[])


# -- lifecycle -----------------------------------------------------------------

def test_disable_and_remove(api, host, guard):
    enable(api)
    assert api("POST", "/guard/disable")["plugin"]["enabled"] is False
    assert host.hooks == {}
    assert api("DELETE", "/guard")["status"] == "success"
    assert not guard.exists()
    assert api("GET", "")["plugins"] == []


def test_builtin_plugin_cannot_be_removed(api, host):
    directory = write_plugin(host.builtin_dir / "guard")
    host.discover()
    data = api("DELETE", "/guard")
    assert data["status"] == "error" and "built in" in data["message"]
    assert directory.is_dir()


def test_a_plugin_that_fails_to_start_is_returned_with_its_error(api, guard):
    write_plugin(guard, code="def apply(ctx):\n    raise RuntimeError('no luck')\n")
    data = api("POST", "/guard/enable", {"permissions": ["hook.modify", "network"]})
    assert data["status"] == "error"
    assert data["plugin"]["enabled"] is False
    assert "no luck" in data["plugin"]["error"]


# -- config --------------------------------------------------------------------

def fields(plugin):
    return {f["key"]: f for f in plugin["config"]}


def test_config_fields_carry_type_default_and_value(api, host, guard):
    host.discover()
    config = fields(api("GET", "/guard")["plugin"])
    assert {k: f["type"] for k, f in config.items()} == {
        "greeting": "string", "limit": "integer", "ratio": "number",
        "strict": "boolean", "rules": "json", "api_key": "string"}
    assert config["limit"]["title"] == "Limit"
    assert config["limit"]["value"] == config["limit"]["default"] == 3
    assert config["api_key"]["secret"] and config["api_key"]["is_set"] is False


def test_saved_config_reaches_the_running_plugin(api, host, guard):
    enable(api)
    data = api("PUT", "/guard/config", {"values": {"greeting": "hey", "limit": 5}})
    assert fields(data["plugin"])["greeting"]["overridden"] is True
    assert plugin_api.dispatch_command("/greet") == "hey"

    data = api("PUT", "/guard/config", {"reset": ["greeting"]})
    assert fields(data["plugin"])["greeting"]["overridden"] is False
    assert fields(data["plugin"])["limit"]["value"] == 5
    assert plugin_api.dispatch_command("/greet") == "hello"


def test_config_of_a_plugin_that_is_off_does_not_start_it(api, host, guard):
    host.discover()
    data = api("PUT", "/guard/config", {"values": {"limit": 9}})
    assert data["status"] == "success"
    assert data["plugin"]["enabled"] is False
    assert host.saved_config("guard") == {"limit": 9}


def test_secrets_never_leave_the_server(api, host, guard):
    host.discover()
    data = api("PUT", "/guard/config", {"values": {"api_key": "sk-very-secret"}})
    assert fields(data["plugin"])["api_key"]["is_set"] is True
    assert "sk-very-secret" not in json.dumps([data, api("GET", ""), api("GET", "/guard")])
    assert host.saved_config("guard") == {"api_key": "sk-very-secret"}


@pytest.mark.parametrize("values", [
    {"limit": "5"}, {"limit": True}, {"limit": 1.5}, {"ratio": float("nan")},
    {"strict": "false"}, {"greeting": None}, {"unknown": 1},
])
def test_bad_config_saves_nothing(api, host, guard, values):
    host.discover()
    data = api("PUT", "/guard/config", {"values": {"rules": ["b"], **values}})
    assert data["status"] == "error"
    assert host.saved_config("guard") == {}


def test_config_save_does_not_start_code_with_new_permissions(api, host, guard):
    enable(api)
    write_plugin(guard, MANIFEST.replace("network]", "network, shell]"))
    api("GET", "")  # the list picks up the new manifest
    data = api("PUT", "/guard/config", {"values": {"limit": 7}})
    assert data["code"] == "permissions_not_approved"
    assert host.saved_config("guard") == {}
    data = api("PUT", "/guard/config", {"values": {"limit": 7}, "permissions": ["shell"]})
    assert data["status"] == "success"
    assert host.saved_config("guard") == {"limit": 7}


@pytest.mark.parametrize("path,method,body", [
    ("/guard/config", "PUT", []), ("/guard/config", "PUT", {"values": [1]}),
    ("/guard/config", "PUT", {"reset": "limit"}), ("/guard/enable", "POST", {"permissions": "network"}),
])
def test_malformed_bodies_are_refused(api, host, guard, path, method, body):
    host.discover()
    assert api(method, path, body)["status"] == "error"
    assert not host.records["guard"].enabled


# -- source --------------------------------------------------------------------

def test_source_lists_and_reads_the_plugins_own_text_files(api, host, guard, tmp_path):
    (guard / "lib").mkdir()
    (guard / "lib" / "util.py").write_text("X = 1\n", encoding="utf-8")
    (guard / "__pycache__").mkdir()
    (guard / "__pycache__" / "junk.py").write_text("", encoding="utf-8")
    (guard / ".env").write_text("KEY=1", encoding="utf-8")
    (guard / "logo.png").write_bytes(b"\x89PNG")
    outside = tmp_path / "outside.py"
    outside.write_text("SECRET", encoding="utf-8")
    try:
        (guard / "link.py").symlink_to(outside)
    except OSError:
        pass  # Windows without the privilege to create links
    host.discover()

    assert api("GET", "/guard/source")["files"] == ["__init__.py", "plugin.yaml", "lib/util.py"]
    assert api("GET", "/guard/source", path="lib/util.py")["content"] == "X = 1\n"
    for path in ("../../outside.py", str(outside), "link.py", ".env", "logo.png"):
        data = api("GET", "/guard/source", path=path)
        assert data["status"] == "error" and "content" not in data, path


# -- console -------------------------------------------------------------------

def _js_map(name):
    source = PLUGINS_JS.read_text(encoding="utf-8")
    body = re.search(rf"const {name} = {{(.*?)}};", source, re.S).group(1)
    return dict(re.findall(r"'?([\w.]+)'?: '(\w+)'", body))


def test_console_labels_every_event_permission_and_kind(host, guard):
    host.discover()
    maps = {
        "PLUGIN_EVENT_KEYS": EVENTS,
        "PLUGIN_PERMISSION_KEYS": KNOWN_PERMISSIONS,
        "PLUGIN_KIND_KEYS": set(host.describe()[0]["provides"]) - {"hooks"},
    }
    for name, expected in maps.items():
        labels = _js_map(name)
        assert set(labels) == set(expected), name
        for locale, defined in _locale_blocks().items():
            assert set(labels.values()) <= defined, (name, locale)


def test_plugins_tab_is_routed_and_in_the_page():
    from channel.web.core import template

    page = template.render("chat.html")
    for marker in ('id="skills-tab-plugins"', 'id="skills-pane-plugins"', 'id="plugin-detail-overlay"',
                   "/assets/js/views/plugins.js"):
        assert marker in page
    router = (PLUGINS_JS.parents[1] / "core/router.js").read_text(encoding="utf-8")
    assert re.search(r"skills:\s+\['skills', 'mcp', 'tools', 'plugins'\]", router)
