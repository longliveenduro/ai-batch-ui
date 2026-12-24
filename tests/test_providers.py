"""Tests der Anbieter-Beschreibung (Issue #62, Schritte 1 bis 3): Je Anbieter gibt es in providers.PROVIDERS einen
Eintrag mit allem, was die App über ihn wissen muss. Schritt 1: Schlüssel der Felder, Texte und Grenzen des
Formulars. Schritt 2 (Issue #86): die Arten und Endungen von Dateien, die er annimmt, Client, Upload, Start, Abruf und
Abbruch, die Endzustände und die Art des Eintrags im Standardnamen. Schritt 3 (Issue #87): die Stufen der Denktiefe,
das Schreiben in den Cache und die Hinweise zu Preisen und geschätzten Kosten (die Preise stehen in models.MODELS).
Das Hauptskript, fill_form(), die Prüfung der Dateien, der Start, der Abruf, die Denktiefen und die Kosten fragen
diesen Eintrag, statt den Anbieter zu vergleichen, und FORM_KEYS leitet die Schlüssel daraus ab.

Dass die Oberfläche dabei dieselbe geblieben ist, halten die Tests der Anbieter fest (test_openai, test_claude,
test_claude_ui, test_provider_parity, test_background, test_efforts, test_pricing, test_costs, test_ui): Sie lesen
Felder, Hilfetexte, Grenzen und Beträge aus der gerenderten Seite.
"""
import ast
import dataclasses
import os
import re
from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from helpers import (
    MODE_BG,
    PACKAGE_DIR,
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_OPENAI,
    SOURCE_FILES,
    TAB_JOBS,
    captions,
    click,
    docs_text,
    model_field,
    new_app,
    new_claude_app,
    read_history,
    row,
    set_prompts,
    type_model,
)

ui = pytest.mark.ui
ORDER = [PROVIDER_GEMINI, PROVIDER_OPENAI, PROVIDER_CLAUDE]  # Reihenfolge der Auswahl in der Seitenleiste
# Felder, die nur Anbieter mit dem Merkmal setzen: Den Hintergrund-Modus (samt Vergleichshinweis, Starten, Abfragen,
# Abbrechen, Art und Ort des Laufs) haben Gemini und OpenAI (Issue #123), das Cache-Kästchen, das Schreiben in den
# Cache und die Code-Ausführung nur Claude, Endungen, die er trotz passender Art ablehnt, nur Claude, eigene Zusätze zu
# Preisen und Kosten nur wo etwas anders ist, und die Namen erzeugt nur Gemini. Der Test „…come_together“ prüft, dass
# die des Hintergrund-Modus zusammen gesetzt sind oder zusammen fehlen. Den Grund, warum ein Kästchen im Batch gesperrt
# ist, und den Hinweis nach dem Start setzt nur die Code-Ausführung von OpenAI (Issue #127).
BACKGROUND = ("max_background", "background_caption", "comparison_note", "start_background", "fetch_background",
              "cancel_background", "background_label", "background_host")
OPTIONAL = {*BACKGROUND, "batch_window", "cache", "code", "cache_writes", "costs_help", "costs_note", "excluded",
            "creates_names", *(f"{box}.{name}" for box in ("cache", "code") for name in ("batch_reason", "start_note"))}
# Schlüssel der Oberfläche, die kein Anbieter belegen darf
RESERVED = {"provider", "view", "sel", "label_", "jobs_search"}


