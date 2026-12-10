"""#848: the unit suite's dependencies and pytest settings live in the tracked pyproject.toml and uv.lock."""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

tomllib = pytest.importorskip("tomllib")  # Python 3.11+

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "skills" / "subagent-driven-development" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import testcmd  # noqa: E402


def _toml(name: str) -> dict:
    return tomllib.loads((REPO / name).read_text(encoding="utf-8"))


def _names(reqs) -> set:
    return {re.split(r"[<>=!~\[; ]", r, maxsplit=1)[0].lower() for r in reqs if isinstance(r, str)}


def test_dev_group_holds_pytest_and_xdist():
    assert {"pytest", "pytest-xdist"} <= _names(_toml("pyproject.toml")["dependency-groups"]["dev"])


def test_project_table_is_virtual_with_a_fixed_version():
    data = _toml("pyproject.toml")
    project = data["project"]
    assert project["name"] == "superlite"
    assert project["requires-python"] == ">=3.10"
    assert project["version"] == "0.0.0"
    assert "dynamic" not in project
    assert "build-system" not in data


def test_pytest_settings_keep_tests_and_register_markers():
    ini = _toml("pyproject.toml")["tool"]["pytest"]["ini_options"]
    assert ini["testpaths"] == ["tests"]
    assert "addopts" not in ini
    assert {"slow", "live"} <= {m.split(":", 1)[0].strip() for m in ini["markers"]}


def test_lock_matches_pyproject():
    lock = _toml("uv.lock")
    assert lock["requires-python"] == ">=3.10"
    pkgs = {p["name"]: p for p in lock["package"]}
    assert {"pytest", "pytest-xdist"} <= set(pkgs)
    root = pkgs["superlite"]
    assert root["source"] == {"virtual": "."}
    assert root["version"] == "0.0.0"
    assert {"pytest", "pytest-xdist"} <= {d["name"] for d in root["dev-dependencies"]["dev"]}


def _exact_pin(name: str) -> str:
    """The version the dev group pins `name` to. The pin must be an exact `==`, so a new release reaches the repo only
    through a Renovate PR (#1359); which version it is stays Renovate's business, so no test names one (#1500)."""
    pins = [d for d in _toml("pyproject.toml")["dependency-groups"]["dev"] if re.match(rf"{name}\s*[=<>~!]", d)]
    assert len(pins) == 1, f"dev group entries for {name}: {pins}"
    m = re.fullmatch(rf"{name}==(\d+(?:\.\d+)*)", pins[0])
    assert m, f"{pins[0]}: the dev group pins {name} with an exact =="
    return m.group(1)


def _assert_locked_at_pin(name: str) -> None:
    pkgs = {p["name"]: p for p in _toml("uv.lock")["package"]}
    assert pkgs[name]["version"] == _exact_pin(name)
    assert name in {d["name"] for d in pkgs["superlite"]["dev-dependencies"]["dev"]}


def test_dev_group_pins_ty_1356():
    _assert_locked_at_pin("ty")


def test_dev_group_pins_ruff_1360():
    _assert_locked_at_pin("ruff")


@pytest.mark.parametrize("entries", [["ty>=1.0.0"], ["ty"], ["ty==1.0.0", "ty==1.1.0"]])
def test_exact_pin_refuses_a_loose_missing_or_double_pin(monkeypatch: pytest.MonkeyPatch, entries: list[str]) -> None:
    monkeypatch.setattr(sys.modules[__name__], "_toml", lambda _name: {"dependency-groups": {"dev": ["typer>=0.1", *entries]}})
    with pytest.raises(AssertionError):
        _exact_pin("ty")


def test_ty_config_1356():
    data = _toml("pyproject.toml")
    ty = data["tool"]["ty"]
    assert ty["environment"]["python-version"] == data["project"]["requires-python"].removeprefix(">=")
    assert ty["environment"]["python-platform"] == "all"
    assert ty["src"]["include"] == ["skills", "scripts", "tests", "bench", "tools", "src", "hooks/_entry.py"]
    assert ty["rules"] == {"dynamic-function-decorator-return": "error", "missing-type-argument": "error", "possibly-unresolved-reference": "warn", "unsound-return": "error"}  # the strict-like set (#1360)
    assert ty["analysis"]["return-type-inference"] == "always"
    (override,) = ty["overrides"]
    assert override["include"] == ["tests/**"]
    assert set(override["rules"].values()) == {"ignore"}
    assert {"missing-type-argument", "unsound-return"} <= set(override["rules"])
    kept = {"invalid-syntax", "missing-argument", "unknown-argument", "too-many-positional-arguments", "not-callable", "invalid-raise", "import-not-found", "unresolved-import", "unresolved-reference", "possibly-unresolved-reference", "not-iterable", "index-out-of-bounds"}
    assert not kept & set(override["rules"])


def test_ruff_config_1360():
    ruff = _toml("pyproject.toml")["tool"]["ruff"]
    assert ruff["lint"]["select"] == ["ANN", "PYI"]
    assert "ANN" in ruff["lint"]["per-file-ignores"]["tests/**"]
    assert ruff["include"][0] == "skills/**/*.py"
    assert "bench/tasks" in ruff["extend-exclude"]
    assert "format" not in ruff  # no format gate (#1360)


def test_full_run_passes_no_path():
    assert testcmd.python_full_args(REPO) == []


def test_testing_doc_names_the_fresh_clone_command():
    text = (REPO / "docs" / "testing.md").read_text(encoding="utf-8")
    assert "## Fresh clone" in text
    assert "uv run --group dev pytest tests/scripts -q -x --co" in text
    assert "uv.lock" in text
    assert text.index("## Fresh clone") < text.index("## Stamps")
