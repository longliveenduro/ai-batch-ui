"""Dateien als Eingabe (Issue #16): Welche Typen die App annimmt und mit welchem MIME-Typ jede Datei zum Anbieter geht.
Kein Streamlit-Aufruf und kein SDK in diesem Modul.

Der Typ einer Datei folgt aus ihrer Endung (FILE_TYPES), nicht aus dem, was der Browser meldet: Das ist auf jedem Rechner
gleich und ohne Zufall prüfbar. Die Art der Datei (document, image, audio, video) entscheidet, als welcher Teil sie in der
Anfrage steht. Textdateien (TEXT_EXTENSIONS) sind Dokumente mit dem MIME-Typ text/plain.

Welche Arten und Endungen ein Anbieter annimmt, steht nicht hier, sondern in dessen Beschreibung (providers.PROVIDERS,
Felder kinds und excluded, Issue #86), und die Prüfung dazu (check_files(), types_overview()) liegt in providers.py: Sie
braucht die Angaben aller Anbieter, und dieses Modul steht in der Modulliste unter providers.py.
"""
from pathlib import PurePath

PDF_MIME = "application/pdf"
TEXT_EXTENSIONS = (".txt", ".text", ".md", ".markdown", ".rst", ".log", ".json", ".html", ".htm", ".xml", ".css", ".js",
                   ".py", ".sql", ".c", ".cpp", ".h", ".tsv", ".srt", ".vtt")
# Endung -> (Art, MIME-Typ). Die Dokumente und Bilder nehmen alle Anbieter an (Claude ohne Word, PowerPoint und Excel,
# siehe OFFICE_EXTENSIONS), Audio und Video nur Gemini (Feld kinds der Anbieter). Die MIME-Typen sind die, die Googles
# Files API und das SDK der Interactions API nennen.
FILE_TYPES = {
    ".pdf": ("document", PDF_MIME),
    ".docx": ("document", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    ".doc": ("document", "application/msword"),
    ".odt": ("document", "application/vnd.oasis.opendocument.text"),
    ".pptx": ("document", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
    ".ppt": ("document", "application/vnd.ms-powerpoint"),
    ".xlsx": ("document", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ".xls": ("document", "application/vnd.ms-excel"),
    ".csv": ("document", "text/csv"),
    **{ext: ("document", "text/plain") for ext in TEXT_EXTENSIONS},
    ".png": ("image", "image/png"),
    ".jpg": ("image", "image/jpeg"),
    ".jpeg": ("image", "image/jpeg"),
    ".webp": ("image", "image/webp"),
    ".mp3": ("audio", "audio/mp3"),
    ".wav": ("audio", "audio/wav"),
    ".m4a": ("audio", "audio/m4a"),
    ".aac": ("audio", "audio/aac"),
    ".ogg": ("audio", "audio/ogg"),
    ".flac": ("audio", "audio/flac"),
    ".aiff": ("audio", "audio/aiff"),
    ".mp4": ("video", "video/mp4"),
    ".mov": ("video", "video/mov"),
    ".avi": ("video", "video/avi"),
    ".webm": ("video", "video/webm"),
    ".wmv": ("video", "video/wmv"),
    ".mpeg": ("video", "video/mpeg"),
    ".mpg": ("video", "video/mpeg"),
    ".3gp": ("video", "video/3gpp"),
}
# Endungen, die Claude nicht annimmt, obwohl es die Art kennt (Feld excluded von Claude in providers.PROVIDERS). Als
# document-Block liest Claude nur PDF und Text (auch CSV, das als text/plain hochgeht). Für Word, PowerPoint, Excel und
# OpenDocument-Text nennt Anthropic den Umweg über PDF oder Text.
OFFICE_EXTENSIONS = (".docx", ".doc", ".odt", ".pptx", ".ppt", ".xlsx", ".xls")
KIND_LABELS = {"document": "Dokumente", "image": "Bilder", "audio": "Audio", "video": "Video"}


def file_info(name):
    """(Art, MIME-Typ) einer Datei nach ihrer Endung, Groß- und Kleinschreibung egal. ValueError, wenn die App den Typ
    nicht kennt (auch ohne Endung)."""
    ext = PurePath(name).suffix.lower()
    if ext in FILE_TYPES:
        return FILE_TYPES[ext]
    if not ext:
        raise ValueError(f"„{name}“: Ohne Endung lässt sich der Dateityp nicht erkennen.")
    raise ValueError(f"„{name}“: Der Dateityp {ext} wird nicht unterstützt.")


def mime_kind(mime):
    """Art zu einem MIME-Typ: image, audio und video nach dem Anfang des Typs, alles andere ist ein document. Die Namen
    der Arten sind zugleich die Inhaltstypen der Interactions API."""
    major = (mime or "").split("/", 1)[0]
    return major if major in ("image", "audio", "video") else "document"


def file_mime(f):
    """MIME-Typ einer hochgeladenen Datei der Gemini Files API, so wie die API ihn führt. Fehlt er, gilt PDF: Bis Issue
    #16 war jede Datei eines."""
    return getattr(f, "mime_type", None) or PDF_MIME
