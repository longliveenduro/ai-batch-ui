"""Anbieter (Gemini, OpenAI, Claude): die Beschreibung jedes Anbieters (PROVIDERS, Issue #62), Client bauen, Anbieter
und Betriebsart eines Eintrags, Status holen und sichern, Batch abbrechen. Hier kommt ein weiterer Anbieter dazu (siehe
README, Abschnitt 9.2)."""
import logging
from dataclasses import dataclass

import streamlit as st
from google import genai
from google.genai import types

from .background import cancel_background, fetch_background
from .claude_batch import claude_client, fetch_claude_batch
from .config import (BATCH_MAX_OUT, BG_DEFAULT_OUT, BG_MAX_OUT, CLAUDE_MAX_OUT, DONE, GEMINI_TIMEOUT_MS, OPENAI_MAX_OUT,
                     PROVIDER_CLAUDE, PROVIDER_GEMINI, PROVIDER_OPENAI)
from .history import mutate_jobs, runtime
from .openai_batch import fetch_openai_batch, openai_client
from .rows import parse_results

log = logging.getLogger(__name__)


def make_client(provider, api_key):
    """Client des Anbieters. Der von Gemini bekommt ein Zeitlimit je HTTP-Anfrage (Issue #52): Das SDK hat von sich aus
    keines und wartet bei einem Server, der nicht antwortet, ewig. OpenAI und Anthropic haben eines in ihren SDKs."""
    if provider == PROVIDER_OPENAI:
        return openai_client(api_key)
    if provider == PROVIDER_CLAUDE:
        return claude_client(api_key)
    return genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=GEMINI_TIMEOUT_MS))


def entry_provider(j):
    """Anbieter eines Eintrags. Das Feld provider ist Pflicht: Neue Einträge schreiben es immer. Einträge von vor
    Issue #8 haben es nicht (sie stammen alle von Gemini) und werden nicht nachträglich ergänzt. Fehlt es oder ist der
    Wert unbekannt, gilt der Eintrag als Gemini-Eintrag."""
    return j["provider"] if j.get("provider") in (PROVIDER_OPENAI, PROVIDER_CLAUDE) else PROVIDER_GEMINI


def entry_mode(j):
    """Betriebsart eines Eintrags: "background", "batch" oder "sync". Den synchronen Modus gibt es nicht mehr, ältere
    Einträge davon bleiben aber lesbar. Ältere Einträge haben kein Feld mode (Batch)."""
    return j["mode"] if j.get("mode") in ("sync", "background") else "batch"


def refresh(client, j):
    before = (st.session_state.get("res:" + j["name"]) or {}).get("state") or j.get("state")
    if entry_mode(j) == "background":  # Hintergrund-Interaktionen: beendete Zeilen der letzten Abfrage bleiben stehen
        known = (st.session_state.get("res:" + j["name"]) or {}).get("rows") or j.get("rows")
        state, rows, err, api_model = fetch_background(client, j, known)
    elif entry_provider(j) == PROVIDER_OPENAI:
        state, rows, err, api_model = fetch_openai_batch(client, j)
    elif entry_provider(j) == PROVIDER_CLAUDE:
        state, rows, err, api_model = fetch_claude_batch(client, j)
    else:
        job = client.batches.get(name=j["name"])
        state, rows = job.state.name, None
        if state == "JOB_STATE_SUCCEEDED" and job.dest and job.dest.file_name:
            rows = parse_results(client.files.download(file=job.dest.file_name), j["prompts"])
        err, api_model = (str(job.error) if job.error else None), job.model
    st.session_state["res:" + j["name"]] = {"state": state, "rows": rows, "error": err, "model": api_model}
    if state != before:  # nur ein Wechsel kommt ins Protokoll, nicht jede Abfrage im Abstand von POLL_SECONDS
        log.info("%s (%s, %s): Status %s, vorher %s%s", j["name"], entry_provider(j), entry_mode(j), state,
                 before or "unbekannt", f", Fehler: {err}" if err else "")
    if state in DONE:  # Endergebnis lokal sichern: bleibt nach Ablauf beim Anbieter erhalten und lädt ohne Abruf
        def save(jobs):
            for x in jobs:
                if x["name"] == j["name"]:
                    x.update(state=state, rows=rows, error=err, api_model=api_model)
        mutate_jobs(runtime().lock, save)


