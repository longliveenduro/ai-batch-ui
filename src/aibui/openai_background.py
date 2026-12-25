"""OpenAI im Hintergrund-Modus (Responses API mit background=true, Issue #123): Jeder Prompt läuft als eigene Antwort
auf den Servern von OpenAI. Die App muss dafür nicht laufen, sie fragt wie bei einem Batch nur den Stand ab. Es gilt der
Standardpreis, den Rabatt gibt es nur im Batch. Anders als bei Gemini bringt der Modus keine längere Ausgabe: Die
Grenze bleibt max_output_tokens. Starten, Abfragen und Abbrechen laufen über die Bausteine in background.py, die
Zeilen liest parse_openai_line() wie im Batch. Der Eintrag führt die IDs der Antworten im Feld interactions.

Dateien des Code Interpreters (Issue #127) gibt es nur hier: Die Antwort nennt sie (openai_citations()), oder sie liegen
ungenannt in ihrem Container (Dateiliste, Issue #162). Beim Abruf sichert die App beide sofort, bevor der Container
verfällt. Kein Streamlit-Aufruf in diesem Modul."""
import logging
from functools import partial

from .artifacts import save_artifact, saved_artifact
from .background import (
    api_model_of,
    background_state,
    cancel_all,
    cancel_runs,
    create_with_retry,
    http_code,
    new_run_name,
    poll_runs,
    runs_of,
    start_runs,
)
from .config import OPENAI_CODE_TOOL
from .logs import error_text
from .openai_batch import no_answer_text, openai_citations, openai_containers, openai_request, parse_openai_line
from .records import Entry, Row, RowFile, keyed_prompts
from .rows import as_dict

log = logging.getLogger(__name__)


def openai_background_request(model, files, prompt, system, effort, max_out, code=False):
    """Argumente für client.responses.create(): der Rumpf wie im Batch (openai_request(), die Dateien zuerst für den
    identischen Prefix), dazu background=True. store=True steht ausdrücklich da: Ohne es löscht OpenAI die Antwort eines
    Hintergrund-Laufs nach etwa 10 Minuten, mit store=True bleibt sie mindestens 30 Tage abrufbar (Doku „Data controls“,
    /v1/responses, Stand 20.12.2026). Bei Zero Data Retention gilt store immer als false, die Antwort verfällt dann nach
    etwa 10 Minuten (siehe fetch_openai_response()). Mit code bekommt das Modell den Code Interpreter (Issue #127)."""
    request = {**openai_request(model, files, prompt, system, effort, max_out), "background": True, "store": True}
    if code:
        request["tools"] = [dict(OPENAI_CODE_TOOL)]
    return request


def cancel_responses(client, ids):
    """Antworten abbrechen, siehe cancel_runs()."""
    return cancel_runs(client.responses.cancel, ids, "OpenAI")


def start_openai_background(client, model, files, prompts, system, effort, max_out,
                            code=False) -> tuple[str, dict[str, str], dict[str, str]]:
    """Jeden Prompt als Hintergrund-Antwort starten (alle gleichzeitig). Gibt wie die Starts der Batches zurück, was der
    Eintrag braucht: (Name des Eintrags, Prompts je Schlüssel, ID der Antwort je Schlüssel). Den Eintrag baut und
    speichert run_start() in starts.py. Scheitert einer, nimmt start_runs() die schon gestarteten zurück."""
    keyed = keyed_prompts(prompts)

    def launch(prompt):
        request = openai_background_request(model, files, prompt, system, effort, max_out, code)
        return create_with_retry(client.responses.create, request, "OpenAI").id

    return new_run_name(), keyed, start_runs(keyed, launch, lambda ids: cancel_responses(client, ids), "OpenAI")


def fetch_openai_response(client, response_id):
    """Eine Antwort als dict abfragen. Gibt es sie bei OpenAI nicht mehr (404), steht stattdessen eine fehlgeschlagene
    mit der Marke gone da, damit der Eintrag nicht an einer verschwundenen Antwort hängen bleibt. Andere Fehler gehen
    nach oben."""
    try:
        return as_dict(client.responses.retrieve(response_id))
    except Exception as e:
        if http_code(e) != 404:
            raise
        log.warning("OpenAI: Die Antwort %s gibt es bei OpenAI nicht mehr (404)", response_id)
        return {"status": "failed", "gone": True,
                "error": {"message": "Die Antwort gibt es bei OpenAI nicht mehr (gelöscht oder abgelaufen, mit Zero "
                                     "Data Retention nach etwa 10 Minuten)."}}


def parse_openai_response(d, key, prompts) -> Row:
    """Eine beendete Antwort (SDK-Objekt oder dict, auch failed oder cancelled) in eine Tabellenzeile (Row) überführen.
    Sie hat die Form einer Antwort in der Ausgabedatei eines Batches, darum liest parse_openai_line() sie."""
    return parse_openai_line({"custom_id": key, "response": {"status_code": 200, "body": as_dict(d)}}, prompts)


def _missing_reason(e, lost: str) -> str:
    """Der Grund, warum etwas aus einem Container fehlt: der Fehler und der Hinweis, dass der Container verfällt."""
    return (f"{error_text(e).rstrip('.')}. Der Container der Code-Ausführung verfällt 20 Minuten nach der letzten "
            f"Nutzung, {lost}")


