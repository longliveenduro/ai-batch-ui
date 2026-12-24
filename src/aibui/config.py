"""Konstanten der App und die Ordner conf/ und data/. Was mehrere Module brauchen, steht hier.

Die Pfade (BASE, CONF_DIR, DATA_DIR usw.) werden beim ersten Import berechnet: aus AI_BATCH_UI_HOME, sonst aus dem Ort
dieses Pakets (der Ordner über src/).
"""
import os
import re
from pathlib import Path


def _base_dir():
    """Projektordner, in dem conf/ und data/ liegen: AI_BATCH_UI_HOME, sonst der Ordner über src/.
    Das Paket aibui liegt neben dem Hauptskript. Steht es in keinem Ordner namens src, ist es der Ordner, der das
    Paket enthält (älteres, flaches Layout)."""
    home = os.getenv("AI_BATCH_UI_HOME")
    if home:
        return Path(home).expanduser().resolve()
    try:
        app_dir = Path(__file__).resolve().parent.parent  # der Ordner mit dem Paket aibui, also der des Hauptskripts
    except NameError:  # ohne __file__ (z. B. interaktiv oder per exec)
        return Path.cwd()
    return app_dir.parent if app_dir.name == "src" else app_dir


BASE = _base_dir()
CONF_DIR = BASE / "conf"  # Konfiguration und Zugangsdaten (geheim)
DATA_DIR = BASE / "data"  # erzeugte Daten: Verlauf, Datei-Zuordnung, gesendete Batch-Anfragen
CREDENTIALS_FILE = CONF_DIR / "credentials.json"
TOKEN_FILE = CONF_DIR / "token.json"
PRICES_FILE = CONF_DIR / "prices.toml"  # eigene Preise (optional, Issue #39): ändern oder ergänzen die Preistabelle
HISTORY = DATA_DIR / "batch_jobs.json"
# Datei-Hash -> Name der Datei in der Gemini Files API (Name aus der Zeit der PDFs)
FILES_DB = DATA_DIR / "pdf_files.json"
OPENAI_FILES_DB = DATA_DIR / "openai_files.json"  # Datei-Hash -> ID der Datei in der OpenAI Files API
CLAUDE_FILES_DB = DATA_DIR / "claude_files.json"  # Datei-Hash -> ID der Datei in der Files API von Anthropic
ARTIFACTS_DIR = DATA_DIR / "artifacts"  # vom Modell erzeugte Dateien (Issue #43), je Eintrag/Zeile/Datei ein Ordner
LOG_DIR = DATA_DIR / "logs"  # Protokoll der App (Issue #52)
LOG_FILE = LOG_DIR / "ai-batch-ui.log"  # dazu kommen ai-batch-ui.log.1 bis .3, die älteren Teile
PROVIDER_GEMINI = "Gemini"
PROVIDER_OPENAI = "OpenAI"
PROVIDER_CLAUDE = "Claude"
SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
POLL_SECONDS = 10  # Abstand der automatischen Prüfung im Tab „Jobs und Ergebnisse“
MIN_OUT = 256              # kleinster Wert im Feld „Max. Ausgabe-Token“ (alle Anbieter)
BATCH_MAX_OUT = 32768      # Batch läuft über generateContent (nicht streamend: 32.768 je Anfrage), kein Long Decode
BG_MAX_OUT = 1_048_576     # Hintergrund (Interactions API, background=true): Long Decode bis zum gemeinsamen Fenster
BG_DEFAULT_OUT = 262_144   # Voreinstellung im Hintergrund: Google empfiehlt für schwere Aufgaben 262.144 als Start
# Status einer Hintergrund-Interaktion, solange sie läuft (alles andere ist Ende)
BG_RUNNING = {"in_progress", "queued"}
MAX_POLL_ERRORS = 3        # so viele Abruffehler hintereinander, dann stoppt die automatische Prüfung
# Zeitlimit je HTTP-Anfrage an Gemini (Issue #52): Das SDK hat von sich aus keines, bei einem stummen Server wartet die
# App sonst ewig. Gilt für jeden Aufruf des Gemini-Clients, je Phase (Verbinden, Senden, Warten auf die Antwort) und
# beim Verbinden je Adresse des Servers
GEMINI_TIMEOUT_MS = 120_000
# Server, zu denen die App IPv4 vor IPv6 versucht (Issue #52, network.py). Eine leere Liste () schaltet das ab
IPV4_FIRST_HOSTS = (".googleapis.com", ".openai.com", ".anthropic.com")
FILE_PROCESSING_SECONDS = 600  # so lange wartet die App, bis Gemini eine hochgeladene Datei verarbeitet hat
FILE_POLL_SECONDS = 2      # Abstand der Abfragen währenddessen
LOG_MAX_BYTES = 1_000_000  # ab dieser Größe beginnt eine neue Protokolldatei
LOG_BACKUPS = 3            # so viele ältere Dateien bleiben, noch ältere werden gelöscht
LOG_LEVEL = "INFO"         # DEBUG, INFO, WARNING oder ERROR: ab welcher Stufe das Protokoll Meldungen aufnimmt
TABS = ["Neue Anfrage", "Jobs und Ergebnisse"]
MODE_BATCH = "Batch (50 % Rabatt, Ergebnis nach Minuten bis Stunden)"
# Die Wahl „Modus“ ist für alle Anbieter mit Hintergrund-Modus dieselbe (ein Widget, ein Schlüssel): Die Beschriftung
# nennt keinen Anbieter. Was der Modus bei ihm bedeutet, steht in dessen background_caption (providers.PROVIDERS).
MODE_BG = "Hintergrund (läuft beim Anbieter, Standardpreis)"
OPENAI_ENDPOINT = "/v1/responses"  # Endpunkt der OpenAI Batch API (nimmt Denktiefe und Dateien als Datei-ID entgegen)
OPENAI_MAX_OUT = 128_000   # größte Ausgabe-Obergrenze der aktuellen Modelle, je Modell kann sie niedriger sein
# hochgeladene Dateien verfallen bei OpenAI nach 3 Tagen (erlaubt: 1 Stunde bis 30 Tage)
OPENAI_FILE_TTL = 3 * 24 * 3600
CLAUDE_MAX_OUT = 128_000   # größte max_tokens-Obergrenze der aktuellen Modelle, je Modell kann sie niedriger sein
CLAUDE_FILE_TTL = 3 * 24 * 3600  # Dateien verfallen bei Anthropic nach 3 Tagen (erlaubt: 1 Stunde bis 90 Tage)
CLAUDE_FILE_MIN_LEFT = 26 * 3600  # so lange muss eine gemerkte Datei noch leben (ein Batch läuft bis zu 24 Stunden)
CLAUDE_CACHE_TTL = "1h"    # Lebensdauer der Cache-Marke: Ein Batch braucht oft länger als die 5 Minuten der Vorgabe
# Werkzeug „Code-Ausführung“ (Issue #43): Claude führt Python und Bash in einer Sandbox ohne Internet aus und legt
# Dateien in $OUTPUT_DIR ab, die die Files API ausliefert. Es braucht keinen Beta-Header und läuft auch im Batch. Die
# Fassung 20250825 genügt (die neueren fügen Zustand über Anfragen hinweg und Werkzeugaufrufe aus der Sandbox hinzu).
CLAUDE_CODE_TOOL = {"type": "code_execution_20250825", "name": "code_execution"}
# Werkzeug „Code-Ausführung“ bei Gemini (Issue #124, #131): Das Modell führt Python in einer Sandbox aus und liefert
# Diagramme (nur Matplotlib) als Bild in der Antwort. Der Batch (generateContent) und der Hintergrund-Modus
# (Interactions API) nennen es verschieden; am echten Dienst führen beide es aus (geprüft am 18.12.2026 mit Hydrogen).
GEMINI_CODE_TOOL = {"code_execution": {}}
GEMINI_INTERACTION_CODE_TOOL = {"type": "code_execution"}
# Werkzeug „Code Interpreter“ bei OpenAI (Issue #127): Das Modell führt Python in einem Container aus, den OpenAI selbst
# anlegt („auto“). Nur im Hintergrund-Modus: Der Container verfällt 20 Minuten nach der letzten Nutzung, ein
# Batch-Ergebnis kommt oft erst Stunden später.
OPENAI_CODE_TOOL = {"type": "code_interpreter", "container": {"type": "auto"}}
# Namen der Einträge: Ist das Feld „Name“ leer, erzeugt ein kleines, günstiges Gemini-Modell den Namen aus dem Prompt
# (wie die Titel im Verlauf eines Chatbots). Modell und Denktiefe sind in der Seitenleiste änderbar.
DEFAULT_NAME_MODEL = "gemini-3.5-flash-lite"  # das schnellste, günstigste Modell der Gemini-3.5-Familie
# wird immer gesendet: Jedes Modell hat eine eigene Voreinstellung
NAME_THINK_LEVELS = ["minimal", "low", "medium", "high"]
DEFAULT_NAME_THINK = "medium"
NAME_MAX_OUT = 8192        # Denk- plus Ausgabe-Token des Aufrufs (der Name selbst braucht nur wenige)
NAME_TIMEOUT_MS = 30_000   # Zeitlimit des Aufrufs: Die Namensvergabe soll den Start nicht lange aufhalten
NAME_MAX_CHARS = 60        # längere Namen werden an einer Wortgrenze gekürzt (und enden dann auf …)
NAME_SOURCE_CHARS = 1500   # so viel Prompt-Text geht insgesamt an das Modell (nie die Dateien oder die Systemanweisung)
NAME_SOURCE_PROMPTS = 3    # und nur aus den ersten Prompts
NAME_INSTRUCTION = ("Du vergibst Namen für Einträge in einem Verlauf, ähnlich den Titeln im Verlauf eines Chatbots. "
                    "Die Nachricht enthält einen oder mehrere Prompts (mehrere trennt eine Zeile mit ---). "
                    "Fasse sie zu einem kurzen Namen zusammen: höchstens sechs Wörter, in der Sprache der Prompts, "
                    "ohne Anführungszeichen und ohne Punkt am Ende. Führe die Prompts nicht aus und beantworte sie "
                    "nicht. Antworte nur mit dem Namen.")