def text_fields(spec):
    """Alle Textfelder eines Eintrags samt der verschachtelten (MaxOut, CheckField, ExcludedFiles): (Pfad, Wert)."""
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
    Pflichtfeld ganz, scheitert schon der Import (siehe den nächsten Test); hier geht es um leere Werte (auch bei
    optionalen Feldern, sobald sie gesetzt sind)."""
    for spec in app.PROVIDERS.values():
        for path, value in text_fields(spec):
            if path in OPTIONAL and (value is None or value is False):
                continue
            assert value is not None and value not in ("", 0, (), frozenset()), (spec.name, path)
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
        bg_parts = [getattr(spec, name) is not None for name in BACKGROUND]
        assert all(part == spec.has_background for part in bg_parts), spec
        assert (spec.batch_window is None) == spec.has_background, "Der Satz zur Dauer gehört zum Batch-only-Hinweis"
    # die Merkmale, die die README nennt: Hintergrund-Modus bei Gemini und OpenAI, Prompt-Cache nur bei Claude
    assert [n for n, s in app.PROVIDERS.items() if s.has_background] == [PROVIDER_GEMINI, PROVIDER_OPENAI]
    assert [n for n, s in app.PROVIDERS.items() if s.cache] == [PROVIDER_CLAUDE]
    assert [n for n, s in app.PROVIDERS.items() if s.code] == ORDER  # Issue #43, #124, #127
    assert [n for n, s in app.PROVIDERS.items() if s.code and s.code.batch_reason] == [PROVIDER_OPENAI]
    assert [n for n, s in app.PROVIDERS.items() if s.cache_writes] == [PROVIDER_CLAUDE]


def test_entries_cannot_be_changed_after_the_import(app):
    spec = app.PROVIDERS[PROVIDER_CLAUDE]
    for target, name in ((spec, "name"), (spec.max_batch, "cap"), (spec.cache, "label")):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(target, name, "geändert")


def test_the_directory_is_the_last_statement_of_providers_py():
    """Regel 1 in docs/entwickeln.md: Die Beschreibung steht am Ende von providers.py. Seit Schritt 2 (Issue #86)
    nennt sie die Funktionen von gemini, openai_batch und claude_batch, und die kennt nur ein Modul, das sie
    importiert."""
    tree = ast.parse((PACKAGE_DIR / "providers.py").read_text("utf-8"))
    last = tree.body[-1]
    assert isinstance(last, ast.Assign) and [t.id for t in last.targets] == ["PROVIDERS"]


# ---------- Felder, Grenzen, Texte ----------
def test_the_default_of_every_field_lies_between_the_smallest_value_and_the_cap(app):
    for spec in app.PROVIDERS.values():
        for field in filter(None, (spec.max_batch, spec.max_background)):
            assert app.MIN_OUT <= field.default <= field.cap, (spec.name, field.key)


def test_the_field_for_the_maximum_output_follows_the_mode(app):
    for name in (PROVIDER_GEMINI, PROVIDER_OPENAI):  # mit Hintergrund-Modus hat er ein eigenes Feld (eigener Schlüssel)
        spec = app.PROVIDERS[name]
        assert spec.max_out(False) is spec.max_batch and spec.max_out(True) is spec.max_background
        assert spec.max_batch.key != spec.max_background.key
    claude = app.PROVIDERS[PROVIDER_CLAUDE]  # ohne Hintergrund-Modus gilt immer das Feld des Batches
    assert claude.max_out(False) is claude.max_batch and claude.max_out(True) is claude.max_batch


def test_the_background_mode_of_openai_has_the_same_limit_as_its_batch(app):
    """Issue #123: Anders als bei Gemini (Long Decode) bringt der Hintergrund bei OpenAI keine längere Ausgabe."""
    openai = app.PROVIDERS[PROVIDER_OPENAI]
    assert openai.max_background.cap == openai.max_batch.cap
    assert openai.max_background.default == openai.max_batch.default
    gemini = app.PROVIDERS[PROVIDER_GEMINI]
    assert gemini.max_background.cap > gemini.max_batch.cap


def test_the_captions_below_the_form_take_the_number_of_prompts(app):
    for spec in app.PROVIDERS.values():
        for caption in filter(None, (spec.batch_caption, spec.background_caption)):
            assert caption.format(n=7).startswith("7 Prompt(s) erkannt. "), spec.name


def test_the_notes_on_the_duration_of_the_batches_are_the_ones_of_the_providers(app):
    """Die Dauer steht in der Beschreibung (Anbieter ohne Hintergrund-Modus) und nirgends sonst. Bewusst nicht aus ihr
    gelesen, sondern festgehalten: Eine Änderung der Dauer fällt so auf und gehört hier bewusst nachgezogen. Seit Issue
    #123 hat OpenAI den Hintergrund-Modus und damit keinen Batch-only-Hinweis mehr: Nur Claude trägt die Dauer."""
    assert app.PROVIDERS[PROVIDER_OPENAI].batch_window is None
    assert app.PROVIDERS[PROVIDER_CLAUDE].batch_window == (
        "Ergebnis meist innerhalb einer Stunde, spätestens nach 24 Stunden")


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
        "max_batch", "max_bg", "max_openai", "max_openai_bg", "max_claude", "cache_claude", "code_claude",
        "code_gemini", "code_openai", "auto_name", "name_model", "name_think"}


def test_form_keys_of_a_provider_list_every_field_it_shows(app):
    spec = app.PROVIDERS[PROVIDER_CLAUDE]
    assert spec.form_keys() == ("model_claude", "effort_claude", "max_claude", "cache_claude", "code_claude")
    assert app.PROVIDERS[PROVIDER_GEMINI].form_keys() == ("model_gemini", "think", "max_batch", "max_bg", "code_gemini")
    assert app.PROVIDERS[PROVIDER_OPENAI].form_keys() == (
        "model_openai", "effort", "max_openai", "max_openai_bg", "code_openai")