def download_openai_file(client, entry_name: str, row_key: str, file_id: str, container_id: str, name: str) -> RowFile:
    """Eine Datei aus dem Container des Code Interpreters holen und lokal sichern (artifacts.py, Issue #127). Eine schon
    gesicherte fasst der Aufruf nicht an, ihr Container ist vielleicht schon verfallen. Scheitert das Holen (Container
    verfallen, Netz, Platte), kommt statt der Datei ein Eintrag mit dem Grund zurück: Die Antwort bleibt, und der
    nächste Abruf versucht es wieder."""
    saved = saved_artifact(entry_name, row_key, file_id)
    if saved:
        return saved
    try:
        data = client.containers.files.content.retrieve(file_id, container_id=container_id).read()
        return save_artifact(entry_name, row_key, file_id, name, data)
    except Exception as e:
        log.warning("OpenAI: Die erzeugte Datei %s (%s) ließ sich nicht holen: %s", file_id, row_key, error_text(e))
        return {"id": file_id, "name": name, "error": _missing_reason(e, "dann ist die Datei verloren.")}


def _add_listed_files(client, container_id: str, found: dict[str, tuple[str, str]]) -> RowFile | None:
    """Die Dateien, die das Modell in einem Container angelegt hat (source = assistant), auch ungenannte, in found
    nachtragen: je Datei-ID (Container-ID, Dateiname). Schon genannte behalten ihren Namen, hochgeladene (source = user)
    bleiben außen vor. Auf die Liste ist wenig Verlass (bytes fehlt, Pfade sind mitunter Unsinn), darum zählen nur ID
    und letzter Teil des Pfads. Scheitert sie, kommt statt None der Eintrag mit dem Grund zurück."""
    try:
        for f in client.containers.files.list(container_id, limit=100):
            if f.source == "assistant":
                found.setdefault(f.id, (container_id, (f.path or "").rsplit("/", 1)[-1] or f.id))
    except Exception as e:
        log.warning("OpenAI: Die Dateiliste des Containers %s ließ sich nicht abrufen: %s", container_id, error_text(e))
        return {"id": container_id, "listing": True, "error": _missing_reason(e, "dann sind ungenannte Dateien weg.")}
    return None


def _saved_before(earlier: Row | None, found) -> list[RowFile]:
    """Schon gesicherte Dateien einer früheren Abfrage, die diese nicht mehr findet (die Liste scheitert, weil der
    Container inzwischen verfallen ist): Sie liegen auf der Platte und bleiben in der Zeile."""
    files = earlier.get("files", []) if earlier else []
    return [f for f in files if "path" in f and f["id"] not in found]


def save_openai_files(client, entry_name: str, row: Row, response: dict, earlier: Row | None = None) -> None:
    """Die Dateien des Code Interpreters sichern: zuerst die, die die Antwort nennt, dann die ungenannten aus ihren
    Containern (Issue #162). Aus dem {"id": …} des Zeilenlesers wird je Datei das RowFile mit Name, Pfad und Größe,
    oder mit dem Grund, warum sie fehlt. earlier ist die Zeile der früheren Abfrage."""
    found, failed = openai_citations(response), []
    for container_id in openai_containers(response):
        if error := _add_listed_files(client, container_id, found):
            failed.append(error)
    files = [download_openai_file(client, entry_name, row["key"], file_id, *where) for file_id, where in found.items()]
    files += _saved_before(earlier, found)
    if files and row["error"] == no_answer_text(row["finish"]):
        row["error"] = None  # eine Antwort nur mit ungenannter Datei ist nicht „Keine Antwort“ (wie Issue #138)
    if files or failed:
        row["files"] = files + failed


def fetch_openai_background(client, j: Entry, known: list[Row] | None = None):
    """Stand eines OpenAI-Hintergrund-Eintrags als (state, rows, error, api_model), wie bei den Batches. Je Prompt wird
    die Antwort abgefragt (poll_runs). Zeilen erscheinen, sobald ihre Antwort beendet ist. state ist in_progress,
    solange eine läuft, danach completed (einzelne Fehler stehen in den Zeilen), cancelled (alle abgebrochen) oder
    failed (alle fehlgeschlagen). Die Abschlussgründe der Zeilen sind der Status der Antwort, klein geschrieben. Dateien
    des Code Interpreters werden sofort gesichert. Fehlt eine (oder die Dateiliste), fragt der nächste Abruf die Antwort
    noch einmal ab (wie bei settled_rows()): Ist sie inzwischen weg (404), bleibt die schon gelesene Zeile stehen
    (Issue #127)."""
    earlier = {r["key"]: r for r in known or []}

    def read(d, key):
        if d.get("gone") and key in earlier:
            return earlier[key]
        row = parse_openai_response(d, key, j["prompts"])
        save_openai_files(client, j["name"], row, d, earlier.get(key))
        return row

    fetch_one = partial(fetch_openai_response, client)
    running, ordered = poll_runs(runs_of(j), known, fetch_one, read)
    state, error = background_state(running, ordered, cancelled="cancelled", failed="failed")
    return state, ordered, error, api_model_of(ordered)


def cancel_openai_background(client, j: Entry):
    """Alle Antworten eines Eintrags abbrechen, siehe cancel_all()."""
    cancel_all(client.responses.cancel, j, "OpenAI")
