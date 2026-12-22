"""Tests des OpenAI-Hintergrund-Modus (Responses API, background=true, Issue #123): Anfrageaufbau, Start, Abfrage,
Abbruch, Zeilenleser und die Oberfläche. Ersatzdienst: FakeOpenAI mit responses (echte SDK-Objekte). Gegen die echte
OpenAI-API laufen diese Tests nicht: Wie sie sich verhält, steht unter „Verifikationsstand“ in der README. Der Modus bei
Gemini steht in tests/test_background.py, die Bausteine beider in background.py.
"""
import inspect
import json
import re
from types import SimpleNamespace

import pytest

from fakes import FakeOpenAI, OpenAIError, make_response, openai_json_response, real_openai_client
from helpers import (
    MODE_BATCH,
    MODE_BG,
    PROVIDER_CLAUDE,
    PROVIDER_OPENAI,
    TAB_JOBS,
    TAB_NEW,
    button,
    captions,
    click,
    finished_openai_background,
    finished_openai_batch,
    markdown,
    new_app,
    new_openai_app,
    openai_background_entry,
    openai_entry,
    read_history,
    set_prompts,
    write_history,
)

pytestmark = pytest.mark.usefixtures("fake_time")  # Wiederholungspausen kosten keine Zeit
ui = pytest.mark.ui

PDF = "application/pdf"
IDS = ["resp_fake000001", "resp_fake000002"]
FILES = [SimpleNamespace(id="file-A", purpose="user_data"), SimpleNamespace(id="file-B", purpose="user_data")]
MODEL = "gpt-6-astra-2026-09-01"  # so meldet der Ersatzdienst das Modell einer Antwort


def start(app, fake, prompts=("P1",), *, files=FILES[:1], system="", effort="high", max_out=32768):
    return app.start_openai_background(fake, "gpt-6-astra", list(files), list(prompts), system, effort, max_out)


def background_mode(at):
    at.radio(key="mode").set_value(MODE_BG)
    at.run()


# ---------- Anfrageaufbau ----------
def test_each_prompt_becomes_a_background_response_with_the_files_first(app):
    fake = FakeOpenAI()
    start(app, fake, ["P1", "P2"], files=FILES)
    assert len(fake.response_requests) == 2
    parts = [{"type": "input_file", "file_id": "file-A"}, {"type": "input_file", "file_id": "file-B"}]
    for request, prompt in zip(fake.response_requests, ["P1", "P2"], strict=True):
        assert request["input"] == [{"role": "user", "content": parts + [{"type": "input_text", "text": prompt}]}]
        assert request["model"] == "gpt-6-astra" and request["max_output_tokens"] == 32768
        assert request["reasoning"] == {"effort": "high"} and "instructions" not in request
        assert request["background"] is True and request["store"] is True


def test_system_instruction_is_sent_and_standard_effort_sends_no_reasoning(app):
    fake = FakeOpenAI()
    start(app, fake, system="Sei kurz.", effort="Standard", max_out=100000)
    request = fake.response_requests[0]
    assert request["instructions"] == "Sei kurz." and "reasoning" not in request
    assert request["max_output_tokens"] == 100000


def test_without_files_only_the_prompt_is_sent(app):
    fake = FakeOpenAI()
    start(app, fake, files=[])
    assert fake.response_requests[0]["input"][0]["content"] == [{"type": "input_text", "text": "P1"}]


def test_the_request_is_the_one_of_the_batch_plus_background_and_store(app):
    """Eine Aussage an einer Stelle: Der Rumpf kommt aus openai_request(), dasselbe Caching-Prefix wie im Batch."""
    fake = FakeOpenAI()
    start(app, fake, files=FILES, system="Sei kurz.", effort="low", max_out=4096)
    body = app.openai_request("gpt-6-astra", FILES, "P1", "Sei kurz.", "low", 4096)
    assert fake.response_requests[0] == {**body, "background": True, "store": True}