def batch_info(j):
    """Stand eines Batches: aus der laufenden Sitzung, sonst aus der lokalen Sicherung des Endergebnisses."""
    info = st.session_state.get("res:" + j["name"])
    if info is None and j.get("state") in DONE:
        info = {"state": j["state"], "rows": j.get("rows"), "error": j.get("error"), "model": j.get("api_model")}
    return info


def cancel_batch(client, j):
    log.info("Abbruch angefordert: %s (%s, %s)", j["name"], entry_provider(j), entry_mode(j))
    if entry_mode(j) == "background":
        cancel_background(client, j)
    elif entry_provider(j) == PROVIDER_OPENAI:
        client.batches.cancel(j["name"])
    elif entry_provider(j) == PROVIDER_CLAUDE:
        client.messages.batches.cancel(j["name"])
    else:
        client.batches.cancel(name=j["name"])


# ---------- Beschreibung der Anbieter (Issue #62) ----------
# Sie steht am Ende der Datei, weil sie in den folgenden Schritten die Funktionen der Anbieter nennt (gemini,
# openai_batch und claude_batch, siehe README, Abschnitt 9.1, Regel 1): Eine Registry in config.py könnte sie nicht
# importieren.
@dataclass(frozen=True, kw_only=True)
class MaxOut:
    """Das Feld „Max. Ausgabe-Token“ in einer Betriebsart: sein Schlüssel im Session State, die Obergrenze (sie gilt
    auch beim Übernehmen eines Eintrags), die Voreinstellung und der Hilfetext am Feld."""
    key: str
    cap: int
    default: int
    help: str


@dataclass(frozen=True, kw_only=True)
class CacheField:
    """Das Kästchen für den Prompt-Cache (nur Claude): Schlüssel, Beschriftung und Hilfetext."""
    key: str
    label: str
    help: str


