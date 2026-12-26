"""Anbieter (Gemini, OpenAI, Claude): die Beschreibung jedes Anbieters (PROVIDERS, Issue #62, #86 und #87) und was sich
aus ihr ergibt: Client bauen, Dateien prüfen und hochladen, Anbieter und Betriebsart eines Eintrags, Status holen und
sichern, Batch abbrechen. Hier kommt ein weiterer Anbieter dazu (siehe docs/entwickeln.md, „Rezepte“)."""
import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePath
from typing import Any

import streamlit as st

from . import keys
from .background import BACKGROUND_DONE, cancel_background, fetch_background, start_background
from .claude_batch import (
    CLAUDE_CACHE_WRITE,
    CLAUDE_DONE,
    cancel_claude_batch,
    claude_cache_writes,
    claude_client,
    fetch_claude_batch,
    parse_claude_line,
    start_claude_batch,
    upload_file_claude,
)
from .config import (
    BATCH_MAX_OUT,
    BG_DEFAULT_OUT,
    BG_MAX_OUT,
    CLAUDE_MAX_OUT,
    OPENAI_MAX_OUT,
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_OPENAI,
)
from .files import FILE_TYPES, KIND_LABELS, OFFICE_EXTENSIONS, file_info
from .gemini import BATCH_DONE, cancel_gemini_batch, fetch_gemini_batch, gemini_client, start_batch, upload_file
from .history import mutate_jobs, runtime
from .openai_background import cancel_openai_background, fetch_openai_background, start_openai_background
from .openai_batch import (
    OPENAI_DONE,
    cancel_openai_batch,
    fetch_openai_batch,
    openai_client,
    parse_openai_line,
    start_openai_batch,
    upload_file_openai,
)
from .records import Entry
from .rows import parse_line

log = logging.getLogger(__name__)


def make_client(provider, api_key):
    """Client des Anbieters, gebaut mit der Funktion make_client aus dessen Eintrag (der von Gemini bekommt ein
    Zeitlimit, siehe gemini_client() und Regel 12 in 9.1)."""
    return PROVIDERS[provider].make_client(api_key)


def entry_provider(j: Entry):
    """Anbieter eines Eintrags. Das Feld provider ist Pflicht: Neue Einträge schreiben es immer. Einträge von vor
    Issue #8 haben es nicht (sie stammen alle von Gemini) und werden nicht nachträglich ergänzt. Fehlt es oder steht der
    Wert nicht in PROVIDERS, gilt der Eintrag als Gemini-Eintrag."""
    provider = j.get("provider")
    return provider if isinstance(provider, str) and provider in PROVIDERS else PROVIDER_GEMINI


def entry_spec(j: Entry):
    """Die Beschreibung (Provider) des Anbieters eines Eintrags: PROVIDERS[entry_provider(j)]."""
    return PROVIDERS[entry_provider(j)]


def entry_mode(j: Entry) -> str:
    """Betriebsart eines Eintrags: "background", "batch" oder "sync". Den synchronen Modus gibt es nicht mehr, ältere
    Einträge davon bleiben aber lesbar. Ältere Einträge haben kein Feld mode (Batch)."""
    mode = j.get("mode")
    return mode if mode in ("sync", "background") else "batch"


def is_done(j: Entry, state):
    """Ist state ein Endzustand des Anbieters dieses Eintrags (Feld done seiner Beschreibung)? Ab dann fragt die App den
    Eintrag nicht mehr ab, und sein Ergebnis bleibt lokal gesichert."""
    return state in entry_spec(j).done


def _fetch(client, j: Entry, spec):
    """Status, Zeilen, Fehlertext und Modell eines Eintrags beim Anbieter: im Hintergrund-Modus mit fetch_background
    aus dessen Beschreibung (beendete Zeilen der letzten Abfrage bleiben stehen), sonst mit fetch (Batch)."""
    if entry_mode(j) == "background" and spec.fetch_background:
        known = (st.session_state.get(keys.result_key(j["name"])) or {}).get("rows") or j.get("rows")
        return spec.fetch_background(client, j, known)
    return spec.fetch(client, j)


