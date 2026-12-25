"""Dateien aus dem Code Interpreter von OpenAI (Issue #127): Das Werkzeug gibt es nur im Hintergrund-Modus, und beim
Abfragen sichert die App sofort aus dem Container die Dateien, die eine Antwort nennt, und die ungenannten aus seiner
Dateiliste (Issue #162). Ersatzdienst: FakeOpenAI mit containers. Gegen die echte OpenAI-API laufen diese Tests nicht
(README, „Verifikationsstand“).
"""
import json
from types import SimpleNamespace

import pytest
from openai.types.responses.tool import CodeInterpreter

from fakes import (
    FakeOpenAI,
    OpenAIError,
    bytes_response,
    citation,
    make_openai_body,
    make_response,
    openai_json_response,
    real_openai_client,
)
from helpers import (
    MODE_BATCH,
    MODE_BG,
    TAB_JOBS,
    captions,
    click,
    new_openai_app,
    openai_background_entry,
    read_history,
    set_prompts,
    write_history,
)

pytestmark = pytest.mark.usefixtures("fake_time")  # Wiederholungspausen kosten keine Zeit
ui = pytest.mark.ui

PDF_BYTES, PNG_BYTES = b"%PDF-1.7 Bericht", b"\x89PNG Diagramm"
FILES = {"cfile_1": PDF_BYTES, "cfile_2": PNG_BYTES}
CITED = [citation("cfile_1", "bericht.pdf"), citation("cfile_2", "diagramm.png", "cntr_fake2")]
ANSWER = {"text": "Fertig.", "annotations": CITED}
# Einträge der Dateiliste eines Containers: (Datei-ID, Pfad, Herkunft)
REPORT = ("cfile_1", "/mnt/data/bericht.pdf", "assistant")
CSV = ("cfile_3", "/mnt/data/zahlen.csv", "assistant")
UPLOAD = ("cfile_9", "/mnt/data/file-abc-werte.csv", "user")
CSV_BYTES = b"1,2,3"


def ran_code(*containers, text="Fertig.", **over):
    """Antwort, die in diesen Containern Code ausgeführt hat."""
    return {"text": text, "containers": list(containers), **over}


def one_prompt_entry(**over):
    return openai_background_entry(code=True, prompts={"prompt-1": "Mach eine Datei"},
                                   interactions={"prompt-1": "resp_fake000001"}, **over)


def fetch(app, fake, known=None):
    """Den Eintrag einmal abfragen: (state, die Zeile)."""
    state, rows, _, _ = app.fetch_openai_background(fake, one_prompt_entry(), known)
    [row] = rows
    return state, row


def code_box(at):
    [box] = [c for c in at.checkbox if c.label.startswith("Dateien erzeugen lassen")]
    return box


# ---------- Anfrageaufbau ----------
@pytest.mark.parametrize("code", [False, True])
def test_only_a_background_request_with_the_box_gets_the_code_interpreter(app, code):
    fake = FakeOpenAI()
    files = [SimpleNamespace(id="file-A", purpose="user_data")]
    app.start_openai_background(fake, "gpt-6-astra", files, ["P1", "P2"], "", "high", 32768, code)
    expected = [app.OPENAI_CODE_TOOL] if code else None
    assert [r.get("tools") for r in fake.response_requests] == [expected, expected]


def test_the_code_tool_fits_the_schema_of_the_sdk(app):
    tool = CodeInterpreter.model_validate(app.OPENAI_CODE_TOOL)
    assert tool.type == "code_interpreter" and tool.container.type == "auto"


