"""Bilder aus Antworten von Gemini (Issue #124). Die Code-Ausführung von Gemini liefert Diagramme (nur Matplotlib) als
Bild in der Antwort selbst, als Base64: Es gibt keine Datei-ID und keine Files API zum Abholen (Office- und PDF-Dateien
liefert sie nicht). Das Modul liest die Bilder aus den Teilen einer Antwort (Batch: inlineData, Hintergrund-Modus:
Inhalte vom Typ image), sichert sie über artifacts.py und gibt je Bild ein RowFile (records.py) zurück. Die Kennung der
Datei ist ein Hash ihres Inhalts, der Name bild-1.png usw. Die Base64-Daten verlassen das Modul nie: Weder die
Ergebniszeile noch der Verlauf (data/batch_jobs.json) noch das Protokoll enthalten sie. Ohne Streamlit und ohne SDK."""
import base64
import hashlib
import logging
from collections.abc import Iterable
from typing import Any

from .artifacts import save_artifact, saved_artifact
from .logs import error_text
from .records import RowFile

log = logging.getLogger(__name__)

# Endung zum MIME-Typ des Bilds. Gemini liefert Diagramme als PNG, jeder andere Typ bekommt img.
IMAGE_EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}
HASH_LENGTH = 16  # Zeichen des SHA-256, die als Datei-ID reichen: Sie trennt nur die Bilder einer Antwort


def _image_of(block: Any) -> tuple[str, str] | None:
    """(MIME-Typ, Base64) eines Bildes aus einem Block (Blob der Batch-Antwort oder Inhalt einer Interaktion), sonst
    None. Die Feldnamen stehen in beiden Schreibweisen da (mimeType und mime_type)."""
    if not isinstance(block, dict):
        return None
    mime = block.get("mimeType") or block.get("mime_type") or ""
    data = block.get("data")
    return (mime, data) if mime.startswith("image/") and isinstance(data, str) and data else None


def batch_images(parts: Iterable[dict[str, Any]]) -> list[tuple[str, str]]:
    """Die Bilder in den Teilen einer Antwort von generateContent: Teile mit inlineData (auch inline_data), ohne
    Denk-Teile."""
    found = (_image_of(p.get("inlineData") or p.get("inline_data")) for p in parts if not p.get("thought"))
    return [image for image in found if image]


def _step_contents(step: dict[str, Any]) -> Iterable[dict[str, Any]]:
    """Die Inhalte eines Schritts, in denen ein Bild stehen kann: bei model_output der Antwortinhalt (dort kommen die
    Bilder am echten Dienst, Issue #131), bei code_execution_result das Ergebnis, falls es eine Liste von Inhalten ist
    (defensiv nach SDK-Schema; am echten Dienst ist result dort ein Text bzw. leer). Der Schritt user_input zählt nicht,
    er gibt nur die Eingabe wieder."""
    kind = step.get("type")
    if kind == "model_output":
        return step.get("content") or ()
    result = step.get("result")
    return result if kind == "code_execution_result" and isinstance(result, list) else ()


def interaction_images(steps: Iterable[dict[str, Any]]) -> list[tuple[str, str]]:
    """Die Bilder in den Schritten einer Interaktion: Inhalte vom Typ image in model_output (am echten Dienst der
    übliche Ort, Issue #131) sowie defensiv in einer Inhaltsliste von code_execution_result."""
    found = (_image_of(c) for s in steps for c in _step_contents(s) if c.get("type") == "image")
    return [image for image in found if image]


def _failed(file_id: str, reason: str) -> RowFile:
    """Ein RowFile für ein Bild, das sich nicht sichern ließ: statt name, path und size steht der Grund da."""
    return {"id": file_id, "error": reason}


def _save_image(entry_name: str, row_key: str, n: int, mime: str, encoded: str) -> RowFile:
    """Ein Bild sichern. Ein Bild, das schon gesichert ist (gleicher Inhalt), fasst der Aufruf nicht an: Ein erneuter
    Abruf der Ergebnisse schriebe sonst jede Datei noch einmal. Scheitert es (kein gültiges Base64, Platte voll), kommt
    ein RowFile mit dem Grund zurück und eine Warnung ins Protokoll, nie die Daten: Die Antwort ist mehr wert als ein
    Abbruch des ganzen Abrufs, und der nächste Abruf versucht es wieder."""
    try:
        data = base64.b64decode(encoded, validate=True)
    except ValueError:  # binascii.Error ist ein ValueError
        log.warning("Gemini: Ein Bild von %s (%s) ist kein gültiges Base64 und wurde nicht gesichert.", entry_name,
                    row_key)
        return _failed(hashlib.sha256(encoded.encode()).hexdigest()[:HASH_LENGTH],
                       "Die Bilddaten in der Antwort sind kein gültiges Base64.")
    file_id = hashlib.sha256(data).hexdigest()[:HASH_LENGTH]
    if saved := saved_artifact(entry_name, row_key, file_id):
        return saved
    try:
        return save_artifact(entry_name, row_key, file_id, f"bild-{n}.{IMAGE_EXTENSIONS.get(mime, 'img')}", data)
    except OSError as e:
        log.warning("Gemini: Das Bild %s von %s (%s) ließ sich nicht sichern: %s", file_id, entry_name, row_key,
                    error_text(e))
        return _failed(file_id, error_text(e))


def save_images(entry_name: str, row_key: str, images: list[tuple[str, str]]) -> list[RowFile]:
    """Die Bilder einer Zeile sichern und als RowFile liefern, in der Reihenfolge der Antwort (Namen bild-1.png,
    bild-2.png …, gezählt über alle Bilder der Zeile). Dasselbe Bild mehrfach in einer Antwort zählt einmal (am echten
    Dienst liefert Gemini z. B. bei savefig() und show() dasselbe Bild doppelt, Issue #131)."""
    files: dict[str, RowFile] = {}
    for n, (mime, encoded) in enumerate(images, 1):
        saved = _save_image(entry_name, row_key, n, mime, encoded)
        files.setdefault(saved["id"], saved)
    return list(files.values())
