"""Tests der Modelltabelle (Issue #64) und der Modell-Combobox (Issue #11): Die Tabelle models.MODELS hat je Modell
einen Eintrag mit Anbieter, Preisen, Denktiefen und dem Kennzeichen „bestes Modell“. Die Liste der Modelle im Feld
„Modell“ kommt aus ihr, das teuerste steht vorn, und ein anderer Name lässt sich eintippen. Vorausgewählt ist das beste
Modell des Anbieters (Issue #45), nicht das erste.

Die Preise und die Reihenfolge in den Tests sind die der Preisseiten (Stand PRICES_AS_OF, Quellen in der README,
„Verifikationsstand und Quellen“). Ob sie heute noch stimmen, prüft kein Test. Welche Denktiefen die Modelle kennen,
hält test_efforts.py fest.
"""
import dataclasses
from datetime import date
from decimal import Decimal as D

import pytest

from fakes import FakeGemini, install
from helpers import (
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_OPENAI,
    TAB_JOBS,
    batch_entry,
    click,
    model_field,
    new_app,
    openai_entry,
    set_prompts,
    type_model,
    write_history,
)

ui = pytest.mark.ui
BEFORE, CHANGE = date(2026, 11, 20), date(2026, 12, 1)  # Tag vor dem Preiswechsel bei Gemini 4 und sein erster Tag
OPENAI_LIST = ["gpt-6-astra", "gpt-6.3-astra", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna"]
CLAUDE_LIST = ["claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"]
KEYS = {PROVIDER_GEMINI: "model_gemini", PROVIDER_OPENAI: "model_openai", PROVIDER_CLAUDE: "model_claude"}
# Die besten Modelle laut Issue #45 (Stand 18.12.2026). Bewusst nicht aus models.MODELS gelesen: Der Test hält fest,
# was das Issue verlangt. Eine Änderung des Kennzeichens fällt so auf und gehört hier bewusst nachgezogen.
BEST = {PROVIDER_GEMINI: "gemini-4-carbon", PROVIDER_OPENAI: "gpt-6.3-astra", PROVIDER_CLAUDE: "claude-fable-5-2"}
# womit ihre Namen beginnen
PREFIXES = {PROVIDER_GEMINI: "gemini-", PROVIDER_OPENAI: "gpt-", PROVIDER_CLAUDE: "claude-"}


# ---------- Die Tabelle (Aufbau, Issue #64) ----------
def test_the_table_has_the_three_providers_in_the_order_of_the_app(models, app):
    assert list(models.built_in()) == list(app.PROVIDERS) == list(PREFIXES)


def test_every_entry_names_a_provider_and_a_clean_name_that_exists_only_once(models):
    seen = set()
    for model in models.MODELS:
        assert model.provider in PREFIXES, model
        assert model.name.startswith(PREFIXES[model.provider]), model.name
        assert model.name == model.name.lower() == model.name.strip(), model.name
        assert (model.provider, model.name) not in seen, f"{model.name} steht doppelt in der Tabelle"
        seen.add((model.provider, model.name))


def test_the_selection_shows_at_most_max_models_per_provider(models):
    for provider, by_name in models.built_in().items():
        selectable = [name for name, model in by_name.items() if not model.retired]
        assert 1 <= len(selectable) <= models.MAX_MODELS, (
            f"{provider}: Die Auswahl zeigt höchstens {models.MAX_MODELS} Modelle")


def test_the_prices_of_every_model_make_sense(models):
    for model in models.MODELS:
        periods = model.prices
        assert periods and periods[0].since is None, model.name  # der erste Preisstand gilt von jeher
        starts = [p.since for p in periods[1:]]
        assert None not in starts and starts == sorted(set(starts)), model.name  # danach nach Tag, ohne Doppelte
        assert all(isinstance(since, date) for since in starts), model.name
        for period in periods:
            bounds = [t.up_to for t in period.tiers]
            assert (bounds[-1] is None and None not in bounds[:-1]
                    and bounds[:-1] == sorted(set(bounds[:-1]))), model.name
            for tier in period.tiers:
                assert all(isinstance(x, D) for x in (tier.input, tier.output, tier.cache)), (
                    f"{model.name}: kein Decimal")
                assert 0 < tier.cache < tier.input < tier.output, f"{model.name}: Die Preise ergeben keinen Sinn"


def test_the_efforts_of_every_model_are_in_order_without_duplicates_and_without_standard(models, app):
    for model in models.MODELS:
        everything = app.all_levels(model.provider)
        assert model.efforts and "Standard" not in model.efforts, f"{model.name}: leer oder mit „Standard“"
        assert list(model.efforts) == [x for x in everything if x in model.efforts], (
            f"{model.name}: doppelt, unbekannt oder nicht geordnet")


def test_every_provider_has_exactly_one_best_model(models):
    for provider, by_name in models.built_in().items():
        best = [name for name, model in by_name.items() if model.best]
        assert len(best) == 1, f"{provider}: Das Kennzeichen best trägt genau ein Modell, nicht {best}"
        assert not by_name[best[0]].retired, f"{provider}: Das beste Modell {best[0]} muss auswählbar sein"
        assert models.best_model(provider) == best[0]
    assert models.best_model("Unbekannt") is None


def test_retired_models_are_ignored_for_best_and_may_exceed_max_models(pricing, models, monkeypatch):
    # OpenAI hat insgesamt 6 Einträge in MODELS (5 auswählbar, 1 retired=True): MAX_MODELS gilt nur für die Auswahl.
    openai_all = models.built_in()[PROVIDER_OPENAI]
    assert len(openai_all) > models.MAX_MODELS
    assert sum(not m.retired for m in openai_all.values()) <= models.MAX_MODELS
    patched = tuple(dataclasses.replace(m, retired=True) if m.provider == PROVIDER_OPENAI and m.best else m
                    for m in models.MODELS)
    monkeypatch.setattr(models, "MODELS", patched)
    assert models.best_model(PROVIDER_OPENAI) is None
    assert pricing.default_model(PROVIDER_OPENAI, BEFORE) == "gpt-6-astra"


def test_the_entries_are_frozen_and_a_typo_in_a_field_name_is_an_error(models):
    model = models.MODELS[0]
    for frozen, field, value in [(model, "best", False), (model, "retired", True),
                                 (model.prices[0], "since", date(2030, 1, 1)),
                                 (model.prices[0].tiers[0], "output", D("1"))]:
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(frozen, field, value)
    with pytest.raises(TypeError):
        models.Model(model.provider, model.name, prise=model.prices)  # ein Tippfehler im Namen eines Felds
    with pytest.raises(TypeError):
        models.Model(model.provider, model.name, model.prices)  # die Preise nur mit Namen, nie nach Stelle
    with pytest.raises(TypeError):
        models.Model(model.provider, model.name, model.prices, True)  # retired nur mit Namen


def test_built_in_returns_a_new_dict_each_time(models):
    changed = models.built_in()
    changed["Gemini"].pop("gemini-4-neon")
    changed["Neu"] = {}
    assert "gemini-4-neon" in models.built_in()["Gemini"] and "Neu" not in models.built_in()


# ---------- Liste und Voreinstellung (Logik) ----------
@pytest.mark.parametrize("provider, day, expected", [
    # Vor dem Preiswechsel ist Neon (3/15) teurer als Carbon (2/10), danach ist Carbon es (4/20)
    (PROVIDER_GEMINI, BEFORE, ["gemini-4-neon", "gemini-4-carbon", "gemini-helium", "gemini-4-hydrogen"]),
    (PROVIDER_GEMINI, CHANGE, ["gemini-4-carbon", "gemini-4-neon", "gemini-helium", "gemini-4-hydrogen"]),
    # gpt-6-astra (10/50) steht vor dem neueren gpt-6.3-astra (8/40): Die Reihenfolge folgt dem Preis, nicht dem Alter
    (PROVIDER_OPENAI, BEFORE, OPENAI_LIST),
    (PROVIDER_OPENAI, CHANGE, OPENAI_LIST),
    (PROVIDER_CLAUDE, BEFORE, CLAUDE_LIST),
    (PROVIDER_CLAUDE, CHANGE, CLAUDE_LIST),
])
def test_the_list_is_the_model_table_sorted_by_cost_from_high_to_low(pricing, models, provider, day, expected):
    choices = pricing.model_choices(provider, day)
    assert choices == expected
    assert set(expected) == {name for name, m in models.built_in()[provider].items() if not m.retired}
    assert "gemini-4-argon" not in choices and "gpt-6.2-astra" not in choices


def test_the_costs_never_rise_along_the_list(pricing, models):
    for provider in models.built_in():
        for day in (BEFORE, CHANGE, date(2027, 6, 1)):
            names = pricing.model_choices(provider, day)
            outputs = [pricing.model_costs(provider, name, day)["rows"][0][2] for name in names]  # erste Zeile: Batch
            assert outputs == sorted(outputs, reverse=True), f"{provider} am {day}: {names}"


def test_models_with_the_same_price_keep_the_order_of_the_table(pricing, models, monkeypatch):
    def entry(name, price_in, price_out, cached):
        tier = models.Tier(D(price_in), D(price_out), D(cached))
        return models.Model("X", name, prices=(models.Period((tier,)),))
    monkeypatch.setattr(models, "MODELS", (entry("zweites", "2", "10", "0.10"), entry("billig", "1", "5", "0.05"),
                                           entry("erstes", "2", "10", "0.10"), entry("teuer", "3", "15", "0.15")))
    assert pricing.model_choices("X", BEFORE) == ["teuer", "zweites", "erstes", "billig"]  # nicht nach dem Alphabet
    assert pricing.model_choices(PROVIDER_GEMINI, BEFORE) == []  # ein Anbieter ohne Eintrag: leere Liste
    monkeypatch.undo()
    assert pricing.model_choices(PROVIDER_GEMINI, CHANGE)[-2:] == ["gemini-helium", "gemini-4-hydrogen"]  # Gleichstand


def test_the_list_follows_the_day_and_without_a_day_it_is_today(pricing, on_day):
    on_day(BEFORE)
    assert pricing.model_choices(PROVIDER_GEMINI)[0] == "gemini-4-neon"
    on_day(CHANGE)
    assert pricing.model_choices(PROVIDER_GEMINI)[0] == "gemini-4-carbon"


def test_the_default_is_the_best_model_of_the_provider_not_the_most_expensive_one(pricing, models):
    """Issue #45: Vorausgewählt ist das qualitativ beste Modell. Die Liste bleibt nach Preis sortiert (Issue #11), das
    beste steht deshalb nicht immer vorn: vor dem Preiswechsel ist Neon teurer als Carbon, und bei OpenAI kostet das
    ältere gpt-6-astra mehr als das bessere gpt-6.3-astra. Das hängt nicht vom Tag ab."""
    for day in (BEFORE, CHANGE, date(2027, 6, 1)):
        for provider in models.built_in():
            assert pricing.default_model(provider, day) == BEST[provider], f"{provider} am {day}"
    assert pricing.model_choices(PROVIDER_GEMINI, BEFORE)[0] == "gemini-4-neon"  # teurer als Carbon, nicht das beste
    assert pricing.model_choices(PROVIDER_OPENAI, BEFORE)[0] == "gpt-6-astra"  # teurer als gpt-6.3-astra, aber älter
    assert pricing.model_choices(PROVIDER_GEMINI, CHANGE)[0] == "gemini-4-carbon"  # hier fallen beide zusammen
    assert pricing.model_choices(PROVIDER_CLAUDE, BEFORE)[0] == "claude-fable-5-2"


def test_the_best_model_of_every_provider_is_in_the_list_and_has_a_price(pricing, models):
    for provider in models.built_in():
        name = models.best_model(provider)
        assert name in pricing.model_choices(provider, BEFORE), f"{provider}: {name} fehlt in der Liste"
        assert pricing.model_costs(provider, name, BEFORE)["rows"], f"{provider}: {name} hat keinen Preis"


def test_without_a_best_model_the_default_is_the_first_entry_of_the_list(pricing, models, monkeypatch):
    def without_best(*providers):
        return tuple(dataclasses.replace(m, best=False) if m.provider in providers else m for m in models.MODELS)
    monkeypatch.setattr(models, "MODELS", without_best(PROVIDER_OPENAI))  # nur OpenAI nennt kein bestes Modell mehr
    assert pricing.default_model(PROVIDER_OPENAI, BEFORE) == "gpt-6-astra"
    assert pricing.default_model(PROVIDER_GEMINI, BEFORE) == "gemini-4-carbon"  # Gemini behält seins
    monkeypatch.setattr(models, "MODELS", without_best(*PREFIXES))  # kein Anbieter nennt eines
    assert pricing.default_model(PROVIDER_GEMINI, BEFORE) == "gemini-4-neon"
    assert pricing.default_model(PROVIDER_GEMINI, CHANGE) == "gemini-4-carbon"  # der Rückfall folgt dem Tag
    fallback = [pricing.default_model(provider, BEFORE) for provider in models.built_in()]
    assert fallback == ["gemini-4-neon", "gpt-6-astra", "claude-fable-5-2"]


def test_the_hint_for_an_unknown_model_names_the_known_ones_in_the_order_of_the_list(pricing):
    for day in (BEFORE, CHANGE):
        text = pricing.costs_markdown(PROVIDER_GEMINI, "gemini-9-xenon", day)
        names = ", ".join(f"`{name}`" for name in pricing.model_choices(PROVIDER_GEMINI, day))
        assert f"(bekannt: {names})" in text, day


@pytest.mark.real_date
def test_the_list_works_with_the_real_date(pricing, models):
    for provider in models.built_in():
        assert pricing.model_choices(provider) and pricing.default_model(provider) in pricing.model_choices(provider)
        assert pricing.default_model(provider) == BEST[provider]  # an keinem Tag ein anderes


# ---------- Oberfläche: Liste und Voreinstellung ----------
@ui
def test_every_provider_offers_its_models_the_most_expensive_first_and_preselects_the_best(use_all, on_day, pricing):
    on_day(BEFORE)
    at = new_app()
    at.run()
    for provider in (PROVIDER_GEMINI, PROVIDER_OPENAI, PROVIDER_CLAUDE):
        at.radio(key="provider").set_value(provider)
        at.run()
        assert not at.exception, provider
        box = model_field(at)
        expected = pricing.model_choices(provider, BEFORE)
        assert box.key == KEYS[provider] and box.options == expected, provider
        assert box.value == BEST[provider], provider  # das beste Modell (Issue #45), nicht der erste Eintrag
        # Gemini (Neon ist vor dem 01.12.2026 teurer als Carbon) und OpenAI (gpt-6-astra) haben ein teureres Modell vorn
        assert (box.value == expected[0]) == (provider == PROVIDER_CLAUDE), provider
        assert box.proto.accept_new_options is True, "ohne das ließe sich kein anderer Name eintippen"
        assert box.proto.required is True, "das Feld lässt sich nicht leeren"
        assert "das teuerste zuerst" in box.help and "eintippen" in box.help
        assert "Vorausgewählt ist das beste Modell" in box.help


@ui
def test_the_list_of_gemini_follows_the_day_but_the_preselected_model_does_not(use_all, on_day):
    on_day(BEFORE)
    at = new_app()
    at.run()
    assert model_field(at).value == "gemini-4-carbon" and model_field(at).options[0] == "gemini-4-neon"
    on_day(CHANGE)
    at.run()  # dieselbe Sitzung: Nur die Liste folgt dem Tag (jetzt steht Carbon vorn), die Wahl bleibt
    assert model_field(at).value == "gemini-4-carbon" and model_field(at).options[0] == "gemini-4-carbon"
    fresh = new_app()
    fresh.run()  # eine neue Sitzung wählt dasselbe: Die Voreinstellung hängt nicht vom Tag ab (Issue #45)
    assert model_field(fresh).value == "gemini-4-carbon"


@ui
def test_the_list_is_shown_without_an_api_key(monkeypatch, pricing):
    monkeypatch.setenv("GEMINI_API_KEY", "")
    at = new_app()
    at.run()
    assert not at.exception and any("Gemini API-Key" in i.value for i in at.info)
    assert model_field(at).options == pricing.model_choices(PROVIDER_GEMINI)


@ui
def test_only_the_field_model_is_a_combobox(use_all):
    at = new_app()
    at.run()
    assert [s.key for s in at.sidebar.selectbox if s.label == "Modell"] == ["model_gemini"]
    assert not [t for t in at.text_input if t.label == "Modell"]
    name_model = at.text_input(key="name_model")  # „Modell für die Namen“ bleibt ein Textfeld
    assert name_model.label == "Modell für die Namen" and name_model.value == "gemini-3.5-flash-lite"


# ---------- Oberfläche: Auswahl und freie Eingabe ----------
@ui
def test_a_model_picked_from_the_list_is_the_one_the_batch_is_started_with(monkeypatch):
    fake = install(monkeypatch, FakeGemini())
    at = new_app()
    at.run()
    model_field(at).set_value("gemini-4-hydrogen")
    set_prompts(at, "Frage")
    click(at, "Batch starten")
    assert not at.exception and fake.created_batches[0][0] == "gemini-4-hydrogen"


@ui
@pytest.mark.parametrize("provider, typed", [(PROVIDER_GEMINI, "gemini-9-xenon"), (PROVIDER_OPENAI, "gpt-9-nova"),
                                             (PROVIDER_CLAUDE, "claude-opus-9")])
def test_a_typed_model_is_kept_and_stays_in_the_list_until_another_one_is_picked(use_all, pricing, provider, typed):
    at = new_app()
    at.run()
    at.radio(key="provider").set_value(provider)
    at.run()
    listed = pricing.model_choices(provider)
    type_model(at, KEYS[provider], typed)
    assert not at.exception
    # der eigene Name steht hinten
    assert model_field(at).value == typed and model_field(at).options == listed + [typed]
    at.run()  # ein weiterer Lauf ändert nichts
    assert not at.exception and model_field(at).value == typed and model_field(at).options == listed + [typed]
    model_field(at).set_value(listed[1])
    at.run()
    assert model_field(at).value == listed[1] and model_field(at).options == listed  # er verschwindet wieder


@ui
def test_a_model_the_table_no_longer_lists_stays_usable_from_the_history(use_all, home, pricing):
    """gpt-6.1-sol stand vor Issue #11 in der Tabelle. Einträge im Verlauf mit diesem Modell lassen sich weiter
    übernehmen: Der Name steht dann hinter der Liste im Feld, nur die Preise fehlen in der Infobox."""
    entry = openai_entry(model="gpt-6.1-sol", prompts={"prompt-1": "Eins"})
    write_history(home, [entry])
    at = new_app(TAB_JOBS)
    at.run()
    at.button(key="reuse:" + entry["name"]).click()
    at.run()
    assert not at.exception and at.radio(key="provider").value == PROVIDER_OPENAI
    box = model_field(at)
    assert box.value == "gpt-6.1-sol" and box.options == pricing.model_choices(PROVIDER_OPENAI) + ["gpt-6.1-sol"]
    assert any("kein Preis hinterlegt" in i.value for i in at.sidebar.info)


@ui
def test_a_retired_model_from_the_history_is_appended_and_keeps_its_price_table(use_all, home, pricing, on_day):
    on_day(CHANGE)
    entry = batch_entry(model="gemini-4-argon")
    write_history(home, [entry])
    at = new_app(TAB_JOBS)
    at.run()
    at.button(key="reuse:" + entry["name"]).click()
    at.run()
    assert not at.exception and at.radio(key="provider").value == PROVIDER_GEMINI
    box = model_field(at)
    listed = pricing.model_choices(PROVIDER_GEMINI, CHANGE)
    assert "gemini-4-argon" not in listed
    assert box.value == "gemini-4-argon" and box.options == listed + ["gemini-4-argon"]
    assert any("**Kosten in USD je 1 Mio. Token:** `gemini-4-argon`" in i.value for i in at.sidebar.info)
    assert not any("kein Preis hinterlegt" in i.value for i in at.sidebar.info)