def test_the_real_sdk_sends_the_tool_and_fetches_the_file_from_the_container(app, home):
    seen = []
    body = make_response("Fertig.", response_id="resp_1", annotations=[citation("cfile_1", "bericht.pdf")])
    queued = make_response("", status="queued", response_id="resp_1")

    def handler(request):
        seen.append((request.method, request.url.path, request.content))
        if request.url.path == "/v1/containers/cntr_fake1/files/cfile_1/content":
            return bytes_response(PDF_BYTES)
        return openai_json_response((queued if request.method == "POST" else body).model_dump(mode="json"))

    client = real_openai_client(handler)
    name, keyed, ids = app.start_openai_background(client, "gpt-6-astra", [], ["P1"], "", "high", 32768, True)
    assert json.loads(seen[0][2])["tools"] == [{"type": "code_interpreter", "container": {"type": "auto"}}]
    entry = openai_background_entry(name=name, prompts=keyed, interactions=ids)
    state, [row], _, _ = app.fetch_openai_background(client, entry)
    assert state == "completed" and [f["name"] for f in row["files"]] == ["bericht.pdf"]
    assert (home / "data" / row["files"][0]["path"]).read_bytes() == PDF_BYTES
    assert [path for _, path, _ in seen[1:]] == ["/v1/responses/resp_1",
                                                 "/v1/containers/cntr_fake1/files/cfile_1/content"]


# ---------- Zeilenleser ----------
def test_the_citations_are_listed_once_and_in_order(app):
    part = {"type": "output_text", "text": "a", "annotations": [
        {"type": "url_citation", "url": "https://example.com", "title": "x", "start_index": 0, "end_index": 0},
        citation("cfile_2", "b.png"), citation("cfile_1", "a.pdf")]}
    body = {"output": [{"type": "reasoning"}, {"type": "message", "content": [part]},
                       {"type": "message", "content": [{**part, "annotations": [citation("cfile_2", "b.png")]}]}]}
    assert app.openai_citations(body) == {"cfile_2": ("cntr_fake1", "b.png"), "cfile_1": ("cntr_fake1", "a.pdf")}
    assert app.openai_citations({"output": []}) == {}


def test_an_answer_with_only_a_file_is_not_an_error(app):
    prompts = {"prompt-1": "Mach eine Datei"}
    only_file = app.parse_openai_response(make_response("", annotations=[citation("cfile_1", "a.pdf")]),
                                          "prompt-1", prompts)
    assert only_file["error"] is None and only_file["files"] == [{"id": "cfile_1"}]
    nothing = app.parse_openai_response(make_response(""), "prompt-1", prompts)
    assert nothing["error"].startswith("Keine Antwort") and "files" not in nothing


# ---------- Abfragen und sichern ----------
def test_fetching_saves_the_cited_files_from_their_containers(app, home):
    fake = FakeOpenAI(response_results=[ANSWER], container_files=FILES)
    state, row = fetch(app, fake)
    assert state == "completed" and row["error"] is None and row["text"] == "Fertig."
    assert [(f["id"], f["name"], f["size"]) for f in row["files"]] == [
        ("cfile_1", "bericht.pdf", len(PDF_BYTES)), ("cfile_2", "diagramm.png", len(PNG_BYTES))]
    folder = "artifacts/bg-20261220-180000-dddd/prompt-1"
    assert [f["path"] for f in row["files"]] == [f"{folder}/cfile_1/bericht.pdf", f"{folder}/cfile_2/diagramm.png"]
    assert [(home / "data" / f["path"]).read_bytes() for f in row["files"]] == [PDF_BYTES, PNG_BYTES]
    assert fake.container_calls == [("cntr_fake1", "cfile_1"), ("cntr_fake2", "cfile_2")]


def test_a_saved_file_is_not_downloaded_again(app):
    fake = FakeOpenAI(response_results=[ANSWER], container_files=FILES)
    first = fetch(app, fake)[1]
    again = fetch(app, fake)[1]  # ohne die frühere Zeile: die Antwort wird neu gelesen, die Dateien nicht
    assert again["files"] == first["files"] and len(fake.container_calls) == 2


def test_an_expired_container_keeps_the_answer_and_the_next_fetch_tries_again(app, caplog):
    fake = FakeOpenAI(response_results=[{"text": "Fertig.", "annotations": CITED[:1]}])  # Datei fehlt: 404
    state, row = fetch(app, fake)
    assert state == "completed" and row["error"] is None and row["text"] == "Fertig."
    [failed] = row["files"]
    assert (failed["id"], failed["name"]) == ("cfile_1", "bericht.pdf") and "path" not in failed
    assert "Container is expired" in failed["error"] and "20 Minuten" in failed["error"]
    assert "ließ sich nicht holen" in caplog.text
    fake.container_files["cfile_1"] = PDF_BYTES
    row = fetch(app, fake, known=[row])[1]  # die Zeile mit der fehlenden Datei wird neu geholt
    assert len(fake.response_gets) == 2 and row["files"][0]["name"] == "bericht.pdf" and "error" not in row["files"][0]


