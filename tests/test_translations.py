"""Translation file checks.

strings.json uses [%key:...%] references for repeated config and options
flow texts, as hassfest asks. Home Assistant only fills those in for core
integrations, so translations/en.json keeps every text written out; these
tests make sure both stay in step, and that no flow text is duplicated again.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

DOMAIN = "softron_ontheair_video"
BASE = Path(__file__).parent.parent / "custom_components" / DOMAIN
RE_REFERENCE = re.compile(r"^\[%key:(.+)%\]$")


def _load(name: str) -> dict[str, Any]:
    return json.loads((BASE / name).read_text(encoding="utf-8"))


def _lookup(strings: dict[str, Any], key: str) -> Any:
    """Follow one reference like component::<domain>::config::step::user::data::host."""
    parts = key.split("::")
    assert parts[:2] == ["component", DOMAIN], f"reference outside this integration: {key}"
    node: Any = strings
    for part in parts[2:]:
        node = node[part]
    return node


def _resolve(strings: dict[str, Any], node: Any) -> Any:
    """Return node with every reference replaced by the text it points to."""
    if isinstance(node, dict):
        return {key: _resolve(strings, value) for key, value in node.items()}
    if isinstance(node, str) and (match := RE_REFERENCE.match(node)):
        target = _lookup(strings, match.group(1))
        # Only one level: a reference never points to another reference.
        assert not (isinstance(target, str) and RE_REFERENCE.match(target)), node
        return target
    return node


def _keys(node: Any, prefix: str = "") -> set[str]:
    if not isinstance(node, dict):
        return {prefix}
    return {key for name, value in node.items() for key in _keys(value, f"{prefix}.{name}")}


def _literal(value: Any) -> str | None:
    if isinstance(value, str) and value and not RE_REFERENCE.match(value):
        return value
    return None


def _duplicates(strings: dict[str, Any]) -> list[str]:
    """The same rule as hassfest's find_duplicate_strings."""
    copies: dict[tuple[str, str], list[tuple[str, ...]]] = {}
    for flow in ("config", "options"):
        flow_strings = strings.get(flow)
        if not isinstance(flow_strings, dict):
            continue
        for step_id, step in flow_strings.get("step", {}).items():
            if value := _literal(step.get("description")):
                copies.setdefault(("description", value), []).append(
                    (flow, "step", step_id, "description")
                )
            for kind in ("data", "data_description"):
                for field, field_value in step.get(kind, {}).items():
                    if value := _literal(field_value):
                        copies.setdefault((kind, value), []).append(
                            (flow, "step", step_id, kind, field)
                        )
        for kind in ("abort", "error"):
            for key, message in flow_strings.get(kind, {}).items():
                if value := _literal(message):
                    copies.setdefault(("message", value), []).append((flow, kind, key))

    found: list[str] = []
    for paths in copies.values():
        source, *duplicates = sorted(
            paths, key=lambda path: (path[0] != "config", path[2] != "user", path)
        )
        found.extend(f"{'.'.join(path)} duplicates {'.'.join(source)}" for path in duplicates)
    return found


def test_no_duplicated_flow_texts() -> None:
    """A text used twice in a flow is a reference, so hassfest stays quiet."""
    assert _duplicates(_load("strings.json")) == []


def test_english_matches_strings() -> None:
    """translations/en.json is strings.json with the references filled in."""
    strings = _load("strings.json")
    assert _load("translations/en.json") == _resolve(strings, strings)


def test_dutch_has_every_key() -> None:
    """The Dutch translation covers the same keys, written out."""
    english = _load("translations/en.json")
    dutch = _load("translations/nl.json")
    assert _keys(dutch) == _keys(english)
    assert "[%key:" not in json.dumps(dutch)