def refresh(client, j: Entry):
    spec = entry_spec(j)
    before = (st.session_state.get(keys.result_key(j["name"])) or {}).get("state") or j.get("state")
    state, rows, err, api_model = _fetch(client, j, spec)
    st.session_state[keys.result_key(j["name"])] = {"state": state, "rows": rows, "error": err, "model": api_model}
    if state != before:  # nur ein Wechsel kommt ins Protokoll, nicht jede Abfrage im Abstand von POLL_SECONDS
        log.info("%s (%s, %s): Status %s, vorher %s%s", j["name"], spec.name, entry_mode(j), state,
                 before or "unbekannt", f", Fehler: {err}" if err else "")
    if state in spec.done:  # Endergebnis lokal sichern: bleibt nach Ablauf beim Anbieter erhalten und lädt ohne Abruf
        def save(jobs: list[Entry]):
            for x in jobs:
                if x["name"] == j["name"]:
                    x.update(state=state, rows=rows, error=err, api_model=api_model)
        mutate_jobs(runtime().lock, save)


def batch_info(j: Entry):
    """Stand eines Batches: aus der laufenden Sitzung, sonst aus der lokalen Sicherung des Endergebnisses."""
    info = st.session_state.get(keys.result_key(j["name"]))
    state = j.get("state")
    if info is None and is_done(j, state):
        info = {"state": state, "rows": j.get("rows"), "error": j.get("error"), "model": j.get("api_model")}
    return info


def cancel_batch(client, j: Entry):
    spec = entry_spec(j)
    log.info("Abbruch angefordert: %s (%s, %s)", j["name"], spec.name, entry_mode(j))
    if entry_mode(j) == "background" and spec.cancel_background:
        spec.cancel_background(client, j)
    else:
        spec.cancel(client, j)


def background_providers():
    """Die Anbieter mit Hintergrund-Modus als Text für Meldungen: „Gemini“, bei mehreren „Gemini und …“."""
    return " und ".join(name for name, spec in PROVIDERS.items() if spec.has_background)


def naming_provider():
    """Die Beschreibung des Anbieters, der die Namen der Einträge erzeugt (Feld creates_names, heute Gemini). Das
    Hauptskript fragt ihn nach Name und API-Key, statt einen Anbieter zu nennen. Die Namensvergabe nutzt immer ihn, auch
    bei einem Lauf mit einem anderen Anbieter (Issue #86)."""
    return next(spec for spec in PROVIDERS.values() if spec.creates_names)


# ---------- Dateien je Anbieter (Issue #86) ----------
# Die Prüfung steht hier und nicht in files.py: Sie braucht die Angaben aller Anbieter, und files.py steht in der
# Modulliste unter providers.py und darf es nicht importieren (Regel 1 in 9.1).
def excluded_problem(provider, name):
    """Meldung, wenn der Anbieter Dateien mit dieser Endung nicht annimmt (Feld excluded), sonst None."""
    excluded = PROVIDERS[provider].excluded
    ext = PurePath(name).suffix.lower()
    if excluded and ext in excluded.extensions:
        return f"„{name}“: {ext}-Dateien nimmt {provider} nicht an, {excluded.hint}"
    return None


def check_files(provider, names):
    """Meldungen zu Dateien, die der Anbieter nicht annimmt, in der Reihenfolge der Namen. Eine leere Liste heißt: alles
    in Ordnung. Geprüft wird nur die Endung."""
    problems = []
    for name in names:
        try:
            kind, _ = file_info(name)
        except ValueError as e:
            problems.append(str(e))
            continue
        if kind not in PROVIDERS[provider].kinds:
            accepted = ", ".join(p for p, spec in PROVIDERS.items() if kind in spec.kinds)
            problems.append(f"„{name}“: {KIND_LABELS[kind]} nimmt {provider} nicht an, nur {accepted}.")
        elif problem := excluded_problem(provider, name):
            problems.append(problem)
    return problems


def types_overview():
    """Alle Endungen nach Art, als Text für die Hilfe am Datei-Feld. Eine Art, die nicht jeder Anbieter annimmt, nennt
    die Anbieter, die sie annehmen. Am Ende stehen die Endungen, die einzelne Anbieter ablehnen."""
    parts = []
    for kind, label in KIND_LABELS.items():
        extensions = ", ".join(ext for ext, (k, _) in FILE_TYPES.items() if k == kind)
        accepted = [name for name, spec in PROVIDERS.items() if kind in spec.kinds]
        only = "" if len(accepted) == len(PROVIDERS) else f" (nur {', '.join(accepted)})"
        parts.append(f"{label}{only}: {extensions}")
    for name, spec in PROVIDERS.items():
        if spec.excluded:
            parts.append(f"Nicht bei {name}: {', '.join(spec.excluded.extensions)}")
    return "\n\n".join(parts)


def upload_to_provider(provider, client, name, data):
    """Eine Datei zum Anbieter hochladen: Erst prüft check_files(), ob er sie annimmt (sonst ValueError mit der Meldung,
    bevor etwas hochgeht), dann lädt die Funktion upload_file aus seinem Eintrag sie hoch."""
    if problems := check_files(provider, [name]):
        raise ValueError(problems[0])
    return PROVIDERS[provider].upload_file(client, name, data)