# ---------- Das Formular fragt die Beschreibung ----------
# Das Muster der Messung aus Issue #62
COMPARISON = re.compile(r"PROVIDER_(OPENAI|CLAUDE|GEMINI)|entry_provider\(|provider ==|provider in|provider !=")


def comparisons(path):
    """Die Zeilen, die die Messung aus Issue #62 zählt (grep -E), ohne Kommentare und Docstring-Anfänge."""
    return [line.strip() for line in path.read_text("utf-8").splitlines()
            if COMPARISON.search(line) and not line.lstrip().startswith(("#", '"""'))]


def test_only_config_models_and_providers_name_a_provider_constant():
    """Issue #62, Schritt 1: keine Zweige OpenAI und Claude im Hauptskript und in forms.py. Schritt 2 (Issue #86): auch
    keine für Gemini. Schritt 3 (Issue #87): auch costs.py, pricing.py und efforts.py nennen keinen Anbieter mehr als
    Konstante — Treffer auf PROVIDER_* bleiben im ganzen Quelltext nur in config.py, models.py und providers.py."""
    with_constant = {path.name for path in SOURCE_FILES if "PROVIDER_" in path.read_text("utf-8")}
    assert with_constant == {"config.py", "models.py", "providers.py"}


def test_the_main_script_costs_pricing_and_efforts_have_no_comparison_on_a_provider_left():
    """Die Messung aus Issue #62 (grep nach PROVIDER_*, entry_provider( und provider ==/in/!=): Im Hauptskript waren es
    vor Schritt 1 18 Zeilen, nach ihm 8, seit Schritt 2 keine; seit Schritt 3 (Issue #87) auch in costs.py, pricing.py
    und efforts.py keine mehr. Außerhalb von config.py, models.py und providers.py bleiben nur die drei Stellen ohne
    Anbieternamen: entry_provider(j) in forms.py und views.py sowie „for provider in providers:“ in pricefile.py."""
    for name in ("ai_batch_ui.py", "costs.py", "pricing.py", "efforts.py"):
        path = next(p for p in SOURCE_FILES if p.name == name)
        assert comparisons(path) == [], name
    outside = {p.name: comparisons(p) for p in SOURCE_FILES
               if p.name not in ("config.py", "models.py", "providers.py") and comparisons(p)}
    assert set(outside) == {"forms.py", "pricefile.py", "views.py"}
    assert all(len(lines) == 1 for lines in outside.values()), outside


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
    spec = app.PROVIDERS[PROVIDER_CLAUDE]  # seit Issue #123 der einzige ohne Hintergrund-Modus
    monkeypatch.setitem(app.PROVIDERS, PROVIDER_CLAUDE, dataclasses.replace(spec, batch_window="Ergebnis irgendwann"))
    at = new_claude_app()
    at.run()
    captions = [c.value for c in at.caption]
    assert ("Mit Claude läuft nur der Batch-Modus (50 % Rabatt, Ergebnis irgendwann). "
            "Der Modus „Hintergrund“ ist Gemini und OpenAI vorbehalten.") in captions
    assert not [r for r in at.radio if r.key == "mode"]


@ui
@pytest.mark.parametrize("name,background", [(PROVIDER_GEMINI, False), (PROVIDER_GEMINI, True),
                                             (PROVIDER_OPENAI, False), (PROVIDER_OPENAI, True),
                                             (PROVIDER_CLAUDE, False)])
def test_every_widget_of_the_form_shows_what_the_description_of_its_provider_says(use_all, app, name, background):
    """Die Verdrahtung: Jedes Feld der Beschreibung kommt an dem Widget an, zu dem es gehört (und kein anderes dort).
    Für einen weiteren Anbieter gilt dasselbe, sobald er einen Eintrag hat. Den Wortlaut hält dieser Test nicht fest."""
    spec = app.PROVIDERS[name]
    at = new_app()
    at.session_state["provider"] = name
    at.session_state["auto_name"] = False
    at.run()
    if background:
        at.radio(key="mode").set_value(MODE_BG).run()
    set_prompts(at, "Eins\n\n---\n\nZwei")
    assert not at.exception
    # nach dem Satz zur Liste
    assert model_field(at).key == spec.model_key and model_field(at).help.endswith(spec.model_tooltip)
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
    code_keys = ("code_claude", "code_gemini", "code_openai")  # jeder Anbieter hat sein eigenes, die anderen fehlen
    offered = spec.code is not None and spec.code.offered(background)
    assert [w.key for w in at.checkbox if w.key in code_keys] == ([spec.code.key] if offered else [])
    if offered:
        box = at.checkbox(key=spec.code.key)
        assert (box.label, box.help) == (spec.code.label, spec.code.help)
    elif spec.code:  # gesperrt und leer, darunter der Grund (Issue #127)
        [box] = [w for w in at.checkbox if w.label == spec.code.label]
        assert (box.disabled, box.value, box.help) == (True, False, spec.code.help)
        assert spec.code.batch_reason in shown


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


