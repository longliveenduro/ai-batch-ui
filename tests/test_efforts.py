"""Tests der Denktiefe je Modell (Issue #10): Das Feld „Denktiefe“ ist eine Combobox mit den Stufen, die das gewählte
Modell laut Anbieter kennt. Ein anderer Name lässt sich eintippen, und ein Modell, das die Modelltabelle nicht kennt,
bietet alle Stufen des Anbieters an. Die Stufen stehen in der Modelltabelle (models.MODELS, Feld efforts, Issue #64),
ihren Aufbau prüft test_models.py.

Die Stufen in den Tests sind die der Modellseiten der Anbieter (Stand EFFORTS_AS_OF, Quellen in der README,
„Verifikationsstand und Quellen“). Ob sie heute noch stimmen, prüft kein Test.
"""
import re
import typing

import pytest

from fakes import FakeClaude, FakeGemini, FakeOpenAI, install, install_claude, install_openai
from helpers import (
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_OPENAI,
    TAB_JOBS,
    batch_entry,
    button,
    claude_entry,
    click,
    docs_text,
    model_field,
    new_app,
    new_claude_app,
    new_openai_app,
    openai_entry,
    sent_to_browser,
    set_prompts,
    type_effort,
    type_model,
    write_history,
)

ui = pytest.mark.ui
EFFORT_KEYS = {PROVIDER_GEMINI: "think", PROVIDER_OPENAI: "effort", PROVIDER_CLAUDE: "effort_claude"}
MODEL_KEYS = {PROVIDER_GEMINI: "model_gemini", PROVIDER_OPENAI: "model_openai", PROVIDER_CLAUDE: "model_claude"}
NO_NONE = ["low", "medium", "high", "xhigh", "max"]
ALL_FIVE = ["low", "medium", "high", "xhigh", "max"]
# Die Stufen laut Modellseiten (Stand 18.12.2026). Bewusst nicht aus models.MODELS gelesen: Der Test hält fest, was
# die Doku sagt. Eine Änderung der Tabelle fällt so auf und gehört hier bewusst nachgezogen.
FACTS = [
    (PROVIDER_GEMINI, "gemini-4-carbon", ["low", "medium", "high"]),
    (PROVIDER_GEMINI, "gemini-4-neon", ["low", "medium", "high", "xhigh"]),
    (PROVIDER_GEMINI, "gemini-helium", ["minimal", "low", "medium", "high", "xhigh"]),
    (PROVIDER_GEMINI, "gemini-4-hydrogen", ["low", "medium", "high", "xhigh"]),
    (PROVIDER_GEMINI, "gemini-4-argon", ["low", "medium", "high"]),
    (PROVIDER_OPENAI, "gpt-6-astra", NO_NONE),
    (PROVIDER_OPENAI, "gpt-6.3-astra", NO_NONE),
    (PROVIDER_OPENAI, "gpt-6.2-sol", NO_NONE),
    (PROVIDER_OPENAI, "gpt-6.1-terra", ["none", *NO_NONE]),
    (PROVIDER_OPENAI, "gpt-6-luna", ["none", *NO_NONE]),
    (PROVIDER_OPENAI, "gpt-6.2-astra", NO_NONE),
    (PROVIDER_CLAUDE, "claude-fable-5-2", ALL_FIVE),
    (PROVIDER_CLAUDE, "claude-opus-5-5", ALL_FIVE),
    (PROVIDER_CLAUDE, "claude-sonnet-5-5", ALL_FIVE),
    (PROVIDER_CLAUDE, "claude-haiku-5-5", ALL_FIVE),
]
ALL_LEVELS = {PROVIDER_GEMINI: ["minimal", "low", "medium", "high", "xhigh"],
              PROVIDER_OPENAI: ["none", "minimal", "low", "medium", "high", "xhigh", "max"],
              PROVIDER_CLAUDE: ALL_FIVE}


@pytest.fixture
def efforts(app):
    """Das Modul efforts."""
    return app.modules["efforts"]