# ---------- Beschreibung der Anbieter (Issue #62, #86 und #87) ----------
# Sie steht am Ende der Datei, weil sie die Funktionen der Anbieter nennt (gemini, openai_batch und claude_batch, siehe
# docs/entwickeln.md, Regel 1): Eine Registry in config.py könnte sie nicht importieren.
@dataclass(frozen=True, kw_only=True)
class MaxOut:
    """Das Feld „Max. Ausgabe-Token“ in einer Betriebsart: sein Schlüssel im Session State, die Obergrenze (sie gilt
    auch beim Übernehmen eines Eintrags), die Voreinstellung und der Hilfetext am Feld."""
    key: str
    cap: int
    default: int
    help: str


@dataclass(frozen=True, kw_only=True)
class CheckField:
    """Ein Kästchen des Formulars (bei Claude der Prompt-Cache und die Code-Ausführung, bei Gemini und OpenAI die
    Code-Ausführung): Schlüssel, Beschriftung und Hilfetext. Mit batch_reason gibt es das Kästchen nur im Modus
    „Hintergrund“: Im Batch ist es gesperrt, und darunter steht dieser Grund (Issue #127). start_note ist der Hinweis
    nach einem Start mit angehaktem Kästchen."""
    key: str
    label: str
    help: str
    batch_reason: str | None = None
    start_note: str | None = None

    def offered(self, background: bool) -> bool:
        """Lässt sich das Kästchen in der Betriebsart anhaken?"""
        return background or not self.batch_reason


@dataclass(frozen=True, kw_only=True)
class ExcludedFiles:
    """Endungen, die ein Anbieter nicht annimmt, obwohl er ihre Art kennt (Claude liest als Dokument nur PDF und Text,
    kein Word, PowerPoint und Excel): die Endungen und der Schluss der Meldung dazu. Die Meldung lautet „<Name>:
    <Endung>-Dateien nimmt <Anbieter> nicht an, <hint>“. Der Hinweis nennt also, was der Anbieter annimmt und was sich
    tun lässt."""
    extensions: tuple[str, ...]
    hint: str


