"""Gemeinsame Anbieter-Tests für OpenAI und Claude (Issue #65).

Was beide Batch-Anbieter auf dieselbe Weise tun — Client-Fehler bei fehlendem Paket, JSONL-Ablage mit Umlauten,
Datei-Upload-Grundverhalten, Formular-Vorgaben, Schlüsselprüfung, Batch-Start, Jobs-Tab, Eingaben übernehmen und
Gespräch fortsetzen — läuft hier einmal über eine gemeinsame Anbieterbeschreibung. Anbieterspezifische Details
(Anfrageformat, Zeilenleser, OpenAI-Fehlerdateien, Claude-Cache und echte HTTP-SDK-Tests) bleiben in test_openai.py,
test_claude.py und test_claude_ui.py. Seit Issue #123 hat OpenAI auch den Hintergrund-Modus (test_openai_background.py):
Hier gilt er nur als Unterschied der Fälle (ProviderCase.background), alles andere ist der Batch.
"""
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest

from fakes import ClaudeError, FakeClaude, FakeOpenAI, OpenAIError, install_claude, install_openai
from helpers import (
    MODE_BATCH,
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_OPENAI,
    TAB_JOBS,
    TAB_NEW,
    batch_entry,
    button,
    captions,
    claude_entry,
    click,
    finished_claude_batch,
    finished_openai_batch,
    markdown,
    model_field,
    new_app,
    new_claude_app,
    new_openai_app,
    openai_entry,
    read_history,
    sent_to_browser,
    set_prompts,
    write_history,
)

ui = pytest.mark.ui
PDF = "application/pdf"


@dataclass(frozen=True)
class ProviderCase:
    """Alles, worin sich die gemeinsamen Testfälle zwischen OpenAI und Claude unterscheiden."""

    name: str
    slug: str
    package: str
    env_var: str
    env_key: str
    key_label: str
    new_key: str
    client_fn: str
    upload_fn: str
    files_db: str
    fake_class: type
    error_class: type
    installer: Callable[[Any, Any], Any]
    new_app_fn: Callable[..., Any]
    entry_fn: Callable[..., dict]
    finished_fn: Callable[..., dict]
    default_model: str
    alt_model: str
    entry_model: str
    api_model: str
    effort_key: str
    max_key: str
    label_key: str
    absent_effort_keys: tuple[str, ...]
    absent_max_keys: tuple[str, ...]
    caption_parts: tuple[str, ...]
    background: bool
    batch_id: str
    done_state: str
    answer_prefix: str
    saved_in_tokens: int
    effort_field: str
    system_field: str
    max_field: str
    start_batch: Callable[[Any, Any, str], Any]
    req_payload: Callable[[Any], dict]
    req_content: Callable[[Any], list]
    fake_requests: Callable[..., list]
    text_block: Callable[[str], dict]

    def install(self, monkeypatch, **kwargs):
        return self.installer(monkeypatch, self.fake_class(**kwargs))


OPENAI = ProviderCase(
    name=PROVIDER_OPENAI,
    slug="openai",
    package="openai",
    env_var="OPENAI_API_KEY",
    env_key="test-openai-key",
    key_label="OpenAI API-Key",
    new_key="anderer-key",
    client_fn="openai_client",
    upload_fn="upload_file_openai",
    files_db="openai_files.json",
    fake_class=FakeOpenAI,
    error_class=OpenAIError,
    installer=install_openai,
    new_app_fn=new_openai_app,
    entry_fn=openai_entry,
    finished_fn=finished_openai_batch,
    default_model="gpt-6.3-astra",
    alt_model="gpt-6-luna",
    entry_model="gpt-6-astra",
    api_model="gpt-6-astra-2026-09-01",
    effort_key="effort",
    max_key="max_openai",
    label_key="label_openai",
    absent_effort_keys=("think", "effort_claude"),
    absent_max_keys=("max_batch", "max_bg", "max_claude", "max_openai_bg"),
    caption_parts=("Die OpenAI Batch API kostet 50 %", "Die Dateien stehen in jeder Anfrage an erster Stelle"),
    background=True,
    batch_id="batch_abc123def456",
    done_state="completed",
    answer_prefix="OpenAI-Antwort",
    saved_in_tokens=100,
    effort_field="reasoning",
    system_field="instructions",
    max_field="max_output_tokens",
    start_batch=lambda app, fake, prompt: app.start_openai_batch(fake, "m", [], [prompt], "", "Standard", 1024, "x"),
    req_payload=lambda fake: fake.batch_requests[0]["body"],
    req_content=lambda fake: fake.batch_requests[0]["body"]["input"][0]["content"],
    fake_requests=lambda *keys: [{"custom_id": k} for k in keys],
    text_block=lambda text: {"type": "input_text", "text": text},
)

