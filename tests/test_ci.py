"""Hält die CI-Konfiguration (GitHub Actions) in Übereinstimmung mit dem Projekt."""
import re
import tomllib

import pytest
import yaml

from helpers import ROOT, docs_text

WORKFLOW = ROOT / ".github" / "workflows" / "tests.yml"
DOCS = docs_text()  # README und docs/: Der Workflow steht in Abschnitt 9.5, die Python-Versionen in Abschnitt 3


@pytest.fixture(scope="module")
def workflow():
    return yaml.safe_load(WORKFLOW.read_text("utf-8"))


def triggers(workflow):
    return workflow.get("on", workflow.get(True))  # YAML 1.1 liest den Schlüssel „on“ als True


def steps(workflow):
    return workflow["jobs"]["pytest"]["steps"]


def test_workflow_is_documented_in_the_readme():
    assert ".github/workflows/tests.yml" in DOCS


def test_workflow_runs_on_push_pull_request_and_by_hand(workflow):
    assert {"push", "pull_request", "workflow_dispatch"} <= set(triggers(workflow))


def test_workflow_installs_the_dev_requirements_and_runs_pytest(workflow):
    commands = [s["run"] for s in steps(workflow) if "run" in s]
    assert any("pip install -r requirements-dev.txt" in c for c in commands)
    assert any(c.strip() == "python -m pytest" for c in commands)


def test_workflow_tests_the_python_versions_named_in_the_readme(workflow):
    versions = set(workflow["jobs"]["pytest"]["strategy"]["matrix"]["python-version"])
    minimum = re.search(r"mindestens Python (3\.\d+)", DOCS).group(1)
    used = re.search(r"Python (3\.\d+) \(vom Besitzer genutzt\)", DOCS).group(1)
    assert {minimum, used} <= versions, f"Die Doku nennt {minimum} und {used}, der Workflow testet {sorted(versions)}"


def test_workflow_uses_least_privilege_and_versioned_actions(workflow):
    assert workflow["permissions"] == {"contents": "read"}
    uses = [s["uses"] for s in steps(workflow) if "uses" in s]
    assert uses and all(re.search(r"@v\d+", u) for u in uses), uses


def test_files_the_workflow_relies_on_exist():
    text = WORKFLOW.read_text("utf-8")
    for name in ("requirements.txt", "requirements-dev.txt"):
        assert name in text and (ROOT / name).exists(), f"{name} fehlt"
    assert (ROOT / "pytest.ini").exists()


def test_workflow_measures_complexity_with_radon(workflow):
    commands = [s["run"] for s in steps(workflow) if "run" in s]
    assert any("radon cc" in c and "radon mi" in c for c in commands)
    assert "radon" in (ROOT / "requirements-dev.txt").read_text("utf-8").lower()


def test_workflow_lints_with_ruff_before_the_tests(workflow):
    commands = [s["run"].strip() for s in steps(workflow) if "run" in s]
    assert "python -m ruff check" in commands
    assert commands.index("python -m ruff check") < commands.index("python -m pytest")  # nach Sekunden, nicht danach
    tests = next(s for s in steps(workflow) if s.get("run", "").strip() == "python -m pytest")
    assert tests.get("if") == "always()"  # auch nach einem Befund von ruff laufen die Tests
    assert "ruff" in (ROOT / "requirements-dev.txt").read_text("utf-8").lower()


def test_workflow_checks_types_with_pyright(workflow):
    commands = [s["run"] for s in steps(workflow) if "run" in s]
    assert any(c.strip() == "python -m pyright" for c in commands)
    assert "pyright" in (ROOT / "requirements-dev.txt").read_text("utf-8").lower()


def test_pyright_is_configured_in_pyproject():
    config = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["tool"]["pyright"]
    assert config["include"] == ["src"]
    assert config["reportUnnecessaryTypeIgnoreComment"] == "error"  # eine Ausnahme ohne Wirkung fällt auf


def test_pyright_skips_only_files_without_entries_and_rows():
    """Ausgenommen sind nur Dateien, die mit Eintrag und Zeile nichts zu tun haben (Issue #72): Wer Entry oder Row
    nennt, wird geprüft."""
    config = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["tool"]["pyright"]
    for name in config["ignore"]:
        path = ROOT / name
        assert path.exists(), f"{name} steht in ignore, die Datei gibt es nicht"
        assert not re.search(r"\b(Entry|Row|new_entry|new_row)\b", path.read_text("utf-8")), (
            f"{name} benutzt Entry oder Row und gehört geprüft")


def test_ruff_is_configured_in_pyproject():
    config = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["tool"]["ruff"]
    assert config["line-length"] == 120  # Abschnitt 9.1, Regel 11
    assert set(config["lint"]["select"]) == {"E", "F", "W", "I", "B", "UP"}
    minimum = re.search(r"mindestens Python (3\.\d+)", DOCS).group(1)
    assert config["target-version"] == "py" + minimum.replace(".", ""), f"Mindestversion laut Abschnitt 3: {minimum}"