def test_store_is_always_true_because_openai_deletes_the_answer_without_it_after_about_ten_minutes(app):
    """Doku „Data controls“ (Stand 20.12.2026): Ohne store=true gilt im Hintergrund die kurze Aufbewahrung."""
    request = app.openai_background_request("m", FILES, "P", "", "Standard", 1024)
    assert request["store"] is True and request["background"] is True


def test_every_argument_of_the_request_is_one_the_sdk_takes(app):
    from openai.resources.responses import Responses

    request = app.openai_background_request("m", FILES, "P", "Sei kurz.", "high", 1024)
    assert set(request) <= set(inspect.signature(Responses.create).parameters)


# ---------- Start ----------
def test_a_start_returns_name_prompts_and_the_id_of_every_response(app):
    name, keyed, started = start(app, FakeOpenAI(), ["Eins", "Zwei"])
    assert re.fullmatch(r"bg-\d{8}-\d{6}-[0-9a-f]{4}", name)
    assert keyed == {"prompt-1": "Eins", "prompt-2": "Zwei"}
    assert started == {"prompt-1": IDS[0], "prompt-2": IDS[1]}


def test_a_start_that_fails_at_once_cancels_nothing_and_passes_the_error_on(app):
    fake = FakeOpenAI(response_create_errors={0: OpenAIError(400, "ungültig")})
    with pytest.raises(OpenAIError):
        start(app, fake, ["P1", "P2"])
    assert fake.cancelled_responses == []


def test_a_start_that_fails_later_cancels_the_running_ones(app):
    fake = FakeOpenAI(response_create_errors={1: OpenAIError(400, "ungültig")})
    with pytest.raises(RuntimeError, match="Prompt 2 von 3 ließ sich nicht starten.*Die 1 schon gestarteten Läufe"):
        start(app, fake, ["P1", "P2", "P3"])
    assert fake.cancelled_responses == [IDS[0]] and fake.response_ids == [IDS[0]]


def test_a_failing_cancel_while_rolling_back_does_not_hide_the_start_error(app):
    fake = FakeOpenAI(response_create_errors={1: OpenAIError(400)}, response_cancel_error=OpenAIError(500, "kaputt"))
    with pytest.raises(RuntimeError, match="Prompt 2 von 2"):
        start(app, fake, ["P1", "P2"])


def test_rate_limited_starts_are_retried(app, fake_time):
    fake = FakeOpenAI(response_create_errors={0: OpenAIError(429), 1: OpenAIError(429)})
    start(app, fake)
    assert fake.response_create_calls == 3 and fake_time.sleeps == [10, 20]


@pytest.mark.parametrize("code", [500, 503, 504])
def test_server_errors_are_not_retried_because_the_response_may_exist_already(app, fake_time, code):
    fake = FakeOpenAI(response_create_errors={0: OpenAIError(code)})
    with pytest.raises(OpenAIError):
        start(app, fake)
    assert fake.response_create_calls == 1 and fake_time.sleeps == []


def test_a_start_gives_up_after_three_attempts(app, fake_time):
    fake = FakeOpenAI(response_create_errors={n: OpenAIError(429, "zu viele Anfragen") for n in range(5)})
    with pytest.raises(OpenAIError):
        start(app, fake)
    assert fake.response_create_calls == 3 and fake_time.sleeps == [10, 20]


def test_other_start_errors_are_not_retried(app, fake_time):
    fake = FakeOpenAI(response_create_errors={0: OpenAIError(400)})
    with pytest.raises(OpenAIError):
        start(app, fake)
    assert fake.response_create_calls == 1 and fake_time.sleeps == []


def test_the_start_logs_every_wait_and_every_response_with_the_name_of_the_provider(app, caplog):
    caplog.set_level("INFO", logger="aibui.background")
    start(app, FakeOpenAI(response_create_errors={0: OpenAIError(429)}), ["P1", "P2"])
    assert [r.getMessage() for r in caplog.records if r.name == "aibui.background"] == [
        "OpenAI: Ratenbegrenzung (429), neuer Versuch in 10 s",
        f"OpenAI: Hintergrund-Lauf 1 von 2 gestartet: {IDS[0]}",
        f"OpenAI: Hintergrund-Lauf 2 von 2 gestartet: {IDS[1]}",
    ]