CLAUDE = ProviderCase(
    name=PROVIDER_CLAUDE,
    slug="claude",
    package="anthropic",
    env_var="ANTHROPIC_API_KEY",
    env_key="test-claude-key",
    key_label="Claude API-Key",
    new_key="sk-ant-neu",
    client_fn="claude_client",
    upload_fn="upload_file_claude",
    files_db="claude_files.json",
    fake_class=FakeClaude,
    error_class=ClaudeError,
    installer=install_claude,
    new_app_fn=new_claude_app,
    entry_fn=claude_entry,
    finished_fn=finished_claude_batch,
    default_model="claude-fable-5-2",
    alt_model="claude-haiku-5-5",
    entry_model="claude-sonnet-5-5",
    api_model="claude-sonnet-5-5",
    effort_key="effort_claude",
    max_key="max_claude",
    label_key="label_claude",
    absent_effort_keys=("think", "effort"),
    absent_max_keys=("max_batch", "max_bg", "max_openai", "max_openai_bg"),
    caption_parts=("Mit Claude läuft nur der Batch-Modus", "innerhalb einer Stunde",
                   "„Hintergrund“ ist Gemini und OpenAI vorbehalten"),
    background=False,
    batch_id="msgbatch_01abc123def456",
    done_state="ended",
    answer_prefix="Claude-Antwort",
    saved_in_tokens=164,
    effort_field="output_config",
    system_field="system",
    max_field="max_tokens",
    start_batch=lambda app, fake, prompt: app.start_claude_batch(fake, "m", [], [prompt], "", "Standard", 100),
    req_payload=lambda fake: fake.batch_requests[0]["params"],
    req_content=lambda fake: fake.batch_requests[0]["params"]["messages"][0]["content"],
    fake_requests=lambda *keys: [{"custom_id": k, "params": {}} for k in keys],
    text_block=lambda text: {"type": "text", "text": text},
)

BY_PROVIDER = pytest.mark.parametrize("p", [pytest.param(OPENAI, id="openai"), pytest.param(CLAUDE, id="claude")])


def mode_choice(at):
    """Die Werte der Wahl „Modus“: leer bei einem Anbieter nur mit Batch (Claude), sonst Batch als Vorgabe."""
    return [r.value for r in at.radio if r.key == "mode"]


# ---------- Logik: Clients, JSONL und Datei-Upload ----------
@BY_PROVIDER
def test_client_explains_a_missing_package(app, monkeypatch, p):
    monkeypatch.setitem(sys.modules, p.package, None)  # der Import schlägt dann mit ImportError fehl
    with pytest.raises(RuntimeError, match="pip install"):
        getattr(app, p.client_fn)("sk-1")


@BY_PROVIDER
def test_requests_stay_in_the_data_folder_with_readable_umlauts(app, home, p):
    p.start_batch(app, p.fake_class(), "Größe überprüfen")
    [path] = list((home / "data").glob(f"requests_{p.slug}_*.jsonl"))
    assert path.parent == home.resolve() / "data"
    assert "Größe überprüfen" in path.read_text("utf-8")  # kein \u00f6 im Text


@BY_PROVIDER
def test_upload_file_different_content_gets_its_own_file(app, p):
    fake, upload = p.fake_class(), getattr(app, p.upload_fn)
    a, b = upload(fake, "a.pdf", b"EINS"), upload(fake, "b.pdf", b"ZWEI")
    assert a.id != b.id and fake.uploads == [b"EINS", b"ZWEI"]


@BY_PROVIDER
def test_upload_file_uploads_again_when_the_file_is_gone(app, home, p):
    fake, upload = p.fake_class(), getattr(app, p.upload_fn)
    first = upload(fake, "a.pdf", b"PDF")
    fake.gone.add(first.id)  # beim Anbieter abgelaufen oder gelöscht (404)
    again = upload(fake, "a.pdf", b"PDF")
    assert len(fake.uploads) == 2 and again.id != first.id
    assert list(json.loads((home / "data" / p.files_db).read_text("utf-8")).values()) == [again.id]


