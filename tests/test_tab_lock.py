"""Die Tabs sind gesperrt, solange ein Start läuft (Issue #76). Ein Wechsel mitten im Start unterbräche das
Hauptskript und ließe die Anfrage halb angelegt zurück. st.tabs kennt kein disabled: Der Klick setzt eine Marke und
lädt neu, erst dieser Lauf graut die Tabs aus und startet."""
import pytest

from fakes import FakeGemini, install
from helpers import click, new_app, set_prompts

pytestmark = pytest.mark.ui


@pytest.fixture
def lock_log(app, monkeypatch):
    """Notiert, was beim Start gilt: wie oft lock_tabs() lief, bevor run_start() begann, und ob die Marke noch stand."""
    log = {"locks_at_start": [], "starts": 0, "flag_at_start": []}
    views, starts = app.modules["views"], app.modules["starts"]
    lock, start = views.lock_tabs, starts.run_start
    calls = []

    def spy_lock(slot):
        calls.append(1)
        lock(slot)

    def spy_start(*args, **kwargs):
        import streamlit as st
        log["starts"] += 1
        log["locks_at_start"].append(len(calls))
        log["flag_at_start"].append(st.session_state.get("starting"))
        return start(*args, **kwargs)

    monkeypatch.setattr(views, "lock_tabs", spy_lock)
    monkeypatch.setattr(starts, "run_start", spy_start)
    return log


def style_elements(at):
    """Die CSS-Elemente, die Tabs sperren (st.html mit dem Selektor der Tab-Leiste). Gesucht wird im aktuellen Baum
    von at.main: at.get("html") fände auch ein Element, das st.empty() schon ersetzt hat."""
    return [e for e in at.main if e.type == "html" and ".st-key-view" in e.proto.body]


def test_the_tabs_are_locked_before_the_start_begins_and_free_afterwards(monkeypatch, lock_log):
    fake = install(monkeypatch, FakeGemini())
    at = new_app()
    at.run()
    set_prompts(at, "Frage")
    assert lock_log["starts"] == 0 and not style_elements(at)  # ohne Klick keine Sperre
    click(at, "Batch starten")
    assert not at.exception and not at.error and "läuft" in at.success[0].value
    assert lock_log["starts"] == 1 and lock_log["locks_at_start"] == [1]  # gesperrt, bevor run_start() lief
    assert lock_log["flag_at_start"] == [None]  # die Marke war schon gelöscht
    assert len(fake.batch_requests) == 1
    assert "starting" not in at.session_state
    assert not style_elements(at)  # danach sind die Tabs wieder frei


def test_a_failed_start_frees_the_tabs_too(monkeypatch, lock_log):
    from fakes import ApiError
    install(monkeypatch, FakeGemini(create_error=ApiError(400, "Ungültige Anfrage")))
    at = new_app()
    at.run()
    set_prompts(at, "Frage")
    click(at, "Batch starten")
    assert any("Start fehlgeschlagen" in e.value for e in at.error)
    assert lock_log["locks_at_start"] == [1]
    assert not style_elements(at) and "starting" not in at.session_state


def test_the_start_marker_runs_the_start_once_and_is_consumed(monkeypatch, lock_log):
    """Die Marke, die der Klick hinterlässt, startet genau einen Lauf. Ein weiterer Lauf startet nichts mehr."""
    install(monkeypatch, FakeGemini())
    at = new_app()
    at.run()
    set_prompts(at, "Frage")
    at.session_state["starting"] = True
    at.run()
    assert lock_log["starts"] == 1 and "starting" not in at.session_state
    at.run()
    assert lock_log["starts"] == 1 and not style_elements(at)


def test_a_click_without_prompts_neither_locks_nor_starts(monkeypatch, lock_log):
    install(monkeypatch, FakeGemini())
    at = new_app()
    at.run()
    click(at, "Batch starten")
    assert any("Es fehlt noch ein Prompt" in e.value for e in at.error)
    assert lock_log["starts"] == 0 and lock_log["locks_at_start"] == []
    assert not style_elements(at) and "starting" not in at.session_state


def test_a_start_marker_without_prompts_frees_the_tabs(monkeypatch, lock_log):
    """Fehlt im Startlauf der Prompt (etwa nach einem Abbruch dazwischen), startet nichts und die Sperre fällt."""
    install(monkeypatch, FakeGemini())
    at = new_app()
    at.run()
    at.session_state["starting"] = True
    at.run()
    assert any("Es fehlt noch ein Prompt" in e.value for e in at.error)
    assert lock_log["starts"] == 0 and not style_elements(at)


def test_lock_tabs_targets_the_tab_buttons_by_the_class_of_the_view_key(app):
    class Slot:
        body = None

        def html(self, body):
            self.body = body

    slot = Slot()
    app.lock_tabs(slot)
    assert f".st-key-{app.VIEW} button[role='tab']" in slot.body
    assert "pointer-events: none" in slot.body and slot.body.startswith("<style>")