@dataclass(frozen=True, kw_only=True)
class Provider:
    """Was die App über einen Anbieter weiß, soweit es die Formularfelder betrifft (Issue #62, Schritt 1): ein Eintrag
    je Anbieter in PROVIDERS. Das Hauptskript und fill_form() fragen diese Beschreibung, statt den Namen zu vergleichen,
    und FORM_KEYS (forms.py) leitet die Schlüssel der Felder daraus ab. Die Einträge sind unveränderlich (ein Tippfehler
    im Namen eines Felds ist schon beim Import ein TypeError). Wer ein Feld ergänzt, setzt es für jeden Anbieter: Ein
    Test prüft, dass kein Eintrag eines offen lässt."""
    name: str  # PROVIDER_…: im Radio der Seitenleiste, im Feld provider der Einträge und in den Texten
    key_env: str  # Umgebungsvariable des API-Keys (Vorbelegung des Felds in der Seitenleiste)
    model_key: str  # Schlüssel der Combobox „Modell“ (Session State, in FORM_KEYS)
    model_tooltip: str  # Text des Anbieters für das Fragezeichen am Feld „Modell“ (views.model_field())
    effort_key: str  # Schlüssel der Combobox „Denktiefe“
    effort_default: str  # Wert beim ersten Lauf: „Standard“ sendet nichts, bei Gemini steht dort high
    effort_tooltip: str  # Text des Anbieters für das Fragezeichen am Feld „Denktiefe“ (views.effort_field())
    max_batch: MaxOut  # „Max. Ausgabe-Token“ im Batch, bei einem Anbieter ohne Hintergrund-Modus das einzige Feld
    batch_caption: str  # Zeile unter dem Formular im Batch, {n} ist die Zahl der erkannten Prompts
    files_hint: str  # Satzende nach „Möglich sind “, wenn keine Datei angehängt ist
    batch_label: str  # Art des Eintrags im Tab „Jobs und Ergebnisse“: „Batch“, „Batch (OpenAI)“ usw.
    max_background: MaxOut | None = None  # dasselbe Feld im Hintergrund-Modus, None: den Modus gibt es nicht
    background_caption: str | None = None  # Zeile unter dem Formular im Hintergrund-Modus ({n} wie oben)
    batch_window: str | None = None  # Dauer des Batches in „Mit … läuft nur der Batch-Modus“ (nur ohne Hintergrund)
    cache: CacheField | None = None  # Kästchen für den Prompt-Cache, None: der Anbieter hat keines

    @property
    def has_background(self) -> bool:
        """Kennt der Anbieter den Modus „Hintergrund“? Nur dann zeigt das Formular die Wahl des Modus."""
        return self.max_background is not None

    def max_out(self, background: bool) -> MaxOut:
        """Das Feld „Max. Ausgabe-Token“ der Betriebsart. Ohne Hintergrund-Modus gilt immer das des Batches."""
        return self.max_background if background and self.max_background else self.max_batch

    def form_keys(self) -> tuple[str, ...]:
        """Die Schlüssel aller Formularfelder dieses Anbieters (daraus entsteht FORM_KEYS in forms.py)."""
        fields = (self.max_batch, self.max_background, self.cache)
        return (self.model_key, self.effort_key, *(f.key for f in fields if f))


# Hinweis für Gemini und OpenAI gleich: Was die App an Dateien nennt, wenn keine angehängt ist
_FILES_HINT_ALL = "Dokumente (PDF, Word, PowerPoint, Excel, Text), Bilder und bei Gemini auch Audio und Video."