# ---------- Oberfläche: Anbieter und Formular ----------
@ui
@BY_PROVIDER
def test_provider_shows_its_own_defaults_and_the_mode_choice_only_with_a_background_mode(monkeypatch, p):
    p.install(monkeypatch)
    at = p.new_app_fn()
    at.run()
    assert not at.exception and not at.error
    assert model_field(at).value == p.default_model
    assert mode_choice(at) == ([MODE_BATCH] if p.background else [])  # ohne Hintergrund-Modus nur Batch (Issue #123)
    effort = at.selectbox(key=p.effort_key)
    assert effort.value == "Standard" and effort.options == ["Standard", "low", "medium", "high", "xhigh", "max"]
    assert at.number_input(key=p.max_key).value == 32768 and at.number_input(key=p.max_key).max == 128000
    assert not [s for s in at.selectbox if s.key in p.absent_effort_keys]
    assert not [n for n in at.number_input if n.key in p.absent_max_keys]
    assert any(all(part in c for part in p.caption_parts) for c in captions(at))
    assert (not button(at, "Batch starten").disabled
            and not [b for b in at.button if b.label == "Im Hintergrund starten"])
    name_field = at.text_input(key=p.label_key)  # ohne Namensvergabe zeigt der Platzhalter den Standardnamen
    assert name_field.value == "" and name_field.placeholder.startswith(f"{p.slug}-")


@ui
@BY_PROVIDER
def test_switching_the_provider_in_the_sidebar_swaps_the_form_and_back(use_gemini, monkeypatch, p):
    use_gemini()
    p.install(monkeypatch)
    at = new_app()
    at.run()
    at.radio(key="provider").set_value(p.name)
    at.run()
    assert not at.exception and at.selectbox(key=p.effort_key).value == "Standard"
    assert mode_choice(at) == ([MODE_BATCH] if p.background else [])
    assert not [s for s in at.selectbox if s.key == "think"] and model_field(at).value == p.default_model
    at.radio(key="provider").set_value(PROVIDER_GEMINI)
    at.run()
    assert not at.exception and at.selectbox(key="think").value == "high" and at.radio(key="mode").value == MODE_BATCH
    assert model_field(at).value == "gemini-4-carbon"
    assert not [s for s in at.selectbox if s.key == p.effort_key]


@ui
@BY_PROVIDER
def test_provider_without_its_key_asks_for_it(monkeypatch, p):
    monkeypatch.setenv(p.env_var, "")
    at = p.new_app_fn()
    at.run()
    assert not at.exception and not at.button
    assert any(p.key_label in i.value and p.env_var in i.value for i in at.info)


@ui
@BY_PROVIDER
def test_a_missing_provider_key_does_not_block_the_other_providers(monkeypatch, use_gemini, p):
    monkeypatch.setenv(p.env_var, "")
    other = CLAUDE if p is OPENAI else OPENAI
    use_gemini()
    other.install(monkeypatch)
    at = new_app()
    at.run()
    assert not at.exception and not any("API-Key" in i.value for i in at.info) and button(at, "Batch starten")
    at.radio(key="provider").set_value(other.name)
    at.run()
    assert not at.exception and not any("API-Key" in i.value for i in at.info) and button(at, "Batch starten")


@ui
@BY_PROVIDER
def test_the_provider_key_from_the_environment_is_prefilled_and_can_be_replaced(monkeypatch, p):
    fake = p.install(monkeypatch)
    at = p.new_app_fn()
    at.run()
    field = [t for t in at.text_input if t.label == p.key_label][0]
    assert field.value == p.env_key and fake.client_kwargs[-1] == {"api_key": p.env_key}
    field.set_value(p.new_key)
    at.run()
    assert fake.client_kwargs[-1] == {"api_key": p.new_key}


@ui
@BY_PROVIDER
def test_a_missing_provider_package_is_reported_instead_of_crashing(monkeypatch, p):
    monkeypatch.setitem(sys.modules, p.package, None)
    at = p.new_app_fn()
    at.run()
    assert not at.exception and any("pip install" in e.value for e in at.error) and not at.button