# ---------- Abfrage ----------
def test_finished_responses_become_rows_in_the_common_form(app):
    fake = FakeOpenAI(response_results=[{"input_tokens": 1000, "cached": 800, "reasoning": 30, "output": 37}, {}])
    state, rows, error, api_model = app.fetch_openai_background(fake, openai_background_entry())
    assert (state, error, api_model) == ("completed", None, MODEL)
    first = rows[0]
    assert (first["key"], first["prompt"], first["text"]) == ("prompt-1", "Eins", "OpenAI-Hintergrund-Antwort 1")
    assert (first["in"], first["cached"], first["think"], first["out"]) == (1000, 800, 30, 7)
    assert (first["model"], first["finish"], first["error"]) == (MODEL, "STOP", None)
    assert first["usage"]["total_tokens"] == 1037
    assert [r["key"] for r in rows] == ["prompt-1", "prompt-2"] and rows[1]["prompt"] == "Zwei"


def test_a_running_response_has_no_row_and_finished_ones_are_not_fetched_again(app):
    fake = FakeOpenAI(response_results=[{}, {"status": "in_progress"}])
    entry = openai_background_entry()
    state, rows, error, _ = app.fetch_openai_background(fake, entry)
    assert state == "in_progress" and error is None and [r["key"] for r in rows] == ["prompt-1"]
    app.fetch_openai_background(fake, entry, rows)  # zweite Abfrage: nur noch die laufende
    assert fake.response_gets == [IDS[0], IDS[1], IDS[1]]
    fake.response_results[1] = {}
    state, rows, _, _ = app.fetch_openai_background(fake, entry, rows)
    assert state == "completed" and [r["key"] for r in rows] == ["prompt-1", "prompt-2"]
    assert fake.response_gets.count(IDS[0]) == 1


def test_queued_responses_count_as_running(app):
    fake = FakeOpenAI(response_results=[{"status": "queued"}, {}])
    state, rows, _, _ = app.fetch_openai_background(fake, openai_background_entry())
    assert state == "in_progress" and [r["key"] for r in rows] == ["prompt-2"]


def test_incomplete_means_max_tokens_and_without_text_an_error_like_in_the_batch(app):
    incomplete = {"status": "incomplete", "incomplete": "max_output_tokens"}
    fake = FakeOpenAI(response_results=[{**incomplete, "text": "", "reasoning": 32000, "output": 32000},
                                        {**incomplete, "text": "Halbe Antwort"}])
    state, rows, _, _ = app.fetch_openai_background(fake, openai_background_entry())
    assert state == "completed"
    assert rows[0]["finish"] == "MAX_TOKENS" and rows[0]["text"] == "" and rows[0]["think"] == 32000
    assert rows[0]["error"] == "Keine Antwort (Abschlussgrund: MAX_TOKENS)"
    assert rows[1]["finish"] == "MAX_TOKENS" and rows[1]["text"] == "Halbe Antwort" and rows[1]["error"] is None


def test_failed_responses_carry_their_error_and_one_failure_does_not_fail_the_entry(app):
    failed = {"status": "failed", "error": {"code": "server_error", "message": "Boom"}}
    state, rows, error, _ = app.fetch_openai_background(FakeOpenAI(response_results=[failed, {}]),
                                                        openai_background_entry())
    assert state == "completed" and error is None
    assert rows[0]["finish"] == "failed" and rows[0]["error"] == "server_error: Boom" and rows[0]["text"] == ""
    state, rows, error, _ = app.fetch_openai_background(FakeOpenAI(response_results=[failed, failed]),
                                                        openai_background_entry())
    assert state == "failed" and error == "server_error: Boom"


