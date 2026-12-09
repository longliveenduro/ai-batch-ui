"""Tests der Anbieter-Beschreibung (Issue #62, Schritt 1): Je Anbieter gibt es in providers.PROVIDERS einen Eintrag mit
allem, was das Formular über ihn wissen muss (Schlüssel der Felder, Texte, Grenzen). Das Hauptskript und fill_form()
fragen diesen Eintrag, statt den Anbieter zu vergleichen, und FORM_KEYS leitet die Schlüssel daraus ab.

Dass die Oberfläche dabei dieselbe geblieben ist, halten die Tests der Anbieter fest (test_openai, test_claude,
test_background, test_efforts, test_ui): Sie lesen Felder, Hilfetexte und Grenzen aus der gerenderten Seite.
Die Dateiarten (PROVIDER_KINDS in files.py) und alles, was ein Anbieter tut (Client, Upload, Start, Abruf, Abbruch),
gehören zu den Schritten 2 und 3.
"""
import ast
import dataclasses
import os

import pytest

from helpers import (MODE_BG, PACKAGE_DIR, PROVIDER_CLAUDE, PROVIDER_GEMINI, PROVIDER_OPENAI, SOURCE_FILES, captions,
                     docs_text, model_field, new_app, new_claude_app, new_openai_app, set_prompts)

ui = pytest.mark.ui
ORDER = [PROVIDER_GEMINI, PROVIDER_OPENAI, PROVIDER_CLAUDE]  # Reihenfolge der Auswahl in der Seitenleiste
# Felder, die nur Anbieter mit dem Merkmal setzen: Der Hintergrund-Modus hat nur Gemini, das Cache-Kästchen nur Claude.
# Der Test „…come_together“ prüft, dass sie zusammen gesetzt sind oder zusammen fehlen.
OPTIONAL = {"max_background", "background_caption", "batch_window", "cache"}
RESERVED = {"provider", "view", "sel", "label_", "jobs_search"}  # Schlüssel der Oberfläche, die kein Anbieter belegen darf


def text_fields(spec):
    """Alle Textfelder eines Eintrags samt der verschachtelten (MaxOut, CacheField) als Paare (Pfad, Wert)."""
    for field in dataclasses.fields(spec):
        value = getattr(spec, field.name)
        if dataclasses.is_dataclass(value):
            for inner in text_fields(value):
                yield f"{field.name}.{inner[0]}", inner[1]
        else:
            yield field.name, value


# ---------- Aufbau des Verzeichnisses ----------
def test_the_directory_has_the_three_providers_in_the_order_of_the_sidebar(app):
    assert list(app.PROVIDERS) == ORDER
    assert all(name == spec.name for name, spec in app.PROVIDERS.items())


def test_every_entry_has_every_field_set(app):
    """Ein Feld, das ein Eintrag offen lässt, wäre ein Formularfeld ohne Beschriftung, Grenze oder Schlüssel. Fehlt ein
    Pflichtfeld ganz, scheitert schon der Import (siehe den nächsten Test); hier geht es um leere Werte."""
    for spec in app.PROVIDERS.values():
        for path, value in text_fields(spec):
            if path in OPTIONAL:
                continue
            assert value is not None and value != "" and value != 0, (spec.name, path)
            if isinstance(value, str):
                assert value == value.strip(), (spec.name, path, "Leerzeichen am Rand")


def test_an_entry_without_a_required_field_cannot_be_built(app):
    required = [f.name for f in dataclasses.fields(app.Provider) if f.name not in OPTIONAL]
    complete = {f.name: getattr(app.PROVIDERS[PROVIDER_OPENAI], f.name) for f in dataclasses.fields(app.Provider)}
    app.Provider(**complete)  # so geht es
    for name in required:
        with pytest.raises(TypeError):
            app.Provider(**{k: v for k, v in complete.items() if k != name})


def test_the_optional_fields_come_together_or_not_at_all(app):
    for spec in app.PROVIDERS.values():
        assert spec.has_background == (spec.max_background is not None) == (spec.background_caption is not None), spec
        assert (spec.batch_window is None) == spec.has_background, "Der Satz zur Dauer gehört zum Batch-only-Hinweis"
    # die Merkmale, die die README nennt: Hintergrund-Modus nur Gemini, Prompt-Cache nur Claude
    assert [n for n, s in app.PROVIDERS.items() if s.has_background] == [PROVIDER_GEMINI]
    assert [n for n, s in app.PROVIDERS.items() if s.cache] == [PROVIDER_CLAUDE]


def test_entries_cannot_be_changed_after_the_import(app):
    spec = app.PROVIDERS[PROVIDER_CLAUDE]
    for target, name in ((spec, "name"), (spec.max_batch, "cap"), (spec.cache, "label")):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(target, name, "geändert")


def test_the_directory_is_the_last_statement_of_providers_py():
    """Regel 1 in README 9.1: Die Beschreibung steht am Ende von providers.py. In den nächsten Schritten nennt sie die
    Funktionen von gemini, openai_batch und claude_batch, und die kennt nur ein Modul, das sie importiert."""
    tree = ast.parse((PACKAGE_DIR / "providers.py").read_text("utf-8"))
    last = tree.body[-1]
    assert isinstance(last, ast.Assign) and [t.id for t in last.targets] == ["PROVIDERS"]