def effort_box(at, provider):
    return at.selectbox(key=EFFORT_KEYS[provider])


def notes(at):
    """Die Hinweise zur Denktiefe, die gerade auf der Seite stehen."""
    return [w.value for w in at.warning if "kennt laut Doku die Denktiefe" in w.value]


# ---------- Tabelle und Optionen (Logik) ----------
@pytest.mark.parametrize("provider, model, expected", FACTS)
def test_the_levels_of_every_model_are_those_of_the_provider_docs(efforts, provider, model, expected):
    assert efforts.effort_levels(provider, model) == (expected, True)


def test_the_facts_list_exactly_the_models_of_the_table(models):
    """Ein Modell mehr oder weniger in der Tabelle fällt hier auf: Seine Denktiefen gehören dann in FACTS."""
    assert {(p, m) for p, m, _ in FACTS} == {(model.provider, model.name) for model in models.MODELS}


def test_standard_is_the_same_first_option_of_every_provider_list(efforts, app):
    assert efforts.STANDARD == "Standard"
    for name, spec in app.PROVIDERS.items():  # Issue #87: Die Stufen stehen ohne „Standard“ im Eintrag
        assert efforts.STANDARD not in spec.efforts
        assert efforts.effort_choices(name, "")[0] == efforts.STANDARD


@pytest.mark.parametrize("provider", [PROVIDER_GEMINI, PROVIDER_OPENAI, PROVIDER_CLAUDE])
def test_a_model_without_an_entry_offers_all_levels_of_the_provider(efforts, provider):
    for unknown in ("gibt-es-nicht-9", "", None):  # auch ein leeres Feld ist kein Fehler
        assert efforts.effort_levels(provider, unknown) == (ALL_LEVELS[provider], False)
    assert efforts.effort_choices(provider, "gibt-es-nicht-9") == ["Standard", *ALL_LEVELS[provider]]


def test_an_unknown_provider_is_read_like_gemini(efforts):
    assert efforts.all_levels("Unbekannt") == ALL_LEVELS[PROVIDER_GEMINI]


@pytest.mark.parametrize("typed, listed", [
    ("GPT-6-Astra", True), ("  gpt-6-astra  ", True), ("gpt-6-astra-2026-09-01", True),  # Schreibweise und Stand
    ("models/gemini-4-neon", True),  # der Vorspann von Google
    ("gpt-6-astra-pro", False),  # eine andere Fassung ist ein anderes Modell
])
def test_the_model_name_is_read_like_the_prices_do(efforts, typed, listed):
    provider = PROVIDER_GEMINI if "gemini" in typed else PROVIDER_OPENAI
    assert efforts.effort_levels(provider, typed)[1] is listed


def test_the_choices_start_with_standard_and_keep_a_current_value_the_model_does_not_list(efforts):
    assert efforts.effort_choices(PROVIDER_OPENAI, "gpt-6-astra") == ["Standard", *NO_NONE]
    assert efforts.effort_choices(PROVIDER_OPENAI, "gpt-6-astra", "none") == ["Standard", *NO_NONE, "none"]
    assert efforts.effort_choices(PROVIDER_OPENAI, "gpt-6-astra", "high") == ["Standard", *NO_NONE]  # nicht doppelt
    assert efforts.effort_choices(PROVIDER_OPENAI, "gpt-6-astra", None) == ["Standard", *NO_NONE]
    assert efforts.effort_choices(PROVIDER_GEMINI, "gemini-4-carbon", "Standard") == [
        "Standard", "low", "medium", "high"]


def test_the_note_names_the_model_and_the_levels_it_knows(efforts):
    note = efforts.effort_note(PROVIDER_OPENAI, "gpt-6-astra", "none")
    assert "gpt-6-astra kennt laut Doku die Denktiefe „none“ nicht" in note
    assert "bekannt: low, medium, high, xhigh, max" in note and "18.12.2026" in note
    assert efforts.effort_note(PROVIDER_OPENAI, "gpt-6-astra-2026-09-01", "none").startswith("gpt-6-astra kennt")