def test_when_every_response_was_cancelled_the_entry_is_cancelled(app):
    fake = FakeOpenAI(response_results=[{"status": "cancelled"}] * 2)
    state, rows, error, _ = app.fetch_openai_background(fake, openai_background_entry())
    assert state == "cancelled" and error is None and [r["finish"] for r in rows] == ["cancelled", "cancelled"]
    assert all(r["error"] == "Keine Antwort (Abschlussgrund: cancelled)" for r in rows)


def test_one_cancelled_response_among_finished_ones_leaves_the_entry_completed(app):
    fake = FakeOpenAI(response_results=[{"status": "cancelled"}, {}])
    state, rows, error, _ = app.fetch_openai_background(fake, openai_background_entry())
    assert state == "completed" and error is None and rows[0]["finish"] == "cancelled" and rows[1]["error"] is None


def test_a_response_openai_no_longer_has_becomes_a_failed_row_with_the_reason(app, caplog):
    fake = FakeOpenAI(response_results=[OpenAIError(404, "not found"), {}])
    state, rows, error, _ = app.fetch_openai_background(fake, openai_background_entry())
    assert state == "completed" and error is None
    assert rows[0]["finish"] == "failed" and rows[0]["text"] == "" and rows[1]["error"] is None
    assert "gibt es bei OpenAI nicht mehr" in rows[0]["error"] and "Zero Data Retention" in rows[0]["error"]
    assert f"OpenAI: Die Antwort {IDS[0]} gibt es bei OpenAI nicht mehr (404)" in caplog.messages


@pytest.mark.parametrize("code", [401, 403, 429, 500])
def test_other_fetch_errors_go_up_so_the_poll_can_judge_them(app, code):
    fake = FakeOpenAI(response_results=[OpenAIError(code, "nein")])
    with pytest.raises(OpenAIError):
        app.fetch_openai_background(fake, openai_background_entry())


def test_a_reader_takes_sdk_objects_and_plain_dicts_alike(app):
    prompts = {"prompt-1": "Eins"}
    response = make_response("Hallo", input_tokens=500, cached=100, reasoning=20, output=60)
    from_object = app.parse_openai_response(response, "prompt-1", prompts)
    from_dict = app.parse_openai_response(response.model_dump(mode="json", exclude_none=True), "prompt-1", prompts)
    assert from_object == from_dict and from_object["text"] == "Hallo"
    assert (from_object["in"], from_object["cached"], from_object["think"], from_object["out"]) == (500, 100, 20, 40)


# ---------- Abbruch ----------
def test_cancel_stops_every_response_of_the_entry(app):
    fake = FakeOpenAI()
    app.cancel_openai_background(fake, openai_background_entry())
    assert fake.cancelled_responses == IDS


def test_cancel_passes_the_error_on_only_when_nothing_could_be_cancelled(app):
    fake = FakeOpenAI(response_cancel_error=OpenAIError(400, "schon beendet"))
    with pytest.raises(OpenAIError):
        app.cancel_openai_background(fake, openai_background_entry())


def test_cancel_goes_on_after_one_error_and_is_quiet_when_another_response_was_cancelled(app):
    fake = FakeOpenAI()
    cancel = fake.responses.cancel

    def cancel_second_only(response_id, **kwargs):
        if response_id == IDS[0]:
            raise OpenAIError(400, "schon beendet")
        return cancel(response_id, **kwargs)

    fake.responses.cancel = cancel_second_only
    app.cancel_openai_background(fake, openai_background_entry())
    assert fake.cancelled_responses == [IDS[1]]


def test_cancel_batch_sends_an_openai_background_entry_to_the_responses_and_a_batch_to_the_batches(app):
    fake = FakeOpenAI()
    app.cancel_batch(fake, openai_background_entry())
    assert fake.cancelled_responses == IDS and fake.cancelled == []
    app.cancel_batch(fake, openai_entry())
    assert fake.cancelled_responses == IDS and fake.cancelled == ["batch_abc123def456"]