# ---------- Schritt 2 (Issue #86): Dateien, Client, Upload, Start, Abruf, Abbruch ----------
def test_the_kinds_of_every_provider_are_kinds_the_app_knows_and_every_known_kind_is_taken_by_somebody(app):
    for spec in app.PROVIDERS.values():
        assert spec.kinds and len(set(spec.kinds)) == len(spec.kinds), spec.name
        assert set(spec.kinds) <= set(app.KIND_LABELS), spec.name
    used = {kind for kind, _ in app.FILE_TYPES.values()}
    assert used == set(app.KIND_LABELS) and used <= {kind for s in app.PROVIDERS.values() for kind in s.kinds}


def test_the_excluded_extensions_are_lower_case_extensions_and_the_hint_ends_the_sentence(app):
    for spec in app.PROVIDERS.values():
        if spec.excluded:
            assert all(ext == ext.lower() and ext.startswith(".") for ext in spec.excluded.extensions), spec.name
            assert spec.excluded.hint.endswith(".") and not spec.excluded.hint.startswith("nicht"), spec.name
    assert [n for n, s in app.PROVIDERS.items() if s.excluded] == [PROVIDER_CLAUDE]


def test_the_functions_of_the_entries_are_the_ones_of_the_modules_of_the_providers(app):
    expected = {
        PROVIDER_GEMINI: dict(make_client=app.gemini_client, upload_file=app.upload_file, fetch=app.fetch_gemini_batch,
                              cancel=app.cancel_gemini_batch, parse_line=app.parse_line, cache_writes=None,
                              fetch_background=app.fetch_background, cancel_background=app.cancel_background),
        PROVIDER_OPENAI: dict(make_client=app.openai_client, upload_file=app.upload_file_openai,
                              fetch=app.fetch_openai_batch, cancel=app.cancel_openai_batch,
                              parse_line=app.parse_openai_line, cache_writes=None,
                              fetch_background=app.fetch_openai_background,
                              cancel_background=app.cancel_openai_background),
        PROVIDER_CLAUDE: dict(make_client=app.claude_client, upload_file=app.upload_file_claude,
                              fetch=app.fetch_claude_batch, cancel=app.cancel_claude_batch,
                              parse_line=app.parse_claude_line, cache_writes=app.claude_cache_writes,
                              fetch_background=None, cancel_background=None),  # Claude kennt nur den Batch
    }
    for name, functions in expected.items():
        for field, function in functions.items():
            assert getattr(app.PROVIDERS[name], field) is function, (name, field)
        assert callable(app.PROVIDERS[name].start)
        assert callable(app.PROVIDERS[name].start_background) == app.PROVIDERS[name].has_background


def test_the_label_and_the_host_of_a_background_run_are_the_ones_of_the_provider(app):
    """Issue #123: Art des Eintrags (Tab „Jobs und Ergebnisse“, Preistabelle) und „läuft bei …“ stehen im Eintrag."""
    gemini, openai, claude = (app.PROVIDERS[p] for p in (PROVIDER_GEMINI, PROVIDER_OPENAI, PROVIDER_CLAUDE))
    assert (gemini.background_label, gemini.background_host) == ("Hintergrund (Long Decode)", "Google")
    assert (openai.background_label, openai.background_host) == ("Hintergrund", "OpenAI")  # kein Long Decode
    assert (claude.background_label, claude.background_host) == (None, None)


# ---------- Endzustände ----------
def test_the_final_states_belong_to_the_provider_whose_batch_reports_them(app):
    done = {name: spec.done for name, spec in app.PROVIDERS.items()}
    assert done[PROVIDER_OPENAI] == {"completed", "failed", "cancelled", "expired"}
    assert done[PROVIDER_CLAUDE] == {"ended"}
    batch = {"JOB_STATE_SUCCEEDED", "JOB_STATE_FAILED", "JOB_STATE_CANCELLED", "JOB_STATE_EXPIRED"}
    assert done[PROVIDER_GEMINI] == batch | {"completed", "failed", "cancelled"}  # der Hintergrund-Modus gehört dazu
    for spec in app.PROVIDERS.values():
        assert "in_progress" not in spec.done, spec.name  # ein laufender Lauf ist kein Endzustand