# ---------- Felder, Grenzen, Texte ----------
def test_the_default_of_every_field_lies_between_the_smallest_value_and_the_cap(app):
    for spec in app.PROVIDERS.values():
        for field in filter(None, (spec.max_batch, spec.max_background)):
            assert app.MIN_OUT <= field.default <= field.cap, (spec.name, field.key)


def test_the_field_for_the_maximum_output_follows_the_mode(app):
    gemini = app.PROVIDERS[PROVIDER_GEMINI]
    assert gemini.max_out(False) is gemini.max_batch and gemini.max_out(True) is gemini.max_background
    for name in (PROVIDER_OPENAI, PROVIDER_CLAUDE):  # ohne Hintergrund-Modus gilt immer das Feld des Batches
        spec = app.PROVIDERS[name]
        assert spec.max_out(False) is spec.max_batch and spec.max_out(True) is spec.max_batch


def test_the_captions_below_the_form_take_the_number_of_prompts(app):
    for spec in app.PROVIDERS.values():
        for caption in filter(None, (spec.batch_caption, spec.background_caption)):
            assert caption.format(n=7).startswith("7 Prompt(s) erkannt. "), spec.name


def test_the_notes_on_the_duration_of_the_batches_are_the_ones_of_the_providers(app):
    """Die Dauer steht in der Beschreibung (Anbieter ohne Hintergrund-Modus) und nirgends sonst. Bewusst nicht aus ihr
    gelesen, sondern festgehalten: Eine Änderung der Dauer fällt so auf und gehört hier bewusst nachgezogen."""
    assert app.PROVIDERS[PROVIDER_OPENAI].batch_window == "Ergebnis innerhalb von 24 Stunden"
    assert app.PROVIDERS[PROVIDER_CLAUDE].batch_window == "Ergebnis meist innerhalb einer Stunde, spätestens nach 24 Stunden"


def test_the_key_variables_are_the_ones_of_the_sdks_and_the_docs_name_them(app):
    assert {n: s.key_env for n, s in app.PROVIDERS.items()} == {
        PROVIDER_GEMINI: "GEMINI_API_KEY", PROVIDER_OPENAI: "OPENAI_API_KEY", PROVIDER_CLAUDE: "ANTHROPIC_API_KEY"}
    docs = docs_text()
    assert all(spec.key_env in docs for spec in app.PROVIDERS.values())


# ---------- Schlüssel der Felder und FORM_KEYS ----------
def test_no_two_providers_share_a_field_key_and_none_takes_a_key_of_the_ui(app):
    keys = [key for spec in app.PROVIDERS.values() for key in spec.form_keys()]
    assert len(keys) == len(set(keys)), "ein Schlüssel gehört zwei Feldern"
    assert not set(keys) & (set(app.COMMON_FORM_KEYS) | RESERVED)


def test_form_keys_are_the_common_ones_followed_by_those_of_every_provider(app):
    expected = list(app.COMMON_FORM_KEYS) + [key for spec in app.PROVIDERS.values() for key in spec.form_keys()]
    assert app.FORM_KEYS == expected
    # dieselben Schlüssel wie vor Schritt 1 (config.FORM_KEYS), nur aus der Beschreibung abgeleitet
    assert set(app.FORM_KEYS) == {
        "model_gemini", "model_openai", "model_claude", "mode", "system", "raw", "think", "effort", "effort_claude",
        "max_batch", "max_bg", "max_openai", "max_claude", "cache_claude", "auto_name", "name_model", "name_think"}


def test_form_keys_of_a_provider_list_every_field_it_shows(app):
    spec = app.PROVIDERS[PROVIDER_CLAUDE]
    assert spec.form_keys() == ("model_claude", "effort_claude", "max_claude", "cache_claude")
    assert app.PROVIDERS[PROVIDER_GEMINI].form_keys() == ("model_gemini", "think", "max_batch", "max_bg")
    assert app.PROVIDERS[PROVIDER_OPENAI].form_keys() == ("model_openai", "effort", "max_openai")


# ---------- Das Formular fragt die Beschreibung ----------
def test_the_main_script_and_fill_form_no_longer_name_the_providers_of_the_form():
    """Die Zweige je Anbieter sind aus dem Formular verschwunden. PROVIDER_GEMINI bleibt im Hauptskript, bis die
    Namensvergabe in Schritt 2 aus der Beschreibung kommt (sie nutzt immer Gemini)."""
    texts = {path.name: path.read_text("utf-8") for path in SOURCE_FILES if path.name in ("ai_batch_ui.py", "forms.py")}
    for name, text in texts.items():
        assert "PROVIDER_OPENAI" not in text and "PROVIDER_CLAUDE" not in text, name