# ---------- Echtes SDK ----------
def test_the_real_sdk_sends_the_documented_requests_and_reads_the_answers(app):
    """Der echte openai-Client (HTTP an einen Ersatz-Server): Pfade und Rumpf der Aufrufe, das Lesen der Antworten und
    ein 404 des Servers als abgelaufene Antwort. Wie die echte API antwortet, ist damit nicht geprüft."""
    seen = []

    def reply(response_id, text="", status="completed"):
        return openai_json_response(make_response(text, status=status, response_id=response_id).model_dump(mode="json"))

    def handler(request):
        path = request.url.path
        seen.append((request.method, path, json.loads(request.content) if request.content else None))
        response_id = path.split("/")[3] if path.count("/") > 2 else None
        if request.method == "POST" and path == "/v1/responses":
            return reply("resp_real1", status="queued")
        if request.method == "GET" and response_id == "resp_gone":
            return openai_json_response({"error": {"message": "Response not found", "type": "invalid_request"}}, 404)
        if request.method == "GET":
            return reply(response_id, "Hallo Welt")
        return reply(response_id, status="cancelled")

    client = real_openai_client(handler)
    name, keyed, started = start(app, client, ["P1"], system="Sei kurz.", max_out=4096)
    assert started == {"prompt-1": "resp_real1"} and keyed == {"prompt-1": "P1"}
    content = [{"type": "input_file", "file_id": "file-A"}, {"type": "input_text", "text": "P1"}]
    assert seen[0] == ("POST", "/v1/responses", {
        "model": "gpt-6-astra", "background": True, "store": True, "instructions": "Sei kurz.",
        "max_output_tokens": 4096, "reasoning": {"effort": "high"}, "input": [{"role": "user", "content": content}]})
    entry = {"name": name, "prompts": {**keyed, "prompt-2": "P2"}, "interactions": {**started, "prompt-2": "resp_gone"}}
    state, rows, error, api_model = app.fetch_openai_background(client, entry)
    assert (state, error, api_model) == ("completed", None, MODEL)
    assert [(r["key"], r["text"], r["finish"]) for r in rows] == [("prompt-1", "Hallo Welt", "STOP"),
                                                                  ("prompt-2", "", "failed")]
    assert "gibt es bei OpenAI nicht mehr" in rows[1]["error"]
    app.cancel_openai_background(client, {"interactions": started})
    assert [(method, path) for method, path, _ in seen[1:]] == [
        ("GET", "/v1/responses/resp_real1"), ("GET", "/v1/responses/resp_gone"),
        ("POST", "/v1/responses/resp_real1/cancel")]


# ---------- Oberfläche: Auswahl und Formular ----------
@ui
def test_openai_offers_both_modes_and_starts_in_the_batch_mode(use_openai, app):
    use_openai()
    at = new_openai_app()
    at.run()
    assert not at.exception
    assert at.radio(key="mode").options == [MODE_BATCH, MODE_BG] and at.radio(key="mode").value == MODE_BATCH
    assert not [c for c in captions(at) if "nur der Batch-Modus" in c]  # der Hinweis gilt nur ohne Hintergrund
    assert at.number_input(key="max_openai").value == 32768
    assert not [n for n in at.number_input if n.key == "max_openai_bg"]  # je Modus ein Feld
    assert button(at, "Batch starten") and not [b for b in at.button if b.label == "Im Hintergrund starten"]


@ui
def test_the_background_mode_of_openai_shows_its_own_field_caption_and_start_button(use_openai, app):
    use_openai()
    at = new_openai_app()
    at.run()
    background_mode(at)
    set_prompts(at, "Eins\n\n---\n\nZwei")
    assert not at.exception
    field = at.number_input(key="max_openai_bg")
    assert (field.value, field.max, field.min) == (32768, 128000, app.MIN_OUT)
    assert not [n for n in at.number_input if n.key == "max_openai"]
    assert any("2 Prompt(s) erkannt" in c and "Hintergrund-Antwort bei OpenAI" in c and "Standardpreis" in c
               and "Zero Data Retention" in c for c in captions(at))
    assert button(at, "Im Hintergrund starten") and not [b for b in at.button if b.label == "Batch starten"]