def test_there_is_no_note_for_standard_for_a_listed_level_or_for_a_model_without_an_entry(efforts):
    assert efforts.effort_note(PROVIDER_OPENAI, "gpt-6-astra", "Standard") is None
    assert efforts.effort_note(PROVIDER_OPENAI, "gpt-6-astra", "low") is None
    assert efforts.effort_note(PROVIDER_OPENAI, "gpt-9-nova", "none") is None  # das Modell kennt die Tabelle nicht
    assert efforts.effort_note(PROVIDER_OPENAI, "gpt-9-nova", "ultra") is None
    assert efforts.effort_note(PROVIDER_GEMINI, "gemini-4-carbon", "xhigh")  # nur Neon, Hydrogen und Helium
    assert efforts.effort_note(PROVIDER_GEMINI, "gemini-helium", "minimal") is None  # Helium kennt minimal
    assert efforts.effort_note(PROVIDER_GEMINI, "gemini-4-hydrogen", "minimal")  # Hydrogen lehnt minimal ab


# ---------- Abgleich mit dem Schema der SDKs und der Doku ----------
def sdk_levels(provider):
    """Die Stufen, die das installierte SDK in seinen Typen kennt (alle Modelle zusammen, nicht je Modell)."""
    if provider == PROVIDER_OPENAI:
        from openai.types.shared import ReasoningEffort
        found = typing.get_args(ReasoningEffort)
    elif provider == PROVIDER_CLAUDE:
        from anthropic.types import OutputConfigParam
        found = typing.get_args(typing.get_type_hints(OutputConfigParam)["effort"])
    else:
        from google.genai.types import ThinkingLevel
        return {level.value.lower() for level in ThinkingLevel} - {"thinking_level_unspecified"}
    literals = [typing.get_args(arg) for arg in found if typing.get_origin(arg) is typing.Literal]
    return set(literals[0]) if literals else set()


@pytest.mark.parametrize("provider", [PROVIDER_GEMINI, PROVIDER_OPENAI, PROVIDER_CLAUDE])
def test_the_levels_are_ones_the_sdk_schema_knows(efforts, provider):
    """Gleicht die Stufen mit den Typen des SDK ab, damit ein Tippfehler (etwa xhihg) auffällt. Das Schema kennt die
    Stufen nur für alle Modelle zusammen, nicht je Modell: Welches Modell welche kennt, steht nur in der Doku."""
    try:
        known = sdk_levels(provider)
    except (ImportError, KeyError) as error:
        pytest.skip(f"Dieses SDK kennt den Typ der Denktiefe nicht: {error}")
    if not known:
        pytest.skip("Dieses SDK nennt die Stufen nicht in einer Aufzählung")
    unknown = set(efforts.all_levels(provider)) - known
    assert not unknown, f"Diese Stufen stehen nicht im Schema des SDK ({provider}): {sorted(unknown)}"


def test_the_date_of_the_table_is_named_with_its_constant_in_the_readme(efforts):
    docs = docs_text()
    day = f"{efforts.EFFORTS_AS_OF:%d.%m.%Y}"
    assert re.search(rf"{day}[^\n]*`EFFORTS_AS_OF`|`EFFORTS_AS_OF`[^\n]*{day}", docs), (
        f"Die Doku muss den Stand {day} der Denktiefen nennen, zusammen mit `EFFORTS_AS_OF`")


# ---------- Oberfläche: die Liste folgt dem Modell ----------
@ui
@pytest.mark.parametrize("provider, expected", [
    (PROVIDER_GEMINI, ["Standard", "low", "medium", "high"]),  # gemini-4-carbon
    (PROVIDER_OPENAI, ["Standard", *NO_NONE]),  # gpt-6.3-astra lehnt „none“ ab
    (PROVIDER_CLAUDE, ["Standard", *ALL_FIVE]),  # claude-fable-5-2
])
def test_every_provider_offers_the_levels_of_its_preselected_model(use_all, provider, expected):
    at = new_app()
    at.run()
    at.radio(key="provider").set_value(provider)
    at.run()
    box = effort_box(at, provider)
    assert not at.exception and box.options == expected
    assert box.proto.accept_new_options is True, "ohne das ließe sich keine andere Stufe eintippen"
    assert box.proto.required is True, "das Feld lässt sich nicht leeren"
    assert box.label == "Denktiefe"
    assert not notes(at)  # die Voreinstellung passt zum Modell