def test_a_response_that_is_gone_while_reloading_a_file_keeps_the_answer(app):
    """Die Antwort ist inzwischen gelöscht oder abgelaufen (404): Die schon gelesene Zeile darf nicht durch eine
    fehlgeschlagene ersetzt werden. Ohne frühere Zeile bleibt es bei der fehlgeschlagenen (Issue #123)."""
    fake = FakeOpenAI(response_results=[{"text": "Fertig.", "annotations": CITED[:1]}])
    row = fetch(app, fake)[1]
    fake.response_results[0] = OpenAIError(404, "No response")
    state, again = fetch(app, fake, known=[row])
    assert state == "completed" and again == row
    assert fetch(app, fake)[0] == "failed"


# ---------- Ungenannte Dateien aus der Dateiliste (Issue #162) ----------
def test_the_containers_are_named_once_and_in_order(app):
    body = make_openai_body(containers=["cntr_b", "cntr_a", "cntr_b"])
    assert app.openai_containers(body) == ["cntr_b", "cntr_a"]
    assert app.openai_containers({"output": None}) == []


def test_unnamed_files_of_the_model_are_saved_and_uploads_stay_out(app, home):
    fake = FakeOpenAI(response_results=[ran_code("cntr_fake1", annotations=CITED[:1])],
                      container_files={"cfile_1": PDF_BYTES, "cfile_3": CSV_BYTES},
                      container_lists={"cntr_fake1": [CSV, REPORT, UPLOAD]})
    row = fetch(app, fake)[1]
    # zuerst die genannte, jede ID einmal, der Upload nie
    assert [(f["id"], f["name"]) for f in row["files"]] == [("cfile_1", "bericht.pdf"), ("cfile_3", "zahlen.csv")]
    assert (home / "data" / row["files"][1]["path"]).read_bytes() == CSV_BYTES
    assert fake.container_calls == [("cntr_fake1", "cfile_1"), ("cntr_fake1", "cfile_3")]


def test_each_container_is_listed_once_and_only_after_code_execution(app):
    fake = FakeOpenAI()  # eine Antwort ohne Code-Ausführung
    row = fetch(app, fake)[1]
    assert fake.list_calls == [] and "files" not in row
    fake = FakeOpenAI(response_results=[ran_code("cntr_fake1", "cntr_fake1", "cntr_fake2")],
                      container_files={"cfile_3": CSV_BYTES},
                      container_lists={"cntr_fake1": [], "cntr_fake2": [CSV]})
    row = fetch(app, fake)[1]
    assert fake.list_calls == ["cntr_fake1", "cntr_fake2"] and [f["name"] for f in row["files"]] == ["zahlen.csv"]
    assert fake.container_calls == [("cntr_fake2", "cfile_3")]


@pytest.mark.parametrize("listed, error", [([CSV], None), ([], "Keine Antwort"), (None, "Keine Antwort")])
def test_only_a_found_file_makes_an_answer_without_text_complete(app, listed, error):
    lists = {} if listed is None else {"cntr_fake1": listed}  # None: die Liste scheitert
    fake = FakeOpenAI(response_results=[ran_code("cntr_fake1", text="")], container_files={"cfile_3": CSV_BYTES},
                      container_lists=lists)
    row = fetch(app, fake)[1]
    if error:
        assert row["error"].startswith(error)
    else:
        assert row["error"] is None and row["files"][0]["name"] == "zahlen.csv"