@ui
def test_the_price_box_names_the_background_mode_at_the_standard_price(use_openai):
    """Die Infobox der Seitenleiste hat die Zeile „Hintergrund“ (ohne Long Decode) und erklärt den fehlenden Rabatt."""
    use_openai()
    at = new_openai_app()
    at.run()
    [info] = [i for i in at.sidebar.info if i.value.startswith("**Kosten in USD")]
    assert "| Hintergrund, Prompt bis 272.000 Token |" in info.value and "Long Decode" not in info.value
    [note] = [c for c in at.sidebar.caption if "Stand der Preise" in c.value]  # daran hängt der Hilfetext
    assert "kostet den Standardpreis, den Rabatt gibt es nur im Batch" in note.help


@ui
def test_the_chosen_mode_carries_over_between_the_providers_that_have_a_background_mode(use_all):
    at = new_app()
    at.run()
    background_mode(at)  # Gemini im Hintergrund
    at.radio(key="provider").set_value(PROVIDER_OPENAI)
    at.run()
    assert not at.exception and at.radio(key="mode").value == MODE_BG
    assert at.number_input(key="max_openai_bg").value == 32768 and button(at, "Im Hintergrund starten")
    at.radio(key="provider").set_value(PROVIDER_CLAUDE)
    at.run()
    assert not at.exception and not [r for r in at.radio if r.key == "mode"]  # Claude kennt nur den Batch
    assert button(at, "Batch starten")
    at.radio(key="provider").set_value(PROVIDER_OPENAI)
    at.run()
    assert not at.exception and at.radio(key="mode").value == MODE_BG  # die Wahl bleibt, wo es sie gibt


# ---------- Oberfläche: Start ----------
@ui
def test_background_start_sends_the_pdfs_and_stores_the_entry(use_openai, home, app):
    fake = use_openai()
    at = new_openai_app()
    at.run()
    background_mode(at)
    at.file_uploader[0].set_value([("Buch 1.pdf", b"PDF-1", PDF), ("Buch 2.pdf", b"PDF-2", PDF)])
    at.text_area(key="system").set_value("Sei kurz.")
    at.selectbox(key="effort").set_value("high")
    at.number_input(key="max_openai_bg").set_value(4096)
    set_prompts(at, "Erster Prompt\n---\nZweiter Prompt")
    click(at, "Im Hintergrund starten")
    assert not at.exception and not at.error and "läuft bei OpenAI" in at.success[0].value
    assert fake.uploads == [b"PDF-1", b"PDF-2"] and fake.batch_requests == [] and fake.created_batches == []
    assert [c["purpose"] for c in fake.file_calls] == ["user_data", "user_data"]  # keine JSONL-Datei für einen Batch
    assert [r["input"][0]["content"][-1]["text"] for r in fake.response_requests] == ["Erster Prompt", "Zweiter Prompt"]
    first = fake.response_requests[0]
    assert [p["type"] for p in first["input"][0]["content"]] == ["input_file", "input_file", "input_text"]
    assert first["model"] == "gpt-6.3-astra" and first["instructions"] == "Sei kurz."
    assert first["reasoning"] == {"effort": "high"} and first["max_output_tokens"] == 4096
    assert first["background"] is True and first["store"] is True
    entry = read_history(home)[0]
    assert entry["provider"] == PROVIDER_OPENAI and entry["mode"] == "background" and "state" not in entry
    assert re.fullmatch(r"bg-\d{8}-\d{6}-[0-9a-f]{4}", entry["name"])
    assert (entry["model"], entry["think"], entry["max_out"]) == ("gpt-6.3-astra", "high", 4096)
    assert entry["pdf"] == "Buch 1.pdf, Buch 2.pdf" and entry["system"] == "Sei kurz."
    assert entry["interactions"] == {"prompt-1": IDS[0], "prompt-2": IDS[1]}
    assert entry["prompts"] == {"prompt-1": "Erster Prompt", "prompt-2": "Zweiter Prompt"}
    assert at.session_state["sel"] == app.entry_label(entry)  # der neue Eintrag ist im Jobs-Tab vorausgewählt
    assert re.fullmatch(r"background-openai-\d{8}-\d{4}", entry["label"])
    assert not list((home / "data").glob("requests_openai_*.jsonl"))


