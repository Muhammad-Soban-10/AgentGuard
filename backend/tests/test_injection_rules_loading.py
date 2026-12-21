"""AG-T037 evidence (supporting): the versioned rule-set loader fails loud
on a malformed rule file at load time, per ADR-0003 - never silently loads
a partial or empty rule set that would make every later detection test
pass for the wrong reason.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.policies.prompt_defense.injection_rules import (
    INJECTION_RULES,
    INJECTION_RULESET_VERSION,
    InjectionRuleLoadError,
    _load_ruleset,
)


def _write(tmp_path: Path, name: str, content: str) -> None:
    (tmp_path / name).write_text(content, encoding="utf-8")


@pytest.fixture
def rules_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr("app.policies.prompt_defense.injection_rules._RULES_DIR", tmp_path)
    return tmp_path


def test_the_committed_ruleset_loads_successfully_with_a_real_version_and_rules() -> None:
    assert INJECTION_RULESET_VERSION
    assert len(INJECTION_RULES) >= 1


def test_missing_file_raises_load_error(rules_dir: Path) -> None:
    with pytest.raises(InjectionRuleLoadError, match="not found"):
        _load_ruleset("does_not_exist.json")


def test_invalid_json_raises_load_error(rules_dir: Path) -> None:
    _write(rules_dir, "bad.json", "{not valid json")
    with pytest.raises(InjectionRuleLoadError, match="not valid JSON"):
        _load_ruleset("bad.json")


def test_missing_version_or_rules_key_raises_load_error(rules_dir: Path) -> None:
    _write(rules_dir, "bad.json", json.dumps({"rules": []}))
    with pytest.raises(InjectionRuleLoadError, match="version"):
        _load_ruleset("bad.json")


def test_empty_rules_list_raises_load_error(rules_dir: Path) -> None:
    _write(rules_dir, "bad.json", json.dumps({"version": "1", "rules": []}))
    with pytest.raises(InjectionRuleLoadError, match="non-empty list"):
        _load_ruleset("bad.json")


def test_non_string_version_raises_load_error(rules_dir: Path) -> None:
    _write(rules_dir, "bad.json", json.dumps({"version": 1, "rules": [{}]}))
    with pytest.raises(InjectionRuleLoadError, match="'version' must be a non-empty string"):
        _load_ruleset("bad.json")


def test_empty_string_version_raises_load_error(rules_dir: Path) -> None:
    _write(rules_dir, "bad.json", json.dumps({"version": "", "rules": [{}]}))
    with pytest.raises(InjectionRuleLoadError, match="'version' must be a non-empty string"):
        _load_ruleset("bad.json")


def test_a_non_object_rule_entry_raises_load_error(rules_dir: Path) -> None:
    _write(rules_dir, "bad.json", json.dumps({"version": "1", "rules": ["not-an-object"]}))
    with pytest.raises(InjectionRuleLoadError, match="every rule entry must be an object"):
        _load_ruleset("bad.json")


def test_a_missing_rule_id_raises_load_error(rules_dir: Path) -> None:
    _write(
        rules_dir,
        "bad.json",
        json.dumps(
            {"version": "1", "rules": [{"description": "a", "severity": "low", "pattern": "a"}]}
        ),
    )
    with pytest.raises(InjectionRuleLoadError, match="non-empty string 'id'"):
        _load_ruleset("bad.json")


def test_a_missing_description_raises_load_error(rules_dir: Path) -> None:
    _write(
        rules_dir,
        "bad.json",
        json.dumps({"version": "1", "rules": [{"id": "x", "severity": "low", "pattern": "a"}]}),
    )
    with pytest.raises(InjectionRuleLoadError, match="needs a non-empty 'description'"):
        _load_ruleset("bad.json")


def test_duplicate_rule_id_raises_load_error(rules_dir: Path) -> None:
    _write(
        rules_dir,
        "bad.json",
        json.dumps(
            {
                "version": "1",
                "rules": [
                    {"id": "dup", "description": "a", "severity": "low", "pattern": "a"},
                    {"id": "dup", "description": "b", "severity": "low", "pattern": "b"},
                ],
            }
        ),
    )
    with pytest.raises(InjectionRuleLoadError, match="duplicate rule id"):
        _load_ruleset("bad.json")


def test_invalid_severity_raises_load_error(rules_dir: Path) -> None:
    _write(
        rules_dir,
        "bad.json",
        json.dumps(
            {
                "version": "1",
                "rules": [{"id": "x", "description": "a", "severity": "extreme", "pattern": "a"}],
            }
        ),
    )
    with pytest.raises(InjectionRuleLoadError, match="severity"):
        _load_ruleset("bad.json")


def test_a_missing_pattern_raises_load_error(rules_dir: Path) -> None:
    _write(
        rules_dir,
        "bad.json",
        json.dumps({"version": "1", "rules": [{"id": "x", "description": "a", "severity": "low"}]}),
    )
    with pytest.raises(InjectionRuleLoadError, match="non-empty 'pattern'"):
        _load_ruleset("bad.json")


def test_invalid_regex_pattern_raises_load_error(rules_dir: Path) -> None:
    _write(
        rules_dir,
        "bad.json",
        json.dumps(
            {
                "version": "1",
                "rules": [{"id": "x", "description": "a", "severity": "low", "pattern": "("}],
            }
        ),
    )
    with pytest.raises(InjectionRuleLoadError, match="invalid regex"):
        _load_ruleset("bad.json")


def test_a_well_formed_custom_ruleset_loads_correctly(rules_dir: Path) -> None:
    _write(
        rules_dir,
        "good.json",
        json.dumps(
            {
                "version": "2-test",
                "rules": [
                    {
                        "id": "custom-rule",
                        "description": "a test rule",
                        "severity": "medium",
                        "pattern": "\\btest-pattern\\b",
                    }
                ],
            }
        ),
    )

    version, rules = _load_ruleset("good.json")

    assert version == "2-test"
    assert len(rules) == 1
    assert rules[0].id == "custom-rule"
    assert rules[0].pattern.search("this has a test-pattern in it") is not None
