"""Der Start einer Anfrage (Issue #61): Drive-Dateien laden, gleiche Dateien nur einmal senden, alle Dateien zum
Anbieter hochladen, den Namen wählen, beim Anbieter starten und den Eintrag im Verlauf speichern. Das gilt für alle
vier Wege (Gemini als Batch, Gemini im Hintergrund, OpenAI, Claude) und steht hier einmal. Das Hauptskript baut aus den
Widgets nur noch eine StartRequest, ruft run_start() und zeigt Erfolg oder Fehler an. Kein Streamlit-Aufruf in diesem
Modul.

Welcher Schritt gerade läuft, meldet run_start() über progress(text). Das Hauptskript zeigt ihn im Statusfeld und merkt
ihn für die Fehlermeldung („Start fehlgeschlagen bei …“). Die Schritte in ihrer Reihenfolge: „Lade PDFs aus Google Drive
…“ (nur mit Drive-Dateien), „Lade Datei k von n zu <Anbieter> hoch …“ (je Datei), „Erzeuge den Namen …“ (nur wenn das
Modell den Namen erzeugt) und „Starte …“. Ein Fehler in einem Schritt kommt unverändert beim Aufrufer an. Der Eintrag
wird erst gespeichert, wenn der Anbieter den Lauf angelegt hat."""
import hashlib
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, NamedTuple

from .drive import drive_fetch
from .history import mutate_jobs
from .naming import choose_label, label_kind
from .providers import PROVIDERS, background_providers, upload_to_provider
from .records import Entry, new_entry

log = logging.getLogger(__name__)


def no_client():
    """Ersatz für NamingSettings.get_client, wenn kein Name erzeugt wird: kein Gemini-Client."""
    return None


@dataclass(frozen=True, kw_only=True)
class NamingSettings:
    """Wie der Name eines neuen Eintrags entsteht, wenn das Feld „Name“ leer ist. auto: Das Modell erzeugt ihn (die
    Namensvergabe ist an und es gibt einen Gemini API-Key), sonst gilt der Standardname. get_client() liefert den
    Gemini-Client oder None und wird nur gerufen, wenn der Name wirklich erzeugt wird. model und think sind das
    Modell und die Denktiefe dafür."""
    auto: bool = False
    get_client: Callable[[], Any] = no_client
    model: str = ""
    think: str = ""


@dataclass(frozen=True, kw_only=True)
class StartRequest:
    """Eine Anfrage, wie die Oberfläche sie aus ihren Widgets sammelt. uploads sind die hochgeladenen Dateien als (Name,
    Inhalt), drive_refs die Drive-Dateien (IDs), die nach ihnen geladen werden. background ist der Modus „Hintergrund“
    (Gemini und OpenAI). think ist die Denktiefe des Anbieters („Standard“ sendet nichts), cache gilt nur bei Claude,
    code (Code-Ausführung, Issue #43, #124 und #127) bei Claude, Gemini und OpenAI im Hintergrund. label ist der
    eingetippte Name, leer heißt:
    erzeugen oder Standardname (siehe NamingSettings)."""
    provider: str
    model: str
    prompts: Sequence[str]
    think: str
    max_out: int
    background: bool = False
    uploads: Sequence[tuple[str, bytes]] = ()
    drive_refs: Sequence[str] = ()
    system: str = ""
    cache: bool = False
    code: bool = False
    label: str = ""
    naming: NamingSettings = NamingSettings()


class StartResult(NamedTuple):
    """Was ein Start liefert: den gespeicherten Eintrag und zur Anzeige, ob sein Name aus dem Prompt erzeugt wurde
    (generated) und, wenn das Erzeugen scheiterte, warum (name_error). Der Start lief dann mit dem Standardnamen."""
    entry: Entry
    generated: bool
    name_error: str | None


class Launched(NamedTuple):
    """Was der Anbieter angelegt hat: den Namen des Eintrags (Batch-ID, im Hintergrund-Modus ein eigener Name), die
    Prompts je Schlüssel und nur im Hintergrund-Modus die ID des Laufs je Schlüssel (Gemini: Interaktion, OpenAI:
    Antwort). Das Feld heißt interactions wie im Eintrag, ältere Verläufe bleiben so lesbar."""
    name: str
    keyed: dict[str, str]
    interactions: dict[str, str] | None = None


