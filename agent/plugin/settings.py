"""A plugin's config as a form: which fields it has, and which values fit them.

The manifest's ``config`` maps a key either to a plain default value or to a
dict carrying ``default`` plus descriptive fields: ``title``, ``description``,
``type`` and ``secret``. Everything an editor needs is derived from that here,
so no console has to interpret a manifest itself.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Dict, List

from agent.plugin.manifest import Manifest

_TYPE_ALIASES = {
    "str": "string", "string": "string", "text": "string",
    "secret": "string", "password": "string",
    "int": "integer", "integer": "integer",
    "float": "number", "number": "number",
    "bool": "boolean", "boolean": "boolean",
    "json": "json", "object": "json", "dict": "json", "array": "json", "list": "json",
}
_SECRET_TYPES = frozenset({"secret", "password"})
# Credentials by the name authors usually give them, for a manifest that does
# not say so. Only strings are matched, so a number such as max_tokens is not.
_SECRET_KEY_RE = re.compile(
    r"(token|secret|password|passwd|credential|api[_-]?key|access[_-]?key|private[_-]?key)s?$", re.I
)


class ConfigError(ValueError):
    """A value the plugin's manifest does not accept."""


@dataclass(frozen=True)
class ConfigField:
    key: str
    type: str
    default: Any
    title: str = ""
    description: str = ""
    secret: bool = False

    def coerce(self, value: Any) -> Any:
        """``value`` as this field's type, or :class:`ConfigError`."""
        if self.type == "json":
            return value
        if self.type == "string" and isinstance(value, str):
            return value
        if self.type == "boolean" and isinstance(value, bool):
            return value
        # bool is an int to Python, but `true` is not a number in a config.
        if self.type in ("integer", "number") and isinstance(value, (int, float)) and not isinstance(value, bool):
            if isinstance(value, int):
                return value
            if self.type == "number" and math.isfinite(value):
                return value
            if self.type == "integer" and value.is_integer():
                return int(value)
        raise ConfigError(f"config '{self.key}' must be of type {self.type}")


def _infer_type(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, (dict, list)):
        return "json"
    return "string"


def config_fields(manifest: Manifest) -> List[ConfigField]:
    """The fields the manifest declares, in the order it declares them."""
    defaults = manifest.config_defaults()
    fields = []
    for key, raw in manifest.config.items():
        default = defaults[key]
        # config_defaults() returns a plain value as it is, so a spec is a dict
        # that did not come back unchanged.
        spec = raw if isinstance(raw, dict) and default is not raw else {}
        declared = str(spec.get("type") or "").strip().lower()
        kind = _TYPE_ALIASES.get(declared) or _infer_type(default)
        secret = spec.get("secret")
        if not isinstance(secret, bool):
            secret = declared in _SECRET_TYPES or (
                kind == "string" and bool(_SECRET_KEY_RE.search(str(key))))
        fields.append(ConfigField(
            key=str(key), type=kind, default=default, secret=secret,
            title=str(spec.get("title") or ""), description=str(spec.get("description") or ""),
        ))
    return fields


def describe_config(manifest: Manifest, saved: Dict[str, Any]) -> List[dict]:
    """The fields with their current values. A secret only says whether it is set."""
    rows = []
    for field in config_fields(manifest):
        overridden = field.key in saved
        value = saved[field.key] if overridden else field.default
        row = {
            "key": field.key, "type": field.type, "title": field.title,
            "description": field.description, "secret": field.secret, "overridden": overridden,
        }
        if field.secret:
            row["is_set"] = value not in (None, "")
        else:
            row["value"], row["default"] = value, field.default
        rows.append(row)
    return rows


def coerce_values(manifest: Manifest, values: Dict[str, Any]) -> Dict[str, Any]:
    """Check ``values`` against the manifest. All of them are accepted, or none."""
    fields = {field.key: field for field in config_fields(manifest)}
    unknown = sorted(str(key) for key in values if key not in fields)
    if unknown:
        raise ConfigError(f"unknown config: {', '.join(unknown)}")
    return {key: fields[key].coerce(value) for key, value in values.items()}