# ---------- Oberfläche: Formularwerte beim Anbieterwechsel ----------
@ui
@BY_PROVIDER
def test_the_default_model_is_shown_again_after_a_visit_without_key(use_gemini, monkeypatch, p):
    monkeypatch.setenv(p.env_var, "")  # mit leerem Key endet der Lauf hinter der Seitenleiste (st.stop)
    use_gemini()
    at = new_app()
    at.run()
    at.radio(key="provider").set_value(p.name)
    at.run()
    assert any(p.env_var in i.value for i in at.info) and not at.button
    at.radio(key="provider").set_value(PROVIDER_GEMINI)
    at.run()
    assert not at.exception
    model = at.selectbox(key="model_gemini")
    sent_to_browser(model, "gemini-4-carbon")
    assert model.proto.raw_value == "gemini-4-carbon"  # nicht leer
    assert at.number_input(key="max_batch").proto.value == 32768  # nicht der Mindestwert des Feldes
    sent_to_browser(at.selectbox(key="think"), "high")


# ---------- Oberfläche: Start ----------
@ui
@BY_PROVIDER
def test_standard_effort_and_an_empty_system_prompt_send_neither(monkeypatch, p):
    fake = p.install(monkeypatch)
    at = p.new_app_fn()
    at.run()
    set_prompts(at, "Frage")
    click(at, "Batch starten")
    payload = p.req_payload(fake)
    assert p.effort_field not in payload and p.system_field not in payload and payload[p.max_field] == 32768
    assert p.req_content(fake) == [p.text_block("Frage")]  # ohne Datei: nur der Prompt


@ui
@BY_PROVIDER
def test_the_model_field_decides_which_provider_model_is_used(monkeypatch, home, p):
    fake = p.install(monkeypatch)
    at = p.new_app_fn()
    at.run()
    model_field(at).set_value(p.alt_model)  # aus der Liste gewählt
    set_prompts(at, "Frage")
    click(at, "Batch starten")
    assert p.req_payload(fake)["model"] == p.alt_model and read_history(home)[0]["model"] == p.alt_model


@ui
@BY_PROVIDER
def test_identical_files_are_uploaded_only_once(monkeypatch, p):
    fake = p.install(monkeypatch)
    at = p.new_app_fn()
    at.run()
    at.file_uploader[0].set_value([("Original.pdf", b"GLEICH", PDF), ("Kopie.pdf", b"GLEICH", PDF)])
    set_prompts(at, "Frage")
    click(at, "Batch starten")
    assert fake.uploads == [b"GLEICH"] and len(p.req_content(fake)) == 2  # eine Datei und der Prompt


@ui
@BY_PROVIDER
def test_a_failing_start_shows_the_error_and_stores_nothing(monkeypatch, home, p):
    p.install(monkeypatch, create_error=p.error_class(400, "Ungültige Anfrage"))
    at = p.new_app_fn()
    at.run()
    set_prompts(at, "Frage")
    click(at, "Batch starten")
    assert not at.exception and any(
        "Start fehlgeschlagen" in e.value and "Ungültige Anfrage" in e.value for e in at.error)
    assert read_history(home) == []


@ui
@BY_PROVIDER
def test_a_failing_file_upload_shows_the_error_and_stores_nothing(monkeypatch, home, p):
    fake = p.install(monkeypatch, upload_error=p.error_class(413, "Datei zu groß"))
    at = p.new_app_fn()
    at.run()
    at.file_uploader[0].set_value([("a.pdf", b"X", PDF)])
    set_prompts(at, "Frage")
    click(at, "Batch starten")
    assert any("Start fehlgeschlagen" in e.value and "Datei zu groß" in e.value for e in at.error)
    assert read_history(home) == [] and fake.created_batches == []


# ---------- Oberfläche: Jobs-Tab ----------
@ui
@BY_PROVIDER
def test_the_jobs_tab_names_the_provider_of_an_entry(monkeypatch, home, p):
    write_history(home, [p.finished_fn(think="medium", max_out=65536)])
    p.install(monkeypatch)
    at = p.new_app_fn(TAB_JOBS)
    at.run()
    assert not at.exception
    assert any(f"Batch ({p.name})" in c and f"Modell {p.entry_model}, Denktiefe medium, max. 65536 Ausgabe-Token" in c
               for c in captions(at))