@dataclass(frozen=True, kw_only=True)
class Provider:
    """Was die App über einen Anbieter weiß, ein Eintrag je Anbieter in PROVIDERS (Issue #62): die Formularfelder
    (Schritt 1), die Arten von Dateien, die er annimmt, Client, Upload, Start, Abruf und Abbruch, die Endzustände und
    die Art des Eintrags im Standardnamen (Schritt 2, Issue #86) sowie die Liste der Denktiefen, das Schreiben in den
    Cache und die Hinweise zu Preisen und geschätzten Kosten (Schritt 3, Issue #87; die Preise der Modelle stehen in
    models.MODELS). Das Hauptskript, die Prüfung der Dateien, der Start, der Abruf, die Denktiefen und die Kosten fragen
    diese Beschreibung, statt den Namen zu vergleichen, und FORM_KEYS (forms.py) leitet die Schlüssel der Felder daraus
    ab. Die Einträge sind unveränderlich (ein Tippfehler im Namen eines Felds ist schon beim Import ein TypeError). Wer
    ein Feld ergänzt, setzt es für jeden Anbieter: Ein Test prüft, dass kein Eintrag eines offen lässt."""
    name: str  # PROVIDER_…: im Radio der Seitenleiste, im Feld provider der Einträge und in den Texten
    key_env: str  # Umgebungsvariable des API-Keys (Vorbelegung des Felds in der Seitenleiste)
    model_key: str  # Schlüssel der Combobox „Modell“ (Session State, in FORM_KEYS)
    model_tooltip: str  # Text des Anbieters für das Fragezeichen am Feld „Modell“ (views.model_field())
    effort_key: str  # Schlüssel der Combobox „Denktiefe“
    effort_default: str  # Wert beim ersten Lauf: „Standard“ sendet nichts, bei Gemini steht dort high
    effort_tooltip: str  # Text des Anbieters für das Fragezeichen am Feld „Denktiefe“ (views.effort_field())
    efforts: tuple[str, ...]  # alle Stufen der Denktiefe ohne „Standard“, niedrigste zuerst (für unbekannte Modelle)
    max_batch: MaxOut  # „Max. Ausgabe-Token“ im Batch, bei einem Anbieter ohne Hintergrund-Modus das einzige Feld
    batch_caption: str  # Zeile unter dem Formular im Batch, {n} ist die Zahl der erkannten Prompts
    files_hint: str  # Satzende nach „Möglich sind “, wenn keine Datei angehängt ist
    batch_label: str  # Art des Eintrags im Tab „Jobs und Ergebnisse“: „Batch“, „Batch (OpenAI)“ usw.
    label_kind: str  # Art des Eintrags im Standardnamen (gemini-…, openai-…) und im Schlüssel des Namensfelds
    kinds: tuple[str, ...]  # Arten von Dateien, die er annimmt (Schlüssel von files.KIND_LABELS)
    done: frozenset[str]  # Endzustände des Batches beim Anbieter: Ab ihnen fragt die App einen Eintrag nicht mehr ab
    make_client: Callable[..., Any]  # (api_key) -> Client. Er braucht ein Zeitlimit je Anfrage (Regel 12 in 9.1)
    upload_file: Callable[..., Any]  # (client, name, data) -> hochgeladene Datei. Geprüft hat check_files() schon
    start: Callable[..., Any]  # (client, request, files, title) -> (Name beim Anbieter, Prompts je Schlüssel)
    fetch: Callable[..., Any]  # (client, j) -> (Status, Zeilen, Fehlertext, Modell)
    cancel: Callable[..., Any]  # (client, j): den Batch abbrechen
    parse_line: Callable[..., Any]  # der Zeilenleser (-> Row) von fetch: Ein Test verlangt Fälle dafür (READER_CASES)
    max_background: MaxOut | None = None  # dasselbe Feld im Hintergrund-Modus, None: den Modus gibt es nicht
    background_caption: str | None = None  # Zeile unter dem Formular im Hintergrund-Modus ({n} wie oben)
    comparison_note: str | None = None  # Zusatz in costs_note() zum Vergleich Batch gegen Hintergrund (nur mit diesem)
    start_background: Callable[..., Any] | None = None  # (client, request, files, title) -> (Name, Prompts, ID je Lauf)
    fetch_background: Callable[..., Any] | None = None  # (client, j, known) -> (Status, Zeilen, Fehlertext, Modell)
    cancel_background: Callable[..., Any] | None = None  # (client, j): alle Läufe des Eintrags abbrechen
    background_label: str | None = None  # Art des Eintrags im Tab „Jobs und Ergebnisse“ und Zeile der Preistabelle
    background_host: str | None = None  # wer den Lauf ausführt, für „läuft bei …“ nach dem Start (Google, OpenAI)
    batch_window: str | None = None  # Dauer des Batches in „Mit … läuft nur der Batch-Modus“ (nur ohne Hintergrund)
    cache: CheckField | None = None  # Kästchen für den Prompt-Cache, None: der Anbieter hat keines
    code: CheckField | None = None  # Kästchen für die Code-Ausführung (Dateien, Issue #43, #124, #127), None: keines
    cache_writes: Callable[..., Any] | None = None  # (usage) -> (Token, Token mal Preisfaktor) fürs Cache-Schreiben
    costs_help: str | None = None  # Zusatz des Anbieters im Tooltip unter der Kosten-Infobox (pricing.costs_help())
    costs_note: str | None = None  # Zusatz des Anbieters im Tooltip der geschätzten Kosten (costs.costs_note())
    excluded: ExcludedFiles | None = None  # Endungen, die er trotz passender Art ablehnt, None: keine
    creates_names: bool = False  # erzeugt dieser Anbieter die Namen der Einträge? Genau einer (siehe naming_provider())

    @property
    def has_background(self) -> bool:
        """Kennt der Anbieter den Modus „Hintergrund“? Nur dann zeigt das Formular die Wahl des Modus."""
        return self.max_background is not None

    def max_out(self, background: bool) -> MaxOut:
        """Das Feld „Max. Ausgabe-Token“ der Betriebsart. Ohne Hintergrund-Modus gilt immer das des Batches."""
        return self.max_background if background and self.max_background else self.max_batch

    def form_keys(self) -> tuple[str, ...]:
        """Die Schlüssel aller Formularfelder dieses Anbieters (daraus entsteht FORM_KEYS in forms.py)."""
        fields = (self.max_batch, self.max_background, self.cache, self.code)
        return (self.model_key, self.effort_key, *(f.key for f in fields if f))