@ui
def test_a_failing_background_start_shows_the_error_cancels_the_running_ones_and_stores_nothing(use_openai, home):
    fake = use_openai(response_create_errors={1: OpenAIError(400, "Ungültige Anfrage")})
    at = new_openai_app()
    at.run()
    background_mode(at)
    set_prompts(at, "Eins\n---\nZwei")
    click(at, "Im Hintergrund starten")
    assert any("Start fehlgeschlagen" in e.value and "Prompt 2 von 2" in e.value for e in at.error)
    assert fake.cancelled_responses == [IDS[0]] and read_history(home) == []


@ui
def test_a_background_start_without_a_prompt_starts_nothing(use_openai, home):
    fake = use_openai()
    at = new_openai_app()
    at.run()
    background_mode(at)
    click(at, "Im Hintergrund starten")
    assert not at.exception and not at.success
    assert len(at.error) == 1 and "Es fehlt noch ein Prompt" in at.error[0].value
    assert fake.uploads == [] and fake.response_requests == [] and read_history(home) == []


@ui
def test_the_batch_mode_of_openai_still_starts_a_batch(use_openai, home):
    fake = use_openai()
    at = new_openai_app()
    at.run()
    set_prompts(at, "Frage")
    click(at, "Batch starten")
    assert not at.exception and not at.error and fake.response_requests == []
    assert len(fake.created_batches) == 1 and "mode" not in read_history(home)[0]


# ---------- Oberfläche: Jobs und Ergebnisse ----------
@ui
def test_the_jobs_tab_shows_partial_results_and_saves_the_final_one(use_openai, home):
    write_history(home, [openai_background_entry()])
    fake = use_openai(response_results=[{}, {"status": "in_progress"}])
    at = new_openai_app(TAB_JOBS)
    at.run()
    assert not at.exception
    assert any(", Hintergrund," in c and "Long Decode" not in c for c in captions(at))
    assert any("in_progress" in m and "1 von 2 Prompts fertig" in m for m in markdown(at))
    assert "OpenAI-Hintergrund-Antwort 1" in markdown(at) and "state" not in read_history(home)[0]
    fake.response_results[1] = {}
    click(at, "Status prüfen / Ergebnisse laden")
    saved = read_history(home)[0]
    assert saved["state"] == "completed" and saved["api_model"] == MODEL and saved["error"] is None
    assert [r["text"] for r in saved["rows"]] == ["OpenAI-Hintergrund-Antwort 1", "OpenAI-Hintergrund-Antwort 2"]
    assert fake.response_gets.count(IDS[0]) == 1  # die fertige Antwort wurde nicht erneut geladen
    at.run()
    assert any("2 von 2 Prompts fertig" in m for m in markdown(at))


@ui
def test_a_finished_openai_background_entry_reopens_without_the_api(use_openai, home):
    write_history(home, [finished_openai_background()])
    fake = use_openai(response_results=[OpenAIError(500)] * 2)
    at = new_openai_app(TAB_JOBS)
    at.run()
    assert not at.exception and not at.error and fake.response_gets == []
    assert any("Gesichertes Endergebnis" in c for c in captions(at))
    assert "Gesicherte Antwort" in markdown(at)


@ui
def test_an_expired_response_ends_the_entry_as_failed_and_says_why(use_openai, home):
    """Mit Zero Data Retention (oder nach der Aufbewahrung) gibt es die Antwort nicht mehr: 404 statt eines Hängers."""
    write_history(home, [openai_background_entry()])
    use_openai(response_results=[OpenAIError(404, "not found")] * 2)
    at = new_openai_app(TAB_JOBS)
    at.run()
    assert not at.exception
    saved = read_history(home)[0]
    assert saved["state"] == "failed" and "gibt es bei OpenAI nicht mehr" in saved["error"]
    assert all(r["finish"] == "failed" for r in saved["rows"])