@ui
@BY_PROVIDER
def test_a_finished_batch_is_saved_locally_and_reopens_without_the_api(monkeypatch, home, p):
    write_history(home, [p.entry_fn()])
    fake = p.install(monkeypatch, batch_cached=64)
    fake.batch_requests = p.fake_requests("prompt-1")  # der Fake liefert Ergebnisse zu den „gesendeten“ Anfragen
    at = p.new_app_fn(TAB_JOBS)
    at.run()
    at.run()
    saved = read_history(home)[0]
    assert saved["state"] == p.done_state and saved["api_model"] == p.api_model
    assert saved["rows"][0]["cached"] == 64 and saved["rows"][0]["text"] == f"{p.answer_prefix} prompt-1"
    assert (saved["rows"][0]["in"], saved["rows"][0]["think"], saved["rows"][0]["out"]) == (p.saved_in_tokens, 10, 15)

    broken = p.install(monkeypatch, get_error=p.error_class(500))  # neue Sitzung, API unbrauchbar: darf nicht fragen
    again = p.new_app_fn(TAB_JOBS)
    again.run()
    assert broken.get_calls == 0 and not again.error and not again.exception
    assert any("Gesichertes Endergebnis" in c for c in captions(again))
    assert f"{p.answer_prefix} prompt-1" in markdown(again)
    assert fake.get_calls >= 1


@ui
@BY_PROVIDER
def test_a_running_batch_is_polled_and_shows_its_status(monkeypatch, home, p):
    write_history(home, [p.entry_fn()])
    fake = p.install(monkeypatch, batch_status="in_progress")
    at = p.new_app_fn(TAB_JOBS)
    at.run()
    assert not at.exception and fake.get_calls >= 1
    if hasattr(fake, "results_calls"):
        assert fake.results_calls == []
    assert any("Automatische Prüfung" in c for c in captions(at))
    assert any("in_progress" in m for m in markdown(at))
    assert "state" not in read_history(home)[0]  # kein Endzustand: nichts gesichert


@ui
@BY_PROVIDER
def test_a_vanished_batch_stops_the_polling(monkeypatch, home, p):
    write_history(home, [p.entry_fn()])
    fake = p.install(monkeypatch, get_error=p.error_class(404, "No such batch"))
    at = p.new_app_fn(TAB_JOBS)
    at.run()
    assert any("Abruf fehlgeschlagen" in e.value and "gestoppt" in e.value for e in at.error)
    at.run()
    assert fake.get_calls == 1  # 404 ist endgültig: kein weiterer Versuch


@ui
@BY_PROVIDER
def test_the_cancel_button_calls_the_provider_api(monkeypatch, home, p):
    write_history(home, [p.entry_fn()])
    fake = p.install(monkeypatch, batch_status="in_progress")
    at = p.new_app_fn(TAB_JOBS)
    at.run()
    click(at, "Batch abbrechen")
    assert fake.cancelled == [p.batch_id] and any("Abbruch angefordert" in w.value for w in at.warning)


@ui
@BY_PROVIDER
def test_each_entry_is_queried_with_the_client_of_its_own_provider(use_gemini, monkeypatch, home, p):
    write_history(home, [p.entry_fn()])
    provider_fake = p.install(monkeypatch, batch_status="in_progress")
    other = CLAUDE if p is OPENAI else OPENAI
    other_fake = other.install(monkeypatch)
    gemini_fake = use_gemini()
    at = new_app(TAB_JOBS)  # als Anbieter für neue Anfragen ist Gemini gewählt
    at.run()
    assert not at.exception and provider_fake.get_calls >= 1 and gemini_fake.get_calls == 0
    assert other_fake.get_calls == 0 and provider_fake.client_kwargs[-1] == {"api_key": p.env_key}

    write_history(home, [batch_entry()])
    provider_fake.get_calls = 0
    flipped = p.new_app_fn(TAB_JOBS)  # umgekehrt: Anbieter gewählt, der Eintrag stammt von Gemini
    flipped.run()
    assert not flipped.exception and gemini_fake.get_calls >= 1 and provider_fake.get_calls == 0