def test_a_failing_list_keeps_the_answer_and_the_next_fetch_tries_again(app, caplog):
    fake = FakeOpenAI(response_results=[ran_code("cntr_fake1")])  # die Liste fehlt: 404
    state, row = fetch(app, fake)
    assert state == "completed" and row["error"] is None and row["text"] == "Fertig."
    [missing] = row["files"]
    assert (missing["id"], missing["listing"]) == ("cntr_fake1", True) and "path" not in missing
    assert "Container is expired" in missing["error"] and "20 Minuten" in missing["error"]
    assert "Dateiliste des Containers cntr_fake1" in caplog.text
    fake.container_lists["cntr_fake1"] = [CSV]
    fake.container_files["cfile_3"] = CSV_BYTES
    row = fetch(app, fake, known=[row])[1]  # die Zeile mit der gescheiterten Liste wird neu geholt
    assert [f["name"] for f in row["files"]] == ["zahlen.csv"] and "error" not in row["files"][0]


def test_a_saved_unnamed_file_stays_when_the_list_fails_later(app):
    lost = ("cfile_4", "/mnt/data/rest.txt", "assistant")  # steht in der Liste, ist aber nicht zu holen
    fake = FakeOpenAI(response_results=[ran_code("cntr_fake1")], container_files={"cfile_3": CSV_BYTES},
                      container_lists={"cntr_fake1": [CSV, lost]})
    row = fetch(app, fake)[1]
    assert ["error" in f for f in row["files"]] == [False, True]
    del fake.container_lists["cntr_fake1"]  # der Container ist inzwischen verfallen
    again = fetch(app, fake, known=[row])[1]
    assert [f["id"] for f in again["files"]] == ["cfile_3", "cntr_fake1"] and again["files"][0] == row["files"][0]


def test_a_broken_list_entry_does_not_topple_the_answer(app):
    """Im OpenAI-Forum belegt: Ein Pfad nennt zwei Dateien. Er kann auch fehlen."""
    broken = ("cfile_5", "/mnt/data/hello.csv /mnt/data/hello_plot.png", "assistant")
    nameless = ("cfile_6", None, "assistant")
    fake = FakeOpenAI(response_results=[ran_code("cntr_fake1")], container_files={"cfile_6": CSV_BYTES},
                      container_lists={"cntr_fake1": [broken, nameless]})
    state, row = fetch(app, fake)
    assert state == "completed" and row["error"] is None and row["text"] == "Fertig."
    assert [(f["name"], "error" in f) for f in row["files"]] == [("hello_plot.png", True), ("cfile_6", False)]


def test_the_real_sdk_reads_every_page_of_the_container_list(app):
    pages = []
    body = make_response("Fertig.", containers=["cntr_fake1"])

    def handler(request):
        path, after = request.url.path, request.url.params.get("after")
        if path == "/v1/containers/cntr_fake1/files":
            pages.append(after)
            file_id, name = ("cfile_2", "b.csv") if after else ("cfile_1", "a.csv")
            entry = {"id": file_id, "object": "container.file", "container_id": "cntr_fake1", "created_at": 1,
                     "bytes": None, "path": f"/mnt/data/{name}", "source": "assistant"}
            return openai_json_response({"object": "list", "data": [entry], "has_more": not after})
        if path.endswith("/content"):
            return bytes_response(CSV_BYTES)
        return openai_json_response(body.model_dump(mode="json"))

    state, [row], _, _ = app.fetch_openai_background(real_openai_client(handler), one_prompt_entry())
    assert state == "completed" and [f["name"] for f in row["files"]] == ["a.csv", "b.csv"]
    assert pages == [None, "cfile_1"]


# ---------- Oberfläche ----------
@ui
def test_the_code_box_is_only_selectable_in_the_background_mode(use_openai, app):
    use_openai()
    spec = app.PROVIDERS["OpenAI"].code
    at = new_openai_app()
    at.run()
    assert (code_box(at).disabled, code_box(at).value) == (True, False) and spec.batch_reason in captions(at)
    at.radio(key="mode").set_value(MODE_BG).run()
    assert not code_box(at).disabled and spec.batch_reason not in captions(at)
    at.checkbox(key="code_openai").check().run()
    at.radio(key="mode").set_value(MODE_BATCH).run()
    assert (code_box(at).disabled, code_box(at).value) == (True, False)
    at.radio(key="mode").set_value(MODE_BG).run()
    assert at.checkbox(key="code_openai").value is True and not at.exception  # die Wahl ist noch da