@ui
def test_the_form_shows_the_fields_the_description_names(use_all, app, monkeypatch):
    """Ändert man die Beschreibung, ändert sich die Seite: Schlüssel, Grenzen, Voreinstellung und Hilfetext des Felds
    „Max. Ausgabe-Token“ sowie das Kästchen des Prompt-Caches kommen daraus und von nirgends sonst."""
    claude = app.PROVIDERS[PROVIDER_CLAUDE]
    changed = dataclasses.replace(
        claude,
        max_batch=dataclasses.replace(claude.max_batch, key="max_neu", cap=4096, default=2048, help="Neuer Hilfetext"),
        cache=dataclasses.replace(claude.cache, key="cache_neu", label="Neues Kästchen"),
        model_tooltip="Neuer Modelltext", effort_default="high")
    monkeypatch.setitem(app.PROVIDERS, PROVIDER_CLAUDE, changed)
    at = new_claude_app()
    at.run()
    assert not at.exception
    field = at.number_input(key="max_neu")
    assert (field.max, field.value, field.help) == (4096, 2048, "Neuer Hilfetext")
    assert at.checkbox(key="cache_neu").label == "Neues Kästchen"
    assert "max_claude" not in [w.key for w in at.number_input] and "cache_claude" not in [w.key for w in at.checkbox]
    assert at.selectbox(key="effort_claude").value == "high"


@ui
def test_a_provider_without_a_background_mode_gets_the_note_from_its_description(use_all, app, monkeypatch):
    spec = app.PROVIDERS[PROVIDER_OPENAI]
    monkeypatch.setitem(app.PROVIDERS, PROVIDER_OPENAI, dataclasses.replace(spec, batch_window="Ergebnis irgendwann"))
    at = new_openai_app()
    at.run()
    captions = [c.value for c in at.caption]
    assert ("Mit OpenAI läuft nur der Batch-Modus (50 % Rabatt, Ergebnis irgendwann). "
            "Der Modus „Hintergrund“ ist Gemini vorbehalten.") in captions
    assert not [r for r in at.radio if r.key == "mode"]


@ui
@pytest.mark.parametrize("name,background", [(PROVIDER_GEMINI, False), (PROVIDER_GEMINI, True), (PROVIDER_OPENAI, False),
                                             (PROVIDER_CLAUDE, False)])
def test_every_widget_of_the_form_shows_what_the_description_of_its_provider_says(use_all, app, name, background):
    """Die Verdrahtung: Jedes Feld der Beschreibung kommt an dem Widget an, zu dem es gehört (und kein anderes dort). Für
    einen weiteren Anbieter gilt dasselbe, sobald er einen Eintrag hat. Den Wortlaut hält dieser Test nicht fest."""
    spec = app.PROVIDERS[name]
    at = new_app()
    at.session_state["provider"] = name
    at.session_state["auto_name"] = False
    at.run()
    if background:
        at.radio(key="mode").set_value(MODE_BG).run()
    set_prompts(at, "Eins\n\n---\n\nZwei")
    assert not at.exception
    assert model_field(at).key == spec.model_key and model_field(at).help.endswith(spec.model_tooltip)  # nach dem Satz zur Liste
    effort = at.selectbox(key=spec.effort_key)
    assert effort.help.endswith(spec.effort_tooltip) and effort.value == spec.effort_default  # nach dem Satz zur Liste
    out = spec.max_out(background)
    field = at.number_input(key=out.key)
    assert (field.help, field.max, field.value, field.min) == (out.help, out.cap, out.default, app.MIN_OUT)
    shown = captions(at)
    assert (spec.background_caption if background else spec.batch_caption).format(n=2) in shown
    [hint] = [c for c in shown if c.startswith("Keine Datei angehängt")]
    assert hint.endswith("Möglich sind " + spec.files_hint)
    assert ("mode" in [r.key for r in at.radio]) == spec.has_background
    batch_only = f"Mit {name} läuft nur der Batch-Modus (50 % Rabatt, {spec.batch_window}). "
    assert any(c.startswith(batch_only) for c in shown) == (not spec.has_background)
    assert [w.key for w in at.checkbox if w.key == "cache_claude"] == (["cache_claude"] if spec.cache else [])
    if spec.cache:
        box = at.checkbox(key=spec.cache.key)
        assert (box.label, box.help) == (spec.cache.label, spec.cache.help)


@ui
def test_the_sidebar_has_one_key_field_per_provider_filled_from_its_variable(use_all, app):
    at = new_app()
    at.session_state["auto_name"] = False
    at.run()
    fields = [(t.label, t.value) for t in at.sidebar.text_input if t.label.endswith(" API-Key")]
    assert fields == [(f"{name} API-Key", os.environ[spec.key_env]) for name, spec in app.PROVIDERS.items()]
    assert [r.options for r in at.sidebar.radio if r.key == "provider"] == [list(app.PROVIDERS)]


@ui
@pytest.mark.parametrize("name", ORDER)
def test_without_a_key_the_hint_names_the_variable_of_the_provider(use_all, app, name, monkeypatch):
    spec = app.PROVIDERS[name]
    monkeypatch.delenv(spec.key_env)
    at = new_app()
    at.session_state["provider"] = name
    at.session_state["auto_name"] = False
    at.run()
    assert f"Trage links deinen {name} API-Key ein oder setze die Umgebungsvariable {spec.key_env}." in [
        i.value for i in at.info]