# Die Starts der Batches (Feld start): Sie rufen die Funktionen der Anbieter mit dem, was die StartRequest (starts.py)
# trägt. Die Funktionen haben je Anbieter eine eigene Parameterliste (Gemini und OpenAI führen den Namen des Eintrags
# beim Batch, Claude kennt keinen, dafür die Cache-Marke und die Code-Ausführung), darum steht diese Zuordnung hier
# einmal und nicht mehr in einem Zweig je Anbieter. Ein neuer Anbieter schreibt seine Startfunktion gleich in dieser
# Form und braucht keine.
def _start_gemini(client, request, files, title):
    job, keyed = start_batch(client, request.model, files, request.prompts, request.system, request.think,
                             request.max_out, title, request.code)
    return job.name, keyed


def _start_openai(client, request, files, title):
    return start_openai_batch(client, request.model, files, request.prompts, request.system, request.think,
                              request.max_out, title)


def _start_claude(client, request, files, title):
    return start_claude_batch(client, request.model, files, request.prompts, request.system, request.think,
                              request.max_out, request.cache, request.code)


# Die Starts im Hintergrund-Modus (Feld start_background): dieselbe Form wie die der Batches, title bleibt ungenutzt
# (nur Batches führen einen Namen beim Anbieter). Sie liefern (Name des Eintrags, Prompts, ID je Schlüssel).
def _start_gemini_background(client, request, files, title):
    return start_background(client, request.model, files, request.prompts, request.system, request.think,
                            request.max_out, request.code)


def _start_openai_background(client, request, files, title):
    return start_openai_background(client, request.model, files, request.prompts, request.system, request.think,
                                   request.max_out, request.code)


# Hinweis für Gemini und OpenAI gleich: Was die App an Dateien nennt, wenn keine angehängt ist
_FILES_HINT_ALL = "Dokumente (PDF, Word, PowerPoint, Excel, Text), Bilder und bei Gemini auch Audio und Video."
# Hilfetext zu „Max. Ausgabe-Token“ bei OpenAI: im Batch und im Hintergrund dieselbe Grenze (max_output_tokens)
_OPENAI_MAX_HELP = ("max_output_tokens. Denk-Token zählen zum Limit. Das Maximum hängt vom Modell ab (bei den "
                    "aktuellen Modellen bis 128.000).")
_CLAUDE_HOUR, _CLAUDE_FIVE = (str(CLAUDE_CACHE_WRITE[ttl]).replace(".", ",") for ttl in ("1h", "5m"))