@ui
@pytest.mark.parametrize("provider, model, levels", FACTS)
def test_the_levels_follow_the_model_picked_in_the_sidebar(use_all, provider, model, levels):
    at = new_app()
    at.run()
    at.radio(key="provider").set_value(provider)
    at.run()
    box = model_field(at)
    if model in box.options:
        box.set_value(model)
        at.run()
    else:
        type_model(at, MODEL_KEYS[provider], model)
    assert not at.exception and effort_box(at, provider).options == ["Standard", *levels]


@ui
@pytest.mark.parametrize("provider, typed", [(PROVIDER_GEMINI, "gemini-9-xenon"), (PROVIDER_OPENAI, "gpt-9-nova"),
                                             (PROVIDER_CLAUDE, "claude-nova-9")])
def test_a_typed_model_without_an_entry_offers_all_levels_and_no_note(use_all, provider, typed):
    at = new_app()
    at.run()
    at.radio(key="provider").set_value(provider)
    at.run()
    type_model(at, MODEL_KEYS[provider], typed)
    assert not at.exception and effort_box(at, provider).options == ["Standard", *ALL_LEVELS[provider]]
    type_effort(at, EFFORT_KEYS[provider], ALL_LEVELS[provider][0])
    assert not at.exception and not notes(at)  # was die Tabelle nicht kennt, tadelt sie nicht


@ui
def test_the_help_of_the_field_names_the_date_of_the_table(use_all, efforts):
    at = new_app()
    at.run()
    day = f"{efforts.EFFORTS_AS_OF:%d.%m.%Y}"
    assert (at.selectbox(key="think").help.startswith("Die Liste nennt die Stufen")
            and day in at.selectbox(key="think").help)
    assert "thinking_level" in at.selectbox(key="think").help


# ---------- Oberfläche: freie Eingabe ----------
@ui
def test_a_typed_level_is_kept_and_stays_in_the_list_until_another_one_is_picked(use_all):
    at = new_app()
    at.run()
    at.radio(key="provider").set_value(PROVIDER_OPENAI)
    at.run()
    listed = ["Standard", *NO_NONE]
    type_effort(at, "effort", "ultra")
    assert not at.exception and at.selectbox(key="effort").value == "ultra"
    assert at.selectbox(key="effort").options == [*listed, "ultra"]  # der eigene Name steht hinten
    at.run()  # ein weiterer Lauf ändert nichts
    assert not at.exception and at.selectbox(key="effort").value == "ultra"
    sent_to_browser(at.selectbox(key="effort"), "ultra")
    at.selectbox(key="effort").set_value("low")
    at.run()
    assert at.selectbox(key="effort").value == "low" and at.selectbox(key="effort").options == listed  # weg


@ui
def test_a_typed_level_is_sent_to_the_openai_api_as_typed(monkeypatch):
    fake = install_openai(monkeypatch, FakeOpenAI())
    at = new_openai_app()
    at.run()
    type_model(at, "model_openai", "gpt-9-nova")
    type_effort(at, "effort", "ultra")
    set_prompts(at, "Frage")
    click(at, "Batch starten")
    assert not at.exception and not at.error and "läuft" in at.success[0].value
    assert fake.batch_requests[0]["body"]["reasoning"] == {"effort": "ultra"}