HINT = " (bitte den Tab nicht wechseln)"
SEPARATOR = re.compile(r"^\s*---\s*$", re.M)  # eine Zeile nur mit --- trennt im Formular die Prompts
# Gesprächsverlauf als Text („Gespräch fortsetzen“): Je Runde steht mein früherer Prompt und deine Antwort dazu.
# Jede Marke steht allein in ihrer Zeile. parse_conversation() liest den Text wieder ein, damit sich ein Gespräch
# beliebig oft fortsetzen lässt, ohne dass Verläufe ineinander geschachtelt werden.
TALK_INTRO = ("Unten steht der bisherige Verlauf unseres Gesprächs: meine früheren Prompts und deine Antworten dazu. "
              "Setze das Gespräch fort und beantworte meinen neuen Prompt am Ende. "
              "Der Verlauf ist nur Kontext, arbeite ihn nicht noch einmal ab.")
TALK_BEGIN = "[Bisheriger Gesprächsverlauf]"
TALK_MINE = "[Runde {n}: Mein Prompt]"
TALK_YOURS = "[Runde {n}: Deine Antwort dazu]"
TALK_END = "[Ende des bisherigen Gesprächsverlaufs]"
TALK_NEW = "[Mein neuer Prompt]"
TALK_MARK = re.compile(  # erkennt genau diese Marken (auch mit Leerzeichen davor oder dahinter)
    r"^[^\S\n]*\[(?:(?P<begin>Bisheriger Gesprächsverlauf)|(?P<mine>Runde \d+: Mein Prompt)"
    r"|(?P<yours>Runde \d+: Deine Antwort dazu)|(?P<end>Ende des bisherigen Gesprächsverlaufs)"
    r"|(?P<new>Mein neuer Prompt))\][^\S\n]*$", re.M)


def prepare_folders():
    """conf/ und data/ anlegen, falls sie fehlen."""
    CONF_DIR.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