def unique_files(files):
    """Gleiche Dateien (gleicher Inhalt, verglichen über SHA-256) nur einmal: Die erste bleibt, die Reihenfolge auch."""
    unique, seen = [], set()
    for name, data in files:
        digest = hashlib.sha256(data).hexdigest()
        if digest not in seen:
            seen.add(digest)
            unique.append((name, data))
    return unique


def start_at_provider(client, request, files, title) -> Launched:
    """Den Lauf beim Anbieter anlegen: im Hintergrund-Modus je Prompt ein Lauf mit start_background, sonst ein Batch
    mit start, beide aus der Beschreibung des Anbieters (Gemini, OpenAI, Claude, siehe providers.PROVIDERS). files sind
    die schon hochgeladenen Dateien (Objekte des Anbieters), title ist der Name, den Gemini und OpenAI beim Batch
    führen (Claude kennt keinen)."""
    spec = PROVIDERS[request.provider]
    if request.background and spec.start_background:
        return Launched(*spec.start_background(client, request, files, title))
    return Launched(*spec.start(client, request, files, title))


def _flag(field, value: bool, background: bool) -> bool | None:
    """Der Wert eines Kästchens für den Eintrag: nur wenn der Anbieter das Kästchen hat und es in der Betriebsart
    wählbar ist (CheckField.offered(), Issue #127), sonst None (dann nennt der Eintrag es nicht)."""
    return value if field and field.offered(background) else None


def _upload_files(client, request: StartRequest, progress: Callable[[str], None]):
    """Lädt optional Drive-PDFs, entfernt inhaltliche Duplikate und lädt alle Dateien zum Anbieter hoch. Gibt
    (Dateinamen, hochgeladene Objekte) zurück."""
    files = list(request.uploads)
    if request.drive_refs:
        progress("Lade PDFs aus Google Drive …")
        files += [drive_fetch(ref) for ref in request.drive_refs]
    unique = unique_files(files)  # gleiche Dateien nur einmal senden
    names, uploaded = [name for name, _ in unique], []
    for k, (name, data) in enumerate(unique, 1):
        progress(f"Lade Datei {k} von {len(unique)} zu {request.provider} hoch …")
        uploaded.append(upload_to_provider(request.provider, client, name, data))
    return names, uploaded


def _resolve_label(request: StartRequest, progress: Callable[[str], None]):
    """Bestimmt den Namen des Eintrags (eingetippt, automatisch per Modell oder Standardname)."""
    naming = request.naming
    if naming.auto and not request.label.strip():
        progress("Erzeuge den Namen …")
    return choose_label(request.label, label_kind(request.provider, request.background), request.prompts,
                        naming.get_client, naming.model, naming.think, naming.auto)


def run_start(client, rt, request: StartRequest, progress: Callable[[str], None]) -> StartResult:
    """Die Anfrage starten und ihren Eintrag vorn im Verlauf speichern. Vor jedem Schritt, der dauern kann, ruft sie
    progress(text) auf (die Schritte stehen oben im Kopf des Moduls). client ist der Client des Anbieters, rt die
    Laufzeit mit der Sperre rt.lock für den Verlauf. Ein Fehler kommt unverändert beim Aufrufer an."""
    spec = PROVIDERS[request.provider]
    if request.background and not spec.has_background:
        raise ValueError(f"Den Modus „Hintergrund“ gibt es nur bei {background_providers()}.")
    names, uploaded = _upload_files(client, request, progress)
    title, generated, name_error = _resolve_label(request, progress)
    progress("Starte …")
    launched = start_at_provider(client, request, uploaded, title)
    entry = new_entry(name=launched.name, provider=request.provider, label=title, model=request.model, names=names,
                      prompts=launched.keyed, system=request.system, think=request.think, max_out=request.max_out,
                      mode="background" if request.background else None, interactions=launched.interactions,
                      cache=_flag(spec.cache, request.cache, request.background),
                      code=_flag(spec.code, request.code, request.background))
    mutate_jobs(rt.lock, lambda jobs: jobs.insert(0, entry))
    if launched.interactions is not None:  # Hintergrund-Modus: wie früher das Protokoll von start_background()
        log.info("%s: Eintrag %s mit %d Hintergrund-Lauf/-Läufen gespeichert", spec.name, entry["name"],
                 len(launched.interactions))
    return StartResult(entry, generated, name_error)