@ui
def test_a_typed_level_is_sent_to_the_claude_api_as_typed(monkeypatch):
    fake = install_claude(monkeypatch, FakeClaude())
    at = new_claude_app()
    at.run()
    type_model(at, "model_claude", "claude-nova-9")
    type_effort(at, "effort_claude", "ultra")
    set_prompts(at, "Frage")
    click(at, "Batch starten")
    assert not at.exception and not at.error and "läuft" in at.success[0].value
    assert fake.batch_requests[0]["params"]["output_config"] == {"effort": "ultra"}


@ui
def test_a_typed_level_is_sent_to_the_gemini_api_as_typed(monkeypatch):
    fake = install(monkeypatch, FakeGemini())
    at = new_app()
    at.run()
    type_model(at, "model_gemini", "gemini-9-xenon")
    type_effort(at, "think", "ultra")
    set_prompts(at, "Frage")
    click(at, "Batch starten")
    assert not at.exception and not at.error and "läuft" in at.success[0].value
    assert fake.batch_requests[0]["request"]["generation_config"]["thinking_config"] == {"thinking_level": "ultra"}


@ui
def test_spaces_around_a_typed_level_are_dropped(monkeypatch):
    fake = install_openai(monkeypatch, FakeOpenAI())
    at = new_openai_app()
    at.run()
    type_effort(at, "effort", "  xhigh ")
    set_prompts(at, "Frage")
    click(at, "Batch starten")
    assert not at.exception and fake.batch_requests[0]["body"]["reasoning"] == {"effort": "xhigh"}


# ---------- Oberfläche: Hinweis bei einer Stufe, die das Modell nicht kennt ----------
@ui
def test_a_level_the_model_does_not_list_gets_a_note_but_the_start_stays_possible(use_all):
    at = new_app()
    at.run()
    at.radio(key="provider").set_value(PROVIDER_OPENAI)
    at.run()
    model_field(at).set_value("gpt-6-luna")
    at.run()  # erst jetzt kennt das Feld „Denktiefe“ die Stufe „none“ von gpt-6-luna
    at.selectbox(key="effort").set_value("none")
    at.run()
    assert not at.exception and not notes(at)
    model_field(at).set_value("gpt-6-astra")  # gpt-6-astra lehnt „none“ ab
    at.run()
    assert not at.exception and at.selectbox(key="effort").value == "none"  # die Stufe bleibt stehen, nichts springt
    assert at.selectbox(key="effort").options == ["Standard", *NO_NONE, "none"]  # sichtbar und wählbar
    assert len(notes(at)) == 1 and "gpt-6-astra kennt laut Doku die Denktiefe „none“ nicht" in notes(at)[0]
    assert not button(at, "Batch starten").disabled
    at.selectbox(key="effort").set_value("low")
    at.run()
    assert not notes(at) and at.selectbox(key="effort").options == ["Standard", *NO_NONE]  # der Hinweis geht weg


@ui
def test_gemini_neon_knows_xhigh_but_carbon_gets_a_note(use_all):
    at = new_app()
    at.run()
    assert at.selectbox(key="think").value == "high" and not notes(at)  # die Voreinstellung der App
    model_field(at).set_value("gemini-4-neon")
    at.run()
    at.selectbox(key="think").set_value("xhigh")
    at.run()
    assert not at.exception and "xhigh" in at.selectbox(key="think").options and not notes(at)
    model_field(at).set_value("gemini-4-carbon")
    at.run()
    assert at.selectbox(key="think").value == "xhigh" and len(notes(at)) == 1
    assert "gemini-4-carbon kennt laut Doku die Denktiefe „xhigh“ nicht (bekannt: low, medium, high)" in notes(at)[0]


@ui
def test_a_typed_level_a_known_model_does_not_list_gets_a_note_too(use_all):
    at = new_app()
    at.run()
    at.radio(key="provider").set_value(PROVIDER_CLAUDE)
    at.run()
    type_effort(at, "effort_claude", "minimal")
    assert not at.exception and len(notes(at)) == 1 and "claude-fable-5-2 kennt" in notes(at)[0]