@ui
def test_a_background_start_with_the_box_sends_the_tool_and_says_to_keep_the_app_open(use_openai, home, app):
    fake = use_openai()
    at = new_openai_app()
    at.run()
    at.radio(key="mode").set_value(MODE_BG).run()
    at.checkbox(key="code_openai").check().run()
    set_prompts(at, "Mach eine Datei")
    click(at, "Im Hintergrund starten")
    assert not at.exception and fake.response_requests[0]["tools"] == [app.OPENAI_CODE_TOOL]
    assert read_history(home)[0]["code"] is True
    assert [w.value for w in at.warning] == [app.PROVIDERS["OpenAI"].code.start_note]


@ui
def test_the_batch_mode_never_sends_the_tool_even_if_the_box_was_checked_before(use_openai, home):
    fake = use_openai()
    at = new_openai_app()
    at.run()
    at.radio(key="mode").set_value(MODE_BG).run()
    at.checkbox(key="code_openai").check().run()
    at.radio(key="mode").set_value(MODE_BATCH).run()
    set_prompts(at, "Frage")
    click(at, "Batch starten")
    assert not at.exception and "tools" not in fake.batch_requests[0]["body"]
    assert "code" not in read_history(home)[0]


@ui
def test_the_jobs_tab_saves_the_files_offers_them_and_names_a_missing_one(use_openai, home):
    write_history(home, [one_prompt_entry()])
    use_openai(response_results=[ANSWER], container_files={"cfile_1": PDF_BYTES})  # das Diagramm fehlt
    at = new_openai_app(TAB_JOBS)
    at.run()
    assert not at.exception
    assert any(", Code-Ausführung" in c for c in captions(at))
    buttons = [b.proto.label for b in at.get("download_button") if "herunterladen" in b.proto.label]
    assert len(buttons) == 1 and buttons[0].startswith("bericht.pdf")
    assert any("„diagramm.png“ ist nicht verfügbar" in w.value and "20 Minuten" in w.value for w in at.warning)
    saved = read_history(home)[0]
    assert saved["state"] == "completed" and saved["rows"][0]["files"][0]["path"].endswith("cfile_1/bericht.pdf")


@ui
def test_the_jobs_tab_offers_an_unnamed_file_and_says_when_a_list_is_missing(use_openai, home):
    write_history(home, [one_prompt_entry()])
    use_openai(response_results=[ran_code("cntr_fake1", "cntr_fake2")], container_files={"cfile_3": CSV_BYTES},
               container_lists={"cntr_fake1": [CSV]})  # die Liste von cntr_fake2 scheitert
    at = new_openai_app(TAB_JOBS)
    at.run()
    assert not at.exception
    [button] = [b.proto.label for b in at.get("download_button") if "herunterladen" in b.proto.label]
    assert button.startswith("zahlen.csv")
    [warning] = [w.value for w in at.warning if "Dateiliste" in w.value]
    assert warning.startswith("Ungenannte Dateien fehlen vielleicht") and "Container is expired" in warning
    assert read_history(home)[0]["rows"][0]["files"][0]["path"].endswith("cfile_3/zahlen.csv")


@ui
def test_reuse_inputs_of_an_openai_entry_restores_the_code_box(use_openai, use_gemini, home):
    entry = one_prompt_entry(state="completed", rows=[], error=None)
    write_history(home, [entry])
    use_openai(), use_gemini()
    at = new_openai_app(TAB_JOBS)
    at.run()
    at.button(key="reuse:" + entry["name"]).click().run()
    assert not at.exception and at.checkbox(key="code_openai").value is True


@ui
def test_reuse_inputs_of_an_older_openai_entry_turns_the_code_box_off(use_openai, use_gemini, home):
    entry = openai_background_entry(state="completed", rows=[], error=None)  # Einträge von vor Issue #127 ohne code
    write_history(home, [entry])
    use_openai(), use_gemini()
    at = new_openai_app()
    at.session_state["code_openai"] = True
    at.run()
    at.session_state["view"] = TAB_JOBS
    at.run()
    at.button(key="reuse:" + entry["name"]).click().run()
    assert not at.exception and at.checkbox(key="code_openai").value is False
