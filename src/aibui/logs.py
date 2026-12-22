"""Protokoll der App (Issue #52): Meldungen in die Datei data/logs/ai-batch-ui.log und in das Terminal, in dem streamlit
run läuft. Dazu der Text, mit dem ein Fehler in der Oberfläche und im Protokoll steht.

Jedes Modul holt sich mit logging.getLogger(__name__) seinen Logger (aibui.gemini, aibui.views usw.). Eingerichtet wird
das Protokoll einmal vom Hauptskript mit setup_logging(). Ins Protokoll gehören Schritte, Größen, Zeiten und Fehler,
nie der Text eines Prompts, der Inhalt einer Datei oder ein Schlüssel (mask_secrets() fängt auch den Rest ab).
"""
import logging
import re
import sys
from importlib import metadata
from logging.handlers import RotatingFileHandler

from .config import BASE, LOG_BACKUPS, LOG_FILE, LOG_LEVEL, LOG_MAX_BYTES

LOGGER = "aibui"  # Wurzel aller Logger der App: Ihre Handler tragen die Meldungen von aibui.gemini, aibui.views usw.
LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
LOG_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
# Was nach einem Schlüssel aussieht: Google (AIza…), OpenAI und Anthropic (sk-…), Zugriffstoken von Google (ya29.…) und
# Bearer-Kopfzeilen. Davor darf kein Buchstabe stehen, damit „task-management-service“ nicht als „sk-…“ gilt.
SECRETS = re.compile(
    r"(?<![A-Za-z0-9_])AIza[0-9A-Za-z_\-]{20,}"
    r"|(?<![A-Za-z0-9_])sk-[A-Za-z0-9_\-]{16,}"
    r"|(?<![A-Za-z0-9_])ya29\.[0-9A-Za-z_\-]{20,}"
    r"|(?i:bearer)\s+[A-Za-z0-9._~+/\-]{16,}=*"
)
PACKAGES = ["streamlit", "google-genai", "openai", "anthropic"]  # deren Versionen stehen in der ersten Zeile


def mask_secrets(text):
    """Ersetzt alles, was wie ein API-Schlüssel oder ein Zugriffstoken aussieht, durch ***. Das ist ein Netz unter dem
    Boden: Die App loggt keine Schlüssel, aber eine Fehlermeldung eines SDKs könnte einen enthalten."""
    return SECRETS.sub("***", text)


class MaskingFormatter(logging.Formatter):
    """Formatiert wie logging.Formatter und macht danach Schlüssel in der ganzen Zeile unkenntlich, auch im
    Traceback."""

    def format(self, record):
        return mask_secrets(super().format(record))


def size_text(count):
    """Größe in Byte als kurzer Text für das Protokoll: 812 B, 412 KB, 1.5 MB."""
    if count < 1024:
        return f"{count} B"
    if count < 1024 ** 2:
        return f"{count / 1024:.0f} KB"
    return f"{count / 1024 ** 2:.1f} MB"


def versions_text():
    """Python und die wichtigsten Pakete mit Version: Bei „es ging gestern noch“ ist das die erste Frage."""
    parts = [f"Python {sys.version.split()[0]}"]
    for package in PACKAGES:
        try:
            parts.append(f"{package} {metadata.version(package)}")
        except metadata.PackageNotFoundError:
            parts.append(f"{package} fehlt")
    return ", ".join(parts)


def causes(error):
    """Der Fehler und seine Ursachen, die innerste zuletzt (wie sie ein Traceback zeigt: Ursache nach „from“, sonst der
    Fehler, bei dessen Behandlung dieser entstand)."""
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        yield error
        error = error.__cause__ or (None if error.__suppress_context__ else error.__context__)