@ui
def test_standard_never_gets_a_note(use_all):
    at = new_app()
    at.run()
    for provider in (PROVIDER_OPENAI, PROVIDER_CLAUDE, PROVIDER_GEMINI):
        at.radio(key="provider").set_value(provider)
        at.run()
        effort_box(at, provider).set_value("Standard")
        at.run()
        assert not at.exception and not notes(at)


# ---------- Oberfläche: Eingaben übernehmen und Anbieterwechsel ----------
@ui
def test_reuse_inputs_restores_an_own_level_of_an_openai_entry(use_all, home):
    entry = openai_entry(think="ultra", model="gpt-9-nova", prompts={"prompt-1": "Eins"})  # ein Modell ohne Eintrag
    write_history(home, [entry])
    at = new_app(TAB_JOBS)
    at.run()
    at.button(key="reuse:" + entry["name"]).click()
    at.run()
    assert not at.exception and at.radio(key="provider").value == PROVIDER_OPENAI
    assert at.selectbox(key="effort").value == "ultra" and "ultra" in at.selectbox(key="effort").options
    assert not notes(at)  # gpt-9-nova kennt die Tabelle nicht


@ui
def test_reuse_inputs_restores_xhigh_of_a_gemini_neon_entry_without_a_note(use_all, home):
    entry = batch_entry(think="xhigh", model="gemini-4-neon")
    write_history(home, [entry])
    at = new_app(TAB_JOBS)
    at.run()
    at.button(key="reuse:" + entry["name"]).click()
    at.run()
    assert not at.exception and at.selectbox(key="think").value == "xhigh" and not notes(at)
    assert at.selectbox(key="think").options == ["Standard", "low", "medium", "high", "xhigh"]


@ui
def test_reuse_inputs_of_a_retired_argon_entry_keeps_its_levels_and_warns_for_xhigh(use_all, home):
    entry = batch_entry(think="xhigh", model="gemini-4-argon")
    write_history(home, [entry])
    at = new_app(TAB_JOBS)
    at.run()
    at.button(key="reuse:" + entry["name"]).click()
    at.run()
    assert not at.exception and at.selectbox(key="think").value == "xhigh"
    assert at.selectbox(key="think").options == ["Standard", "low", "medium", "high", "xhigh"]
    assert len(notes(at)) == 1 and "gemini-4-argon kennt laut Doku die Denktiefe „xhigh“ nicht" in notes(at)[0]


@ui
def test_reuse_inputs_of_an_old_entry_without_a_level_leaves_the_field_alone(use_all, home):
    entry = batch_entry(model="gemini-4-neon")
    entry.pop("think")  # ältere Einträge kennen das Feld nicht
    write_history(home, [entry])
    at = new_app(TAB_JOBS)
    at.run()
    at.button(key="reuse:" + entry["name"]).click()
    at.run()
    assert not at.exception and at.selectbox(key="think").value == "high" and not notes(at)  # die Voreinstellung


@ui
def test_reuse_inputs_ignores_a_stored_level_that_is_not_text(use_all, home):
    entry = claude_entry(think=7)  # von Hand beschädigt
    write_history(home, [entry])
    at = new_app(TAB_JOBS)
    at.run()
    at.button(key="reuse:" + entry["name"]).click()
    at.run()
    assert not at.exception and at.selectbox(key="effort_claude").value == "Standard"


@ui
@pytest.mark.parametrize("provider", [PROVIDER_GEMINI, PROVIDER_OPENAI, PROVIDER_CLAUDE])
def test_an_own_level_survives_a_visit_to_another_provider(use_all, provider):
    at = new_app()
    at.run()
    at.radio(key="provider").set_value(provider)
    at.run()
    type_effort(at, EFFORT_KEYS[provider], "ultra")
    other = PROVIDER_CLAUDE if provider == PROVIDER_OPENAI else PROVIDER_OPENAI
    at.radio(key="provider").set_value(other)
    at.run()
    at.radio(key="provider").set_value(provider)
    at.run()
    assert not at.exception
    sent_to_browser(effort_box(at, provider), "ultra")
    assert "ultra" in effort_box(at, provider).options