# Welche Arten von Dateien ein Anbieter annimmt (Feld kinds): OpenAI nennt in der Doku zu Dateieingaben (Responses API)
# Dokumente, Text und Tabellen als input_file, Bilder gehen als input_image. Audio und Video kennt es dort nicht. Claude
# liest Dokumente als document-Block und Bilder als image-Block, Audio und Video kennt es nicht. Gemini nimmt alle vier.
# Die Denktiefen (Feld efforts, Issue #10 und #87) gelten für ein Modell, das die Modelltabelle nicht kennt: bei Gemini
# alle fünf Stufen inkl. „minimal“ (gemini-helium; die älteren Gemini-4-Modelle lehnen „minimal“ ab), bei OpenAI und
# Claude alle Stufen, die das SDK kennt.
# Die Endzustände (Feld done) und die Funktionen (make_client bis parse_line, bei Claude auch cache_writes, bei Gemini
# und OpenAI start_background bis cancel_background) kommen aus dem Modul des Anbieters.
_SPECS = (
    Provider(
        name=PROVIDER_GEMINI, key_env="GEMINI_API_KEY", batch_label="Batch", label_kind="gemini", creates_names=True,
        kinds=("document", "image", "audio", "video"), done=BATCH_DONE | BACKGROUND_DONE,
        make_client=gemini_client, upload_file=upload_file, start=_start_gemini, fetch=fetch_gemini_batch,
        cancel=cancel_gemini_batch, parse_line=parse_line,
        start_background=_start_gemini_background, fetch_background=fetch_background,
        cancel_background=cancel_background, background_label="Hintergrund (Long Decode)", background_host="Google",
        model_key=keys.MODEL_GEMINI,
        model_tooltip=("Die App ist auf die Gemini-4-Modelle zugeschnitten (Batch-Limit, Stufen der Denktiefe, "
                       "Caching)."),
        effort_key=keys.THINK,
        effort_default="high",
        effort_tooltip=("thinking_level der Gemini API. „Standard“ sendet nichts, dann gilt die Voreinstellung des "
                        "Modells (medium bei Carbon, high bei Neon, Hydrogen und Helium). Eine Stufe, die das "
                        "Modell nicht kennt, lehnt die API ab, der Fehler steht dann im Ergebnis."),
        efforts=("minimal", "low", "medium", "high", "xhigh"),
        files_hint=_FILES_HINT_ALL,
        max_batch=MaxOut(key=keys.MAX_BATCH, cap=BATCH_MAX_OUT, default=BATCH_MAX_OUT,
                         help=("Im Batch-Betrieb begrenzt die API die Ausgabe auf 32768 Token. Mehr geht im Modus "
                               "„Hintergrund“ (Long Decode).")),
        max_background=MaxOut(key=keys.MAX_BG, cap=BG_MAX_OUT, default=BG_DEFAULT_OUT,
                              help=("Denk- und Ausgabe-Token zusammen. Bis 65536 ist es eine einzige Anfrage, "
                                    "darüber setzen Googles Server die Antwort in Schritten zu je 64K Token fort "
                                    "(Long Decode). Höchstens 1.048.576 Token minus Eingabe. Berechnet wird nur, "
                                    "was tatsächlich anfällt.")),
        batch_caption=("{n} Prompt(s) erkannt. Batch kostet 50 % des Standardpreises. Carbon unterstützt nur "
                       "implizites Caching (ab 4.096 Token, ohne Rabattgarantie): Die Dateien stehen in jeder "
                       "Anfrage an erster Stelle, damit der Prefix identisch ist. Treffer siehst du unter „Jobs "
                       "und Ergebnisse“."),
        background_caption=("{n} Prompt(s) erkannt. Jeder Prompt läuft als Hintergrund-Interaktion bei Google "
                            "(Interactions API, background=true), alle gleichzeitig. Long Decode setzt die Antwort "
                            "über 65.536 Token hinaus fort (bis 1.048.576 Token minus Eingabe). Die App muss nicht "
                            "laufen, sie fragt nur den Stand ab. Es gilt der Standardpreis statt des "
                            "Batch-Rabatts, und weil alle Prompts gleichzeitig starten, ist ein Cache-Treffer für "
                            "die Dateien nicht garantiert. Gespräche mit mehreren Prompts gibt es hier nicht (je "
                            "Prompt eine Interaktion), eine Fortsetzung steckt im Prompt."),
        comparison_note=("Der Vergleich nimmt dieselben Token an. Ein Batch kennt kein Long Decode, im "
                         "Hintergrund-Modus wird die Eingabe bei jedem Schritt erneut berechnet, meist als Cache."),
        code=CheckField(key=keys.CODE_GEMINI,
                        label="Bilder erzeugen lassen (Code-Ausführung)",
                        help=("Gibt Gemini das Werkzeug „Code-Ausführung“: Es führt Python in einer Sandbox aus "
                              "und kann so Diagramme (nur mit Matplotlib) als Bild liefern (funktioniert im Batch- "
                              "und Hintergrund-Modus). Nur Bilder: Office- und PDF-Dateien erzeugt Gemini so nicht. "
                              "Die App sichert die Bilder nach data/artifacts/ und bietet sie unter der Antwort zum "
                              "Herunterladen an. Bitte Gemini im Prompt ausdrücklich, den Code auszuführen und das "
                              "Bild zu liefern (sonst antwortet es mitunter nur mit Beispielcode). Laut Google kostet "
                              "das Werkzeug nichts extra, Code und Ergebnis zählen aber als Token.")),
        costs_help=("Der Hintergrund-Modus (Long Decode) kostet den Standardpreis und berechnet die Eingabe bei jedem "
                    "Schritt von 64K Token erneut, meist als Cache."),
        costs_note=("Die Werkzeug-Eingabe (Tool-Use-Token: Code und Ergebnis der Code-Ausführung, die das Modell "
                    "erneut liest) ist eingerechnet, zum Eingabepreis und ohne Cache-Rabatt."),
    ),
    Provider(
        name=PROVIDER_OPENAI, key_env="OPENAI_API_KEY", batch_label="Batch (OpenAI)", label_kind="openai",
        kinds=("document", "image"), done=OPENAI_DONE,
        make_client=openai_client, upload_file=upload_file_openai, start=_start_openai, fetch=fetch_openai_batch,
        cancel=cancel_openai_batch, parse_line=parse_openai_line,
        start_background=_start_openai_background, fetch_background=fetch_openai_background,
        cancel_background=cancel_openai_background, background_label="Hintergrund", background_host="OpenAI",
        model_key=keys.MODEL_OPENAI,
        model_tooltip="Das Modell muss die Batch API und Dateieingaben (bei Bildern: Bildeingaben) unterstützen.",
        effort_key=keys.EFFORT,
        effort_default="Standard",
        effort_tooltip=("reasoning.effort der Responses API. „Standard“ sendet nichts, dann gilt die "
                        "Voreinstellung des Modells. Eine Stufe, die das Modell nicht kennt (z. B. „none“ bei "
                        "gpt-6-astra), lehnt die API ab, der Fehler steht dann im Ergebnis."),
        efforts=("none", "minimal", "low", "medium", "high", "xhigh", "max"),
        files_hint=_FILES_HINT_ALL,
        max_batch=MaxOut(key=keys.MAX_OPENAI, cap=OPENAI_MAX_OUT, default=32768, help=_OPENAI_MAX_HELP),
        max_background=MaxOut(key=keys.MAX_OPENAI_BG, cap=OPENAI_MAX_OUT, default=32768, help=_OPENAI_MAX_HELP),
        batch_caption=("{n} Prompt(s) erkannt. Die OpenAI Batch API kostet 50 % des Standardpreises und liefert "
                       "die Ergebnisse innerhalb von 24 Stunden. Die Dateien stehen in jeder Anfrage an erster "
                       "Stelle, damit der Prefix für das automatische Caching (ab 1.024 Token) identisch ist. "
                       "Treffer siehst du unter „Jobs und Ergebnisse“."),
        background_caption=("{n} Prompt(s) erkannt. Jeder Prompt läuft als Hintergrund-Antwort bei OpenAI "
                            "(Responses API, background=true), alle gleichzeitig. Die App muss nicht laufen, sie "
                            "fragt nur den Stand ab. Die Antwort bleibt laut OpenAI mindestens 30 Tage abrufbar, "
                            "bei Zero Data Retention nur etwa 10 Minuten. Es gilt der Standardpreis statt des "
                            "Batch-Rabatts, und weil alle Prompts gleichzeitig starten, ist ein Cache-Treffer für "
                            "die Dateien nicht garantiert."),
        comparison_note=("Der Vergleich nimmt dieselben Token an. Der Hintergrund-Modus kennt keinen Batch-Rabatt: "
                         "Es gilt der Standardpreis."),
        code=CheckField(key=keys.CODE_OPENAI,
                        label="Dateien erzeugen lassen (Code-Ausführung)",
                        help=("Gibt dem Modell das Werkzeug „Code Interpreter“: Es führt Python in einem Container bei "
                              "OpenAI aus und kann so PDF, Excel, Word, Diagramme und mehr erzeugen. Die App sichert "
                              "beim Abfragen alle Dateien, die dabei entstehen (auch ungenannte, nicht die "
                              "hochgeladenen), nach data/artifacts/ und bietet sie unter der Antwort zum "
                              "Herunterladen an. Der Container verfällt 20 Minuten nach der "
                              "letzten Nutzung, eine bis dahin nicht gesicherte Datei ist verloren. Nenne im Prompt, "
                              "welche Datei entstehen soll. Nutzt das Modell das Werkzeug, entsteht je Antwort ein "
                              "eigener Container, den OpenAI zusätzlich berechnet (Preisliste „Containers“, Stand "
                              "23.12.2026: bei 1 GB 0,03 USD je 20-Minuten-Sitzung). Das steht nicht in der "
                              "Schätzung."),
                        batch_reason=("Die Code-Ausführung gibt es bei OpenAI nur im Modus „Hintergrund“: Der "
                                      "Container mit den Dateien verfällt 20 Minuten nach der letzten Nutzung, ein "
                                      "Batch-Ergebnis kommt oft erst Stunden später."),
                        start_note=("Code-Ausführung: Die App sichert die Dateien erst beim Abfragen. Lass den Tab "
                                    "„Jobs und Ergebnisse“ offen, bis alle Antworten da sind: Der Container verfällt "
                                    "20 Minuten nach der letzten Nutzung.")),
        costs_help=("Der Hintergrund-Modus kostet den Standardpreis, den Rabatt gibt es nur im Batch. Die Container "
                    "der Code-Ausführung stehen hier nicht."),
        costs_note=("Das Schreiben in den Cache, das OpenAI ab GPT-5.6 gesondert berechnet, ist nicht eingerechnet. "
                    "Die Container der Code-Ausführung auch nicht."),
    ),
    Provider(
        name=PROVIDER_CLAUDE, key_env="ANTHROPIC_API_KEY", batch_label="Batch (Claude)", label_kind="claude",
        kinds=("document", "image"), done=CLAUDE_DONE,
        excluded=ExcludedFiles(extensions=OFFICE_EXTENSIONS,
                               hint="nur PDF, Text (auch CSV) und Bilder. Exportiere sie als PDF (Tabellen als CSV)."),
        make_client=claude_client, upload_file=upload_file_claude, start=_start_claude, fetch=fetch_claude_batch,
        cancel=cancel_claude_batch, parse_line=parse_claude_line,
        model_key=keys.MODEL_CLAUDE,
        model_tooltip=("Das Modell muss die Message Batches API und für die Denktiefe den Parameter effort kennen "
                       "(die aktuellen Modelle tun es)."),
        effort_key=keys.EFFORT_CLAUDE,
        effort_default="Standard",
        effort_tooltip=("output_config.effort der Messages API. „Standard“ sendet nichts, dann gilt die "
                        "Voreinstellung des Modells (medium bei Opus 5.5 und Haiku 5.5, sonst high). Eine Stufe, "
                        "die das Modell nicht kennt, lehnt die API ab, der Fehler steht dann im Ergebnis."),
        efforts=("low", "medium", "high", "xhigh", "max"),
        files_hint="PDF, Text (auch CSV) und Bilder.",
        max_batch=MaxOut(key=keys.MAX_CLAUDE, cap=CLAUDE_MAX_OUT, default=32768,
                         help=("max_tokens. Denk-Token zählen zum Limit. Das Maximum hängt vom Modell ab (bei den "
                               "aktuellen Modellen bis 128.000).")),
        cache=CheckField(key=keys.CACHE_CLAUDE,
                         label="Dateien im Prompt-Cache halten (1 Stunde)",
                         help=("Markiert die Dateien (samt Systemanweisung davor) für den Prompt-Cache von Claude. "
                               "Schreiben in den Cache kostet das Doppelte des Eingabepreises, Lesen nur einen "
                               "Bruchteil. Das lohnt sich bei vielen Prompts zu denselben Dateien. Weil ein Batch "
                               "seine Anfragen gleichzeitig bearbeitet, ist ein Treffer nicht garantiert "
                               "(Anthropic nennt 30 bis 98 %). Bei einem einzelnen Prompt kostet es nur mehr. Ohne "
                               "Dateien gibt es nichts zu cachen, und kürzere Präfixe als je nach Modell 512 bis "
                               "4.096 Token cacht Claude nicht.")),
        code=CheckField(key=keys.CODE_CLAUDE,
                        label="Dateien erzeugen lassen (Code-Ausführung)",
                        help=("Gibt Claude das Werkzeug „Code-Ausführung“: Es führt Python in einer Sandbox ohne "
                              "Internet aus und kann so PDF, Excel, PowerPoint, Word und Diagramme erzeugen. Die App "
                              "lädt die Dateien beim Abruf nach data/artifacts/ und bietet sie unter der Antwort zum "
                              "Herunterladen an. Nenne im Prompt, welche Datei entstehen soll. Die Rechenzeit der "
                              "Sandbox kommt zu den Kosten dazu (Anthropic gibt monatlich freie Stunden) und steht "
                              "nicht in der Schätzung. Der Batch kann länger dauern.")),
        cache_writes=claude_cache_writes,
        batch_window="Ergebnis meist innerhalb einer Stunde, spätestens nach 24 Stunden",
        batch_caption=("{n} Prompt(s) erkannt. Die Message Batches API von Anthropic kostet 50 % des "
                       "Standardpreises. Die meisten Batches enden innerhalb einer Stunde, Anfragen, die nach 24 "
                       "Stunden noch offen sind, verfallen. Die Dateien stehen in jeder Anfrage an erster Stelle. "
                       "Claude cacht sie nur, wenn du das Kästchen „Dateien im Prompt-Cache halten“ anschaltest. "
                       "Treffer siehst du unter „Jobs und Ergebnisse“."),
        costs_help=("Einen Cache-Treffer gibt es nur mit dem Kästchen „Dateien im Prompt-Cache halten“. Das Schreiben "
                    "in den Cache kostet extra und steht hier nicht. Die Rechenzeit der Code-Ausführung auch nicht."),
        costs_note=(f"Das Schreiben in den Cache ist eingerechnet: das {_CLAUDE_HOUR}-fache des Eingabepreises bei "
                    f"einer Stunde Lebensdauer, das {_CLAUDE_FIVE}-fache bei fünf Minuten. Die Rechenzeit der "
                    "Code-Ausführung ist nicht eingerechnet."),
    ),
)


# Das Verzeichnis: ein Eintrag je Anbieter in der Reihenfolge der Auswahl in der Seitenleiste, die Vorgabe ist der
# erste. Die Texte der Formularfelder stammen aus dem Hauptskript, in dem sie bis Schritt 1 von Issue #62 je Anbieter in
# einer if/elif-Kette standen.
PROVIDERS = {spec.name: spec for spec in _SPECS}