def is_timeout(error):
    """Ist der Fehler (oder seine Ursache) eine Zeitüberschreitung? Die Bibliotheken nennen sie verschieden: httpx und
    httpx2 (unter dem Gemini-SDK) ReadTimeout und ConnectTimeout, openai und anthropic APITimeoutError, Python
    TimeoutError. Darum zählt der Name der Klasse und nicht die Klasse selbst: Keine der Bibliotheken muss hier
    importiert werden."""
    return any(isinstance(e, TimeoutError) or "timeout" in type(e).__name__.lower() for e in causes(error))


def is_connect_timeout(error):
    """Kam die Zeitüberschreitung schon beim Verbinden (ConnectTimeout bei httpx und httpx2, bei openai und anthropic
    die Ursache hinter APITimeoutError) und nicht erst beim Warten auf die Antwort?"""
    return any("connecttimeout" in type(e).__name__.lower() for e in causes(error))


def error_text(error):
    """Der Fehler als Text für die Oberfläche und das Protokoll. Eine Zeitüberschreitung sagt das SDK mit zwei Wörtern
    („timed out“), das hilft niemandem: Sie bekommt einen Satz, der sagt, was sie meist bedeutet, und beim Verbinden den
    Hinweis auf IPv6 (README, „Fehlersuche“). Bei jedem anderen Fehler steht dessen Text da, und hat er keinen, der Name
    der Klasse."""
    if is_timeout(error):
        text = (f"Zeitüberschreitung ({type(error).__name__}): Der Anbieter hat nicht rechtzeitig geantwortet. "
                "Das liegt meist an der Verbindung oder an einer Störung beim Anbieter. "
                "Später noch einmal versuchen.")
        if is_connect_timeout(error):
            text += " Beim Verbinden hilft oft ein Blick auf IPv6 und IPv4 des Netzes (README, „Fehlersuche“)."
        return text
    return str(error).strip() or type(error).__name__


def log_hint():
    """Satz für Fehlermeldungen der Oberfläche: wo die Einzelheiten stehen."""
    return f"Einzelheiten stehen im Protokoll ({LOG_FILE.relative_to(BASE).as_posix()})."


def _new_handlers(target):
    """Die Handler des Protokolls, fertig eingerichtet und mit target markiert: das Terminal und, wenn sie sich anlegen
    lässt, die Datei LOG_FILE. Dazu der Fehler beim Anlegen der Datei, sonst None."""
    formatter = MaskingFormatter(LOG_FORMAT, LOG_DATE_FORMAT)
    handlers, problem = [logging.StreamHandler()], None
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(RotatingFileHandler(LOG_FILE, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUPS,
                                            encoding="utf-8"))
    except OSError as e:
        problem = e
    for handler in handlers:
        handler.setFormatter(formatter)
        handler.aibui_target = target  # woran der nächste Aufruf erkennt, dass die Handler schon stehen
    return handlers, problem


def setup_logging():
    """Richtet das Protokoll ein und gibt den Logger der App zurück. Das Hauptskript ruft das bei jedem Rerun auf: Steht
    der Handler für LOG_FILE schon, passiert nichts. Zeigt LOG_FILE woandershin (andere AI_BATCH_UI_HOME), ersetzt der
    neue Handler den alten. Lässt sich die Datei nicht anlegen (Ordner schreibgeschützt), bleibt das Terminal, und die
    App läuft weiter: Ein Protokoll darf sie nie am Start hindern."""
    logger = logging.getLogger(LOGGER)
    target = str(LOG_FILE)
    if any(getattr(handler, "aibui_target", None) == target for handler in logger.handlers):
        return logger
    for handler in [h for h in logger.handlers if hasattr(h, "aibui_target")]:
        logger.removeHandler(handler)
        handler.close()
    handlers, problem = _new_handlers(target)
    for handler in handlers:
        logger.addHandler(handler)
    logger.setLevel(LOG_LEVEL)
    if problem:
        logger.warning("Die Protokolldatei %s lässt sich nicht anlegen (%s). Die Meldungen erscheinen nur hier.",
                       LOG_FILE, problem)
    logger.info("Protokoll in %s. %s", LOG_FILE if not problem else "diesem Terminal", versions_text())
    return logger