@ui
@BY_PROVIDER
def test_a_missing_key_of_the_entrys_provider_locks_status_check_and_cancel(use_gemini, monkeypatch, home, p):
    monkeypatch.setenv(p.env_var, "")
    write_history(home, [p.entry_fn()])
    use_gemini()  # ein Client des Anbieters darf nicht gebaut werden: Der Schutz in conftest.py würde anschlagen
    at = new_app(TAB_JOBS)
    at.run()
    assert not at.exception
    assert any(f"{p.key_label} fehlt" in w.value for w in at.warning)
    assert button(at, "Status prüfen / Ergebnisse laden").disabled and button(at, "Batch abbrechen").disabled
    assert not any("Automatische Prüfung" in c for c in captions(at))


@ui
@BY_PROVIDER
def test_saved_results_of_an_entry_stay_visible_without_its_key(use_gemini, monkeypatch, home, p):
    monkeypatch.setenv(p.env_var, "")
    write_history(home, [p.finished_fn()])
    use_gemini()
    at = new_app(TAB_JOBS)
    at.run()
    assert not at.exception and "Gesicherte Antwort" in markdown(at)
    assert any("Gesichertes Endergebnis" in c for c in captions(at))


# ---------- Oberfläche: Eingaben übernehmen und Gespräch fortsetzen ----------
@ui
@BY_PROVIDER
def test_reuse_inputs_switches_to_the_entrys_provider_and_restores_the_settings(use_gemini, monkeypatch, home, p):
    entry = p.entry_fn(think="xhigh", system="Kurz.", max_out=65536, model=p.alt_model, prompts={"prompt-1": "Eins"})
    write_history(home, [entry])
    p.install(monkeypatch)
    use_gemini()
    at = new_app(TAB_JOBS)  # Gemini ist gewählt: Das Übernehmen muss den Anbieter umschalten
    at.run()
    at.button(key="reuse:" + entry["name"]).click()
    at.run()
    assert not at.exception and at.session_state["view"] == TAB_NEW
    assert at.radio(key="provider").value == p.name
    assert model_field(at).value == p.alt_model
    assert at.selectbox(key=p.effort_key).value == "xhigh" and at.number_input(key=p.max_key).value == 65536
    assert at.text_area(key="raw").value == "Eins" and at.text_area(key="system").value == "Kurz."
    assert mode_choice(at) == ([MODE_BATCH] if p.background else [])  # ein Batch bleibt ein Batch


@ui
@BY_PROVIDER
def test_reuse_inputs_of_a_gemini_entry_switches_back_to_gemini(use_gemini, monkeypatch, home, p):
    entry = batch_entry(think="medium", model="gemini-anderes-modell")
    write_history(home, [entry])
    p.install(monkeypatch)
    use_gemini()
    at = p.new_app_fn(TAB_JOBS)
    at.run()
    at.button(key="reuse:" + entry["name"]).click()
    at.run()
    assert not at.exception and at.radio(key="provider").value == PROVIDER_GEMINI
    assert at.radio(key="mode").value == MODE_BATCH and at.selectbox(key="think").value == "medium"
    assert model_field(at).value == "gemini-anderes-modell"  # ein eigener Name aus dem Verlauf bleibt wählbar


@ui
@BY_PROVIDER
@pytest.mark.parametrize("stored, expected", [(999_999_999, 128000), (10, 256), (65536, 65536)])
def test_reuse_inputs_clamps_the_stored_output_limit_to_the_provider_range(
        use_gemini, monkeypatch, home, p, stored, expected):
    entry = p.entry_fn(max_out=stored)
    write_history(home, [entry])
    p.install(monkeypatch)
    use_gemini()
    at = new_app(TAB_JOBS)
    at.run()
    at.button(key="reuse:" + entry["name"]).click()
    at.run()
    assert not at.exception and at.number_input(key=p.max_key).value == expected


@ui
@BY_PROVIDER
def test_continuing_an_answer_stays_with_its_provider(use_gemini, monkeypatch, home, p):
    entry = p.finished_fn(think="medium")
    write_history(home, [entry])
    p.install(monkeypatch)
    use_gemini()
    at = new_app(TAB_JOBS)
    at.run()
    at.button(key=f"talk:{entry['name']}:prompt-1").click()
    at.run()
    assert not at.exception and at.session_state["view"] == TAB_NEW
    assert at.radio(key="provider").value == p.name and at.selectbox(key=p.effort_key).value == "medium"
    assert mode_choice(at) == ([MODE_BATCH] if p.background else [])
