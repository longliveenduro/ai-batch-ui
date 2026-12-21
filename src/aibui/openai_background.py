"""OpenAI im Hintergrund-Modus (Responses API mit background=true, Issue #123): Jeder Prompt läuft als eigene Antwort
auf den Servern von OpenAI. Die App muss dafür nicht laufen, sie fragt wie bei einem Batch nur den Stand ab. Es gilt der
Standardpreis, den Rabatt gibt es nur im Batch. Anders als bei Gemini bringt der Modus keine längere Ausgabe: Die
Grenze bleibt max_output_tokens. Starten, Abfragen und Abbrechen laufen über die Bausteine in background.py, die
Zeilen liest parse_openai_line() wie im Batch. Der Eintrag führt die IDs der Antworten im Feld interactions. Kein
Streamlit-Aufruf in diesem Modul."""
import logging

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
from .openai_batch import openai_request, parse_openai_line
from .records import Entry, Row, keyed_prompts
from .rows import as_dict

log = logging.getLogger(__name__)


def openai_background_request(model, files, prompt, system, effort, max_out):
    """Argumente für client.responses.create(): der Rumpf wie im Batch (openai_request(), die Dateien zuerst für den
    identischen Prefix), dazu background=True. store=True steht ausdrücklich da: Ohne es löscht OpenAI die Antwort eines
    Hintergrund-Laufs nach etwa 10 Minuten, mit store=True bleibt sie mindestens 30 Tage abrufbar (Doku „Data controls“,
    /v1/responses, Stand 20.12.2026). Bei Zero Data Retention gilt store immer als false, die Antwort verfällt dann nach
    etwa 10 Minuten (siehe fetch_openai_response())."""
    return {**openai_request(model, files, prompt, system, effort, max_out), "background": True, "store": True}


def cancel_responses(client, ids):
    """Antworten abbrechen, siehe cancel_runs()."""
    return cancel_runs(client.responses.cancel, ids, "OpenAI")


def start_openai_background(client, model, files, prompts, system, effort,
                            max_out) -> tuple[str, dict[str, str], dict[str, str]]:
    """Jeden Prompt als Hintergrund-Antwort starten (alle gleichzeitig). Gibt wie die Starts der Batches zurück, was der
    Eintrag braucht: (Name des Eintrags, Prompts je Schlüssel, ID der Antwort je Schlüssel). Den Eintrag baut und
    speichert run_start() in starts.py. Scheitert einer, nimmt start_runs() die schon gestarteten zurück."""
    keyed = keyed_prompts(prompts)

    def launch(prompt):
        request = openai_background_request(model, files, prompt, system, effort, max_out)
        return create_with_retry(client.responses.create, request, "OpenAI").id

    return new_run_name(), keyed, start_runs(keyed, launch, lambda ids: cancel_responses(client, ids), "OpenAI")


def fetch_openai_response(client, response_id):
    """Eine Antwort als dict abfragen. Gibt es sie bei OpenAI nicht mehr (404), steht stattdessen eine fehlgeschlagene
    da, damit der Eintrag nicht an einer verschwundenen Antwort hängen bleibt. Andere Fehler gehen nach oben."""
    try:
        return as_dict(client.responses.retrieve(response_id))
    except Exception as e:
        if http_code(e) != 404:
            raise
        log.warning("OpenAI: Die Antwort %s gibt es bei OpenAI nicht mehr (404)", response_id)
        return {"status": "failed", "error": {"message": "Die Antwort gibt es bei OpenAI nicht mehr (gelöscht oder "
                                                         "abgelaufen, mit Zero Data Retention nach etwa 10 Minuten)."}}


def parse_openai_response(d, key, prompts) -> Row:
    """Eine beendete Antwort (SDK-Objekt oder dict, auch failed oder cancelled) in eine Tabellenzeile (Row) überführen.
    Sie hat die Form einer Antwort in der Ausgabedatei eines Batches, darum liest parse_openai_line() sie."""
    return parse_openai_line({"custom_id": key, "response": {"status_code": 200, "body": as_dict(d)}}, prompts)


def fetch_openai_background(client, j: Entry, known: list[Row] | None = None):
    """Stand eines OpenAI-Hintergrund-Eintrags als (state, rows, error, api_model), wie bei den Batches. Je Prompt wird
    die Antwort abgefragt (poll_runs). Zeilen erscheinen, sobald ihre Antwort beendet ist. state ist in_progress,
    solange eine läuft, danach completed (einzelne Fehler stehen in den Zeilen), cancelled (alle abgebrochen) oder
    failed (alle fehlgeschlagen). Die Abschlussgründe der Zeilen sind der Status der Antwort, klein geschrieben."""
    running, ordered = poll_runs(runs_of(j), known, lambda response_id: fetch_openai_response(client, response_id),
                                 lambda d, key: parse_openai_response(d, key, j["prompts"]))
    state, error = background_state(running, ordered, cancelled="cancelled", failed="failed")
    return state, ordered, error, api_model_of(ordered)


def cancel_openai_background(client, j: Entry):
    """Alle Antworten eines Eintrags abbrechen, siehe cancel_all()."""
    cancel_all(client.responses.cancel, j, "OpenAI")