@ui
def test_a_forbidden_background_entry_stops_the_polling_and_shows_the_error(use_openai, home):
    write_history(home, [openai_background_entry()])
    fake = use_openai(response_results=[OpenAIError(403, "Zugriff verweigert")])
    at = new_openai_app(TAB_JOBS)
    at.run()
    assert any("Abruf fehlgeschlagen" in e.value and "gestoppt" in e.value for e in at.error)
    at.run()
    assert fake.response_gets == [IDS[0]]  # kein weiterer Versuch


@ui
def test_the_background_cancel_button_cancels_every_response(use_openai, home):
    write_history(home, [openai_background_entry()])
    fake = use_openai(response_results=[{"status": "in_progress"}] * 2)
    at = new_openai_app(TAB_JOBS)
    at.run()
    assert not [b for b in at.button if b.label == "Batch abbrechen"]  # eigene Beschriftung wie bei Gemini
    click(at, "Läufe abbrechen")
    assert fake.cancelled_responses == IDS and fake.cancelled == []
    assert any("Abbruch angefordert" in w.value for w in at.warning)


@ui
def test_reuse_inputs_of_an_openai_background_entry_switches_to_its_provider_and_the_background_mode(use_openai, home):
    entry = openai_background_entry(think="medium", system="Kurz.", max_out=65536)
    write_history(home, [entry])
    use_openai()
    at = new_openai_app(TAB_JOBS)
    at.run()
    at.button(key="reuse:" + entry["name"]).click()
    at.run()
    assert not at.exception and at.session_state["view"] == TAB_NEW and at.session_state["provider"] == PROVIDER_OPENAI
    assert at.radio(key="mode").value == MODE_BG and at.selectbox(key="effort").value == "medium"
    assert at.text_area(key="raw").value == "Eins\n---\nZwei" and at.text_area(key="system").value == "Kurz."
    assert at.number_input(key="max_openai_bg").value == 65536


@ui
def test_reuse_inputs_keeps_the_background_limit_within_its_range(use_openai, home):
    entry = openai_background_entry(max_out=5_000_000)
    write_history(home, [entry])
    use_openai()
    at = new_openai_app(TAB_JOBS)
    at.run()
    at.button(key="reuse:" + entry["name"]).click()
    at.run()
    assert not at.exception and at.number_input(key="max_openai_bg").value == 128000


@ui
def test_a_truncated_openai_batch_answer_gets_no_pointer_to_the_background_mode(use_openai, home):
    """Der Hinweis „Mehr geht im Hintergrund“ gilt nur, wo der Hintergrund mehr Ausgabe-Token erlaubt (Gemini)."""
    entry = finished_openai_batch()
    entry["rows"] = [{**entry["rows"][0], "finish": "MAX_TOKENS"}]
    write_history(home, [entry])
    use_openai()
    at = new_openai_app(TAB_JOBS)
    at.run()
    assert not at.exception
    text = " ".join(markdown(at) + [w.value for w in at.warning] + captions(at))
    assert "Long Decode" not in text and "Hintergrund“ (Long" not in text


# ---------- Ältere Einträge (Abnahme: bleiben les- und löschbar) ----------
@ui
def test_older_openai_entries_without_a_mode_stay_readable_and_can_be_deleted(use_openai, home):
    finished, running = finished_openai_batch(name="batch_fertig", label="alt-fertig"), openai_entry(label="alt-läuft")
    write_history(home, [finished, running])
    fake = use_openai(batch_status="in_progress")
    at = new_openai_app(TAB_JOBS)
    at.run()
    assert not at.exception and not at.error
    assert fake.response_gets == []  # beide sind Batches: Die Responses API wird nicht gefragt
    assert any("Gesichertes Endergebnis" in c for c in captions(at))
    at.button(key="del:batch_fertig").click()
    at.run()
    assert not at.exception and [e["name"] for e in read_history(home)] == [running["name"]]
