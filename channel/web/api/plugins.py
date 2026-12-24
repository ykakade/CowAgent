"""The Plugins tab's endpoints: /api/plugins.

What ``/plugin`` does from the chat, for the console: list the plugins and what
each one may do, switch them on and off, reload and remove them, edit their
config and read their source. Enabling a plugin runs its code in this process,
so every endpoint needs the owner's console login, and whatever makes a plugin
run carries the permissions the owner was shown.
"""

import functools
import json
import os

import web

from channel.web.core._common import _require_auth
from common.log import logger

_SKIP_DIRS = frozenset({"__pycache__", "node_modules", "venv"})
_MAX_FILES = 500


class _RequestError(ValueError):
    """The request itself is wrong; its message is shown as it is."""


def _reply(status: str = "success", **fields) -> str:
    # A YAML manifest may hold values JSON has no type for, such as a date.
    return json.dumps({"status": status, **fields}, ensure_ascii=False, default=str)


def _endpoint(fn):
    """Owner login, a JSON reply, and errors in the shape the console reads."""

    @functools.wraps(fn)
    def handle(self, *args):
        from agent.plugin.host import PermissionsNotApproved
        from agent.plugin.settings import ConfigError

        _require_auth()
        web.header('Content-Type', 'application/json; charset=utf-8')
        try:
            return fn(self, *args)
        except PermissionsNotApproved as e:
            # The plugin as it is now, so the console can ask again.
            return _reply("error", code="permissions_not_approved", message=str(e),
                          missing=e.missing, plugin=_detail(_host(), args[0]))
        except (_RequestError, ConfigError, FileNotFoundError) as e:
            return _reply("error", message=str(e))
        except Exception as e:
            logger.error(f"[WebChannel] Plugin API error: {e}")
            return _reply("error", message=str(e))

    return handle


def _host():
    from agent.plugin import get_host

    return get_host()


def _record(host, plugin_id: str):
    rec = host.records.get(plugin_id)
    if rec is None:
        raise _RequestError(f"plugin '{plugin_id}' not found")
    return rec


def _detail(host, plugin_id: str) -> dict:
    from agent.plugin.settings import describe_config

    rec = _record(host, plugin_id)
    row = next(r for r in host.describe() if r["id"] == plugin_id)
    return {**row, "entry": rec.entry,
            "config": describe_config(rec.manifest, host.saved_config(plugin_id))}


def _body() -> dict:
    try:
        body = json.loads(web.data() or b"{}")
    except ValueError:
        raise _RequestError("the request body is not valid JSON")
    if not isinstance(body, dict):
        raise _RequestError("the request body must be an object")
    return body


def _strings(body: dict, key: str) -> list:
    value = body.get(key) or []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise _RequestError(f"'{key}' must be a list of strings")
    return value


def _result(host, plugin_id: str, ok: bool, message: str) -> str:
    # The plugin goes along with a failure too: one that did not start is now
    # off, and the console has to show that.
    detail = _detail(host, plugin_id)
    return _reply(plugin=detail) if ok else _reply("error", message=message, plugin=detail)


class PluginsHandler:
    @_endpoint
    def GET(self):
        host = _host()
        host.discover()
        return _reply(plugins=host.describe(), directory=str(host.user_dir))


class PluginHandler:
    @_endpoint
    def GET(self, plugin_id):
        return _reply(plugin=_detail(_host(), plugin_id))

    @_endpoint
    def DELETE(self, plugin_id):
        host = _host()
        _record(host, plugin_id)
        ok, message = host.remove(plugin_id)
        return _reply() if ok else _reply("error", message=message)


class PluginActionHandler:
    @_endpoint
    def POST(self, plugin_id, action):
        host = _host()
        approved = _strings(_body(), "permissions")
        # The manifest may have been edited since the console read it, and what
        # is about to run is the one on disk.
        host.discover()
        rec = _record(host, plugin_id)
        if action == "enable":
            outcome = host.enable(plugin_id, approved=approved)
        elif action == "disable":
            outcome = host.disable(plugin_id)
        elif rec.enabled:
            outcome = host.reload(plugin_id, approved=approved)
        else:
            raise _RequestError(f"plugin '{plugin_id}' is off; enable it instead")
        return _result(host, plugin_id, *outcome)


class PluginConfigHandler:
    @_endpoint
    def PUT(self, plugin_id):
        """Save ``values`` and return ``reset`` keys to their default."""
        host = _host()
        _record(host, plugin_id)
        body = _body()
        values = body.get("values") or {}
        if not isinstance(values, dict):
            raise _RequestError("'values' must be an object")
        outcome = host.configure(plugin_id, values, reset=_strings(body, "reset"),
                                 approved=_strings(body, "permissions"))
        return _result(host, plugin_id, *outcome)


class PluginSourceHandler:
    """The plugin's files, or with ``path`` the text of one. Read-only."""

    @_endpoint
    def GET(self, plugin_id):
        from agent.workspace.service import WorkspaceService

        root = str(_record(_host(), plugin_id).dir)
        files = _source_files(root)
        path = (web.input(path='').path or '').strip()
        if not path:
            return _reply(files=files)
        # Only what the listing offers, which leaves out hidden files such as
        # .env, links and anything outside the plugin's directory.
        if path not in files:
            raise _RequestError(f"no such source file: {path}")
        result = WorkspaceService(root).read_text(path)
        return _reply(path=path, content=result["content"], truncated=result["truncated"])


def _source_files(root: str) -> list:
    """The text files of a plugin, relative to its directory."""
    from agent.protocol.artifact import classify_kind, is_editable

    found = []
    for directory, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in _SKIP_DIRS)
        for name in sorted(names):
            path = os.path.join(directory, name)
            if name.startswith(".") or os.path.islink(path) or not is_editable(classify_kind(name)):
                continue
            found.append(os.path.relpath(path, root).replace(os.sep, "/"))
            if len(found) >= _MAX_FILES:
                return found
    return found