_SPECS = (
    Provider(
        name=PROVIDER_GEMINI, key_env="GEMINI_API_KEY", batch_label="Batch",
        model_key="model_gemini",
        model_tooltip=("Die App ist auf die Gemini-4-Modelle zugeschnitten (Batch-Limit, Stufen der Denktiefe, "
                       "Caching)."),
        effort_key="think",
        effort_default="high",
        effort_tooltip=("thinking_level der Gemini API. „Standard“ sendet nichts, dann gilt die Voreinstellung des "
                        "Modells (medium bei Carbon und Argon, high bei Neon und Hydrogen). Eine Stufe, die das "
                        "Modell nicht kennt, lehnt die API ab, der Fehler steht dann im Ergebnis."),
        files_hint=_FILES_HINT_ALL,
        max_batch=MaxOut(key="max_batch", cap=BATCH_MAX_OUT, default=BATCH_MAX_OUT,
                         help=("Im Batch-Betrieb begrenzt die API die Ausgabe auf 32768 Token. Mehr geht im Modus "
                               "„Hintergrund“ (Long Decode).")),
        max_background=MaxOut(key="max_bg", cap=BG_MAX_OUT, default=BG_DEFAULT_OUT,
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
    ),
    Provider(
        name=PROVIDER_OPENAI, key_env="OPENAI_API_KEY", batch_label="Batch (OpenAI)",
        model_key="model_openai",
        model_tooltip="Das Modell muss die Batch API und Dateieingaben (bei Bildern: Bildeingaben) unterstützen.",
        effort_key="effort",
        effort_default="Standard",
        effort_tooltip=("reasoning.effort der Responses API. „Standard“ sendet nichts, dann gilt die "
                        "Voreinstellung des Modells. Eine Stufe, die das Modell nicht kennt (z. B. „none“ bei "
                        "gpt-6-astra), lehnt die API ab, der Fehler steht dann im Ergebnis."),
        files_hint=_FILES_HINT_ALL,
        max_batch=MaxOut(key="max_openai", cap=OPENAI_MAX_OUT, default=32768,
                         help=("max_output_tokens. Denk-Token zählen zum Limit. Das Maximum hängt vom Modell ab "
                               "(bei den aktuellen Modellen bis 128.000).")),
        batch_window="Ergebnis innerhalb von 24 Stunden",
        batch_caption=("{n} Prompt(s) erkannt. Die OpenAI Batch API kostet 50 % des Standardpreises und liefert "
                       "die Ergebnisse innerhalb von 24 Stunden. Die Dateien stehen in jeder Anfrage an erster "
                       "Stelle, damit der Prefix für das automatische Caching (ab 1.024 Token) identisch ist. "
                       "Treffer siehst du unter „Jobs und Ergebnisse“."),
    ),
    Provider(
        name=PROVIDER_CLAUDE, key_env="ANTHROPIC_API_KEY", batch_label="Batch (Claude)",
        model_key="model_claude",
        model_tooltip=("Das Modell muss die Message Batches API und für die Denktiefe den Parameter effort kennen "
                       "(die aktuellen Modelle tun es)."),
        effort_key="effort_claude",
        effort_default="Standard",
        effort_tooltip=("output_config.effort der Messages API. „Standard“ sendet nichts, dann gilt die "
                        "Voreinstellung des Modells (medium bei Opus 5.5 und Haiku 5.5, sonst high). Eine Stufe, "
                        "die das Modell nicht kennt, lehnt die API ab, der Fehler steht dann im Ergebnis."),
        files_hint="PDF, Text (auch CSV) und Bilder.",
        max_batch=MaxOut(key="max_claude", cap=CLAUDE_MAX_OUT, default=32768,
                         help=("max_tokens. Denk-Token zählen zum Limit. Das Maximum hängt vom Modell ab (bei den "
                               "aktuellen Modellen bis 128.000).")),
        cache=CacheField(key="cache_claude",
                         label="Dateien im Prompt-Cache halten (1 Stunde)",
                         help=("Markiert die Dateien (samt Systemanweisung davor) für den Prompt-Cache von Claude. "
                               "Schreiben in den Cache kostet das Doppelte des Eingabepreises, Lesen nur einen "
                               "Bruchteil. Das lohnt sich bei vielen Prompts zu denselben Dateien. Weil ein Batch "
                               "seine Anfragen gleichzeitig bearbeitet, ist ein Treffer nicht garantiert "
                               "(Anthropic nennt 30 bis 98 %). Bei einem einzelnen Prompt kostet es nur mehr. Ohne "
                               "Dateien gibt es nichts zu cachen, und kürzere Präfixe als je nach Modell 512 bis "
                               "4.096 Token cacht Claude nicht.")),
        batch_window="Ergebnis meist innerhalb einer Stunde, spätestens nach 24 Stunden",
        batch_caption=("{n} Prompt(s) erkannt. Die Message Batches API von Anthropic kostet 50 % des "
                       "Standardpreises. Die meisten Batches enden innerhalb einer Stunde, Anfragen, die nach 24 "
                       "Stunden noch offen sind, verfallen. Die Dateien stehen in jeder Anfrage an erster Stelle. "
                       "Claude cacht sie nur, wenn du das Kästchen „Dateien im Prompt-Cache halten“ anschaltest. "
                       "Treffer siehst du unter „Jobs und Ergebnisse“."),
    ),
)


# Das Verzeichnis: ein Eintrag je Anbieter in der Reihenfolge der Auswahl in der Seitenleiste, die Vorgabe ist der
# erste. Die Texte stammen aus dem Hauptskript, in dem sie bis Schritt 1 von Issue #62 je Anbieter in einer
# if/elif-Kette standen.
PROVIDERS = {spec.name: spec for spec in _SPECS}