@pytest.mark.parametrize("entry, state, expected", [
    ({"name": "a"}, "JOB_STATE_SUCCEEDED", True),  # Eintrag ohne provider: Gemini
    ({"name": "a"}, "JOB_STATE_RUNNING", False),
    ({"name": "a", "mode": "background"}, "completed", True),  # Hintergrund-Lauf: die Zustände der Interactions API
    ({"name": "a", "mode": "background"}, "in_progress", False),
    ({"name": "a", "provider": PROVIDER_OPENAI}, "expired", True),
    ({"name": "a", "provider": PROVIDER_OPENAI}, "JOB_STATE_SUCCEEDED", False),  # der Zustand eines anderen Anbieters
    ({"name": "a", "provider": PROVIDER_CLAUDE}, "ended", True),
    ({"name": "a", "provider": PROVIDER_CLAUDE}, "canceling", False),
    ({"name": "a", "provider": PROVIDER_CLAUDE}, None, False),
])
def test_is_done_asks_the_final_states_of_the_provider_of_the_entry(app, entry, state, expected):
    assert app.is_done(entry, state) is expected


# ---------- Anbieter eines Eintrags ----------
@pytest.mark.parametrize("name", ORDER)
def test_entry_provider_reads_every_provider_of_the_directory(app, name):
    assert app.entry_provider({"provider": name}) == name
    assert app.entry_spec({"provider": name}) is app.PROVIDERS[name]


@pytest.mark.parametrize("provider", [None, "", "Unbekannt", "gemini", 7, ["Claude"], {"a": 1}])
def test_entry_provider_reads_a_missing_or_unknown_provider_as_gemini(app, provider):
    """Auch ein Wert, der kein Text ist (und sich darum nicht in einem Dict nachschlagen ließe)."""
    assert app.entry_provider({"provider": provider}) == PROVIDER_GEMINI
    assert app.entry_provider({}) == PROVIDER_GEMINI


# ---------- Standardname und Namensvergabe ----------
def test_every_provider_has_a_kind_of_its_own_for_the_default_name_and_the_field_of_the_name(app):
    kinds = [spec.label_kind for spec in app.PROVIDERS.values()]
    assert kinds == ["gemini", "openai", "claude"] and len(set(kinds)) == len(kinds)
    assert all(re.fullmatch(r"[a-z]+", kind) for kind in kinds)  # Teil von label_<Art> und des Standardnamens


def test_the_kind_of_a_run_in_the_background_names_mode_and_provider_only_where_the_mode_exists(app):
    assert app.label_kind(PROVIDER_GEMINI) == "gemini" and app.label_kind(PROVIDER_GEMINI, True) == "background-gemini"
    assert app.label_kind(PROVIDER_OPENAI) == "openai" and app.label_kind(PROVIDER_OPENAI, True) == "background-openai"
    assert app.label_kind(PROVIDER_CLAUDE) == app.label_kind(PROVIDER_CLAUDE, True) == "claude"


def test_the_providers_with_a_background_mode_are_named_for_the_messages(app):
    """Die Meldung beim Start und die Zeile im Formular nennen die Anbieter aus ihren Einträgen, nicht aus dem Code."""
    assert [n for n, s in app.PROVIDERS.items() if s.has_background] == [PROVIDER_GEMINI, PROVIDER_OPENAI]
    assert app.background_providers() == "Gemini und OpenAI"


def test_exactly_one_provider_creates_the_names_and_it_is_gemini(app):
    assert [n for n, s in app.PROVIDERS.items() if s.creates_names] == [PROVIDER_GEMINI]
    assert app.naming_provider() is app.PROVIDERS[PROVIDER_GEMINI]


# ---------- Schritt 3 (Issue #87): Preise, Kosten und Denktiefen ----------
def test_every_provider_lists_its_effort_levels_without_standard_and_its_default_fits(app):
    for name, spec in app.PROVIDERS.items():
        assert isinstance(spec.efforts, tuple) and spec.efforts, name
        assert len(set(spec.efforts)) == len(spec.efforts) and "Standard" not in spec.efforts, name
        assert all(level == level.lower() == level.strip() and level for level in spec.efforts), name
        assert spec.effort_default == "Standard" or spec.effort_default in spec.efforts, name
        assert app.all_levels(name) == list(spec.efforts)


def test_pricing_costs_and_efforts_follow_changes_to_the_entry_of_a_provider(app, monkeypatch):
    spec = app.PROVIDERS[PROVIDER_OPENAI]
    changed = dataclasses.replace(
        spec, efforts=("sanft", "stark"), costs_help="Neuer Infobox-Zusatz.", costs_note="Neuer Kosten-Zusatz.",
        cache_writes=lambda usage: (10_000, D(10_000) * D("1.5")))
    monkeypatch.setitem(app.PROVIDERS, PROVIDER_OPENAI, changed)
    assert app.all_levels(PROVIDER_OPENAI) == ["sanft", "stark"]
    assert "Neuer Infobox-Zusatz." in app.costs_help(PROVIDER_OPENAI)
    assert "Neuer Kosten-Zusatz." in app.costs_note(PROVIDER_OPENAI, "batch")
    # 90.000 frisch × 10 + 10.000 geschrieben × 1,5 × 10 = 1,05 USD Standard, als Batch 0,525 USD
    r = row(**{"in": 100_000, "cached": 0, "think": 0, "out": 0})
    costs = app.run_costs(PROVIDER_OPENAI, "batch", "gpt-6-astra", "2026-10-19T14:38:00", [r])
    assert costs["total"] == D("0.525")


# ---------- Gegenprobe: Ein weiterer Anbieter braucht nur seinen Eintrag (und Zeilen in MODELS) ----------
NEW = "Neu"  # ein erfundener vierter Anbieter


def build_fourth(app):
    """Baut den Eintrag und den Fake-Zustand eines erfundenen vierten Anbieters „Neu“: eigene Dateiarten, Endzustände,
    Denktiefen, Cache-Schreibkosten (dreifacher Eingabepreis), Kostenhinweise und Funktionen."""
    seen = SimpleNamespace(clients=[], uploads=[], starts=[], fetches=[], cancels=[], session={}, state="fertig",
                           rows=[row(model="neu-2", usage={"neu_write": 20_000},
                                     **{"in": 100_000, "cached": 30_000, "think": 10_000, "out": 40_000})])
    base = app.PROVIDERS[PROVIDER_OPENAI]

    def make_client(api_key):
        seen.clients.append(api_key)
        return SimpleNamespace(api_key=api_key)

    def upload_file(client, name, data):
        seen.uploads.append((name, data))
        return f"datei-{len(seen.uploads)}"

    def start(client, request, files, title):
        seen.starts.append((request.model, request.think, list(files), title))
        return "neu-batch-1", app.keyed_prompts(request.prompts)

    def fetch(client, j):
        seen.fetches.append(j["name"])
        rows = seen.rows if seen.state == "fertig" else None
        return seen.state, rows, None, "neu-2" if rows else None

    def cancel(client, j):
        seen.cancels.append(j["name"])

    def cache_writes(usage):
        written = app.token_count(usage, "neu_write")
        return written, D(written) * D(3)

    spec = dataclasses.replace(
        base, name=NEW, key_env="NEU_API_KEY", batch_label="Batch (Neu)", model_key="model_neu",
        effort_key="effort_neu", effort_default="mittel", efforts=("kurz", "mittel", "tief"), label_kind="neu",
        max_batch=dataclasses.replace(base.max_batch, key="max_neu"), kinds=("document",),
        done=frozenset({"fertig", "abgebrochen"}), make_client=make_client, upload_file=upload_file, start=start,
        fetch=fetch, cancel=cancel, cache_writes=cache_writes,
        **dict.fromkeys(BACKGROUND),  # ohne Hintergrund-Modus (OpenAI hat seit Issue #123 einen): Batch-only-Hinweis
        batch_window="Ergebnis nach dem Mittagessen",
        costs_help="Eigener Hilfetext zur Infobox von Neu.",
        costs_note="Das Schreiben in den Cache zählt bei Neu dreifach.")
    return spec, seen


@pytest.fixture
def fourth(app, monkeypatch, rt):
    """Der vierte Anbieter für Logiktests ohne Oberfläche: st und runtime() in providers sind durch Attrappen
    ersetzt."""
    spec, seen = build_fourth(app)
    seen.rows = [row(model="neu-1")]
    monkeypatch.setitem(app.PROVIDERS, NEW, spec)
    providers = app.modules["providers"]
    monkeypatch.setattr(providers, "st", SimpleNamespace(session_state=seen.session))
    monkeypatch.setattr(providers, "runtime", lambda: rt)
    return seen


@pytest.fixture
def fourth_models(models, monkeypatch):
    """Zwei Modelle für „Neu“ in MODELS: neu-1 ist teurer und kennt alle drei Stufen, neu-2 ist günstiger, als bestes
    vorausgewählt und kennt „tief“ nicht."""
    added = (
        models.Model(NEW, "neu-1", efforts=("kurz", "mittel", "tief"),
                     prices=(models.Period((models.Tier(D("10"), D("40"), D("1")),)),)),
        models.Model(NEW, "neu-2", efforts=("kurz", "mittel"), best=True,
                     prices=(models.Period((models.Tier(D("4"), D("20"), D("0.40")),)),)),
    )
    monkeypatch.setattr(models, "MODELS", (*models.MODELS, *added))


def new_request(app, **over):
    base = dict(provider=NEW, model="neu-1", prompts=["Eins", "Zwei"], think="Standard", max_out=1024,
                uploads=[("A.pdf", b"%PDF-1.7 A")])
    return app.StartRequest(**{**base, **over})


def test_a_fourth_provider_takes_what_its_kinds_say_and_the_messages_name_the_others(app, fourth):
    assert app.check_files(NEW, ["a.pdf", "b.txt", "c.md"]) == []
    assert app.check_files(NEW, ["d.png", "e.mp3"]) == [
        "„d.png“: Bilder nimmt Neu nicht an, nur Gemini, OpenAI, Claude.",
        "„e.mp3“: Audio nimmt Neu nicht an, nur Gemini."]
    assert app.check_files(PROVIDER_OPENAI, ["e.mp3"]) == ["„e.mp3“: Audio nimmt OpenAI nicht an, nur Gemini."]
    overview = app.types_overview()
    assert "Bilder (nur Gemini, OpenAI, Claude): " in overview and "Dokumente (nur " not in overview


def test_a_fourth_provider_is_started_through_its_entry_with_its_own_functions_and_name_kind(app, fourth, rt, home):
    client = app.make_client(NEW, "neu-key")
    assert fourth.clients == ["neu-key"]
    steps = []
    result = app.run_start(client, rt, new_request(app), steps.append)
    assert steps == ["Lade Datei 1 von 1 zu Neu hoch …", "Starte …"]
    assert fourth.uploads == [("A.pdf", b"%PDF-1.7 A")]
    assert fourth.starts == [("neu-1", "Standard", ["datei-1"], result.entry["label"])]
    entry = result.entry
    assert entry["provider"] == NEW and entry["name"] == "neu-batch-1" and "cache" not in entry
    assert re.fullmatch(r"neu-\d{8}-\d{4}", entry["label"])  # der Standardname trägt die Art aus dem Eintrag
    assert read_history(home) == [entry]


def test_a_fourth_provider_refuses_a_file_it_does_not_take_and_has_no_background_mode(app, fourth, rt):
    client = app.make_client(NEW, "neu-key")
    with pytest.raises(ValueError, match="Bilder nimmt Neu nicht an"):
        app.run_start(client, rt, new_request(app, uploads=[("foto.png", b"PNG")]), lambda text: None)
    assert fourth.uploads == [] and fourth.starts == []
    with pytest.raises(ValueError, match="Den Modus „Hintergrund“ gibt es nur bei Gemini und OpenAI[.]"):
        app.run_start(client, rt, new_request(app, background=True), lambda text: None)


def test_a_fourth_provider_is_polled_saved_and_cancelled_through_its_entry(app, fourth, rt, home):
    client = app.make_client(NEW, "neu-key")
    entry = app.run_start(client, rt, new_request(app), lambda text: None).entry
    app.refresh(client, entry)
    assert fourth.fetches == ["neu-batch-1"] and fourth.session["res:neu-batch-1"]["state"] == "fertig"
    assert app.is_done(entry, "fertig") and not app.is_done(entry, "ended")  # „ended“ gehört Claude, nicht ihm
    saved = read_history(home)[0]
    assert saved["state"] == "fertig" and saved["api_model"] == "neu-2" and saved["rows"] == [row(model="neu-1")]
    app.cancel_batch(client, entry)
    assert fourth.cancels == ["neu-batch-1"]
    fourth.session.clear()  # eine neue Sitzung: Ohne Abruf kommt der Stand aus der lokalen Sicherung des Endergebnisses
    assert app.batch_info({**entry, "state": "abgebrochen", "rows": None}) == {
        "state": "abgebrochen", "rows": None, "error": None, "model": None}
    assert app.batch_info({**entry, "state": "läuft"}) is None  # kein Endzustand: nichts gesichert, nichts zu zeigen


def test_a_fourth_provider_with_models_gets_prices_costs_efforts_and_pricefile_support(
        app, fourth, fourth_models, home):
    assert app.model_choices(NEW) == ["neu-1", "neu-2"] and app.default_model(NEW) == "neu-2"
    box = app.costs_markdown(NEW, "neu-2")
    assert "| Batch | 2,00 | 10,00 | 0,20 |" in box and "Hintergrund" not in box
    assert "Eigener Hilfetext zur Infobox von Neu." in app.costs_help(NEW)
    assert app.effort_choices(NEW, "neu-2") == ["Standard", "kurz", "mittel"]
    assert "neu-2 kennt laut Doku die Denktiefe „tief“ nicht" in app.effort_note(NEW, "neu-2", "tief")
    assert app.effort_choices(NEW, "neu-9") == ["Standard", "kurz", "mittel", "tief"]  # unbekannt: alle des Anbieters
    assert app.effort_note(NEW, "neu-9", "tief") is None
    # neu-2 (4/20/0,40): 50.000 frisch × 4 + 20.000 geschrieben × 3 × 4 + 30.000 Cache × 0,40 + 50.000 Ausgabe × 20
    # = (200.000 + 240.000 + 12.000 + 1.000.000) / 1 Mio. = 1,452 USD Standard, als Batch 0,726 USD
    r = row(model="neu-2", usage={"neu_write": 20_000},
            **{"in": 100_000, "cached": 30_000, "think": 10_000, "out": 40_000})
    costs = app.run_costs(NEW, "batch", "neu-2", "2026-10-19T14:38:00", [r])
    assert costs["total"] == D("0.726") and costs["other"] is None
    assert "Das Schreiben in den Cache zählt bei Neu dreifach." in app.costs_note(NEW, "batch")
    (home / "conf").mkdir(exist_ok=True)
    (home / "conf" / "prices.toml").write_text(
        '[[price]]\nprovider = "neu"\nmodel = "neu-3"\ninput = 6\noutput = 30\ncache = 0.6\n', "utf-8")
    assert app.current_prices().problems == [] and app.model_choices(NEW) == ["neu-1", "neu-3", "neu-2"]


@ui
def test_a_fourth_provider_runs_through_form_start_poll_cancel_costs_and_efforts_in_the_ui(use_all, app, fourth_models,
                                                                                           monkeypatch, home):
    """Gegenprobe aus Issue #87: Nur Eintrag in PROVIDERS, Fake-Funktionen und Zeilen in MODELS — Formular, Denktiefen,
    Kosten-Infobox, Start, Abruf, Abbruch und geschätzte Kosten laufen ohne weitere Änderung am Code."""
    spec, seen = build_fourth(app)
    seen.state = "läuft"
    monkeypatch.setenv("NEU_API_KEY", "test-neu-key")
    monkeypatch.setitem(app.PROVIDERS, NEW, spec)
    monkeypatch.setattr(app.modules["forms"], "FORM_KEYS", [*app.FORM_KEYS, *spec.form_keys()])
    at = new_app()
    at.session_state["auto_name"] = False
    at.run()
    at.radio(key="provider").set_value(NEW).run()
    assert not at.exception
    assert model_field(at).options == ["neu-1", "neu-2"] and model_field(at).value == "neu-2"
    assert "| Batch | 2,00 | 10,00 | 0,20 |" in at.sidebar.info[0].value
    stand = [c for c in at.sidebar.caption if "Stand der Preise" in c.value][0]
    assert "Eigener Hilfetext zur Infobox von Neu." in stand.help
    assert at.selectbox(key="effort_neu").options == ["Standard", "kurz", "mittel"]
    assert at.selectbox(key="effort_neu").value == "mittel"
    model_field(at).set_value("neu-1").run()
    at.selectbox(key="effort_neu").set_value("tief").run()
    model_field(at).set_value("neu-2").run()
    assert any("neu-2 kennt laut Doku die Denktiefe „tief“ nicht" in w.value for w in at.warning)
    at.selectbox(key="effort_neu").set_value("mittel").run()
    type_model(at, "model_neu", "neu-9")
    assert at.selectbox(key="effort_neu").options == ["Standard", "kurz", "mittel", "tief"] and not at.warning
    model_field(at).set_value("neu-2").run()
    set_prompts(at, "Frage an Neu")
    click(at, "Batch starten")
    assert not at.exception and seen.starts == [("neu-2", "mittel", [], read_history(home)[0]["label"])]
    at.session_state["view"] = TAB_JOBS
    at.run()
    assert seen.fetches == ["neu-batch-1"]
    click(at, "Batch abbrechen")
    assert seen.cancels == ["neu-batch-1"]
    seen.state = "fertig"
    click(at, "Status prüfen / Ergebnisse laden")  # beendet den Lauf, ein Rerun dahinter zeigt die Kosten
    at.run()
    assert not at.exception
    total = [c for c in at.caption if c.value.startswith("Geschätzte Kosten:")][0]
    assert total.value == "Geschätzte Kosten: 0,726 USD als Batch."
    assert "Das Schreiben in den Cache zählt bei Neu dreifach." in total.help
