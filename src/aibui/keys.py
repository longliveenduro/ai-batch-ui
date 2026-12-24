"""Die Schlüssel im Session State und der Widgets (Issue #66): feste als Konstanten, zusammengesetzte als Funktionen.
Außerhalb dieses Moduls steht im Quelltext kein Schlüssel als Text, ein Test hält es fest (tests/test_keys.py). Ein
Tippfehler in einem Text wäre kein Fehler, sondern ein neuer, leerer Schlüssel. Ein Tippfehler in einem Namen meldet
dagegen pyright, und beim Aufruf wirft er einen AttributeError. Der Name einer Konstanten ist ihr Schlüssel in
Großbuchstaben (sel: SEL). Das Modul braucht kein anderes
Modul und kein Streamlit."""

# ---------- feste Schlüssel ----------
# Tabs, Anbieter und die Felder des Formulars „Neue Anfrage“, die allen Anbietern gemeinsam gehören
VIEW = "view"
PROVIDER = "provider"
MODE = "mode"
SYSTEM = "system"
RAW = "raw"

# Namen der Einträge (Seitenleiste)
AUTO_NAME = "auto_name"
NAME_MODEL = "name_model"
NAME_THINK = "name_think"

# Felder eines Anbieters: Die Beschreibung des Anbieters nennt sie, daraus entsteht FORM_KEYS (forms.py)
MODEL_GEMINI = "model_gemini"
THINK = "think"
MAX_BATCH = "max_batch"
MAX_BG = "max_bg"
MODEL_OPENAI = "model_openai"
EFFORT = "effort"
MAX_OPENAI = "max_openai"
MAX_OPENAI_BG = "max_openai_bg"
MODEL_CLAUDE = "model_claude"
EFFORT_CLAUDE = "effort_claude"
MAX_CLAUDE = "max_claude"
CACHE_CLAUDE = "cache_claude"
CODE_CLAUDE = "code_claude"
CODE_GEMINI = "code_gemini"
CODE_OPENAI = "code_openai"

# Tab „Jobs und Ergebnisse“
JOBS_SEARCH = "jobs_search"
SEL = "sel"

# Was ein Lauf dem nächsten hinterlässt
STARTING = "starting"  # Klick auf „starten“ (Issue #76): Der nächste Lauf sperrt die Tabs und führt den Start aus
DRIVE_PDFS = "drive_pdfs"
REUSED_NOTE = "reused_note"
NAME_NOTE = "name_note"


# ---------- zusammengesetzte Schlüssel ----------
# Stand und Abruffehler eines Eintrags (Session State, kein Widget). Nach dem Anfang folgt der Name des Eintrags
# beim Anbieter
def result_key(name: str) -> str:
    return f"res:{name}"


def error_key(name: str) -> str:
    return f"err:{name}"


def error_count_key(name: str) -> str:
    return f"errn:{name}"


# Widgets eines Eintrags im Jobs-Tab
def detail_key(name: str) -> str:
    return f"detail:{name}"


def check_key(name: str) -> str:
    return f"chk:{name}"


def cancel_key(name: str) -> str:
    return f"cx:{name}"


def download_key(name: str) -> str:
    return f"dl:{name}"


def reuse_key(name: str) -> str:
    return f"reuse:{name}"


def delete_key(name: str) -> str:
    return f"del:{name}"


def title_key(name: str) -> str:
    return f"title:{name}"


def description_key(name: str) -> str:
    return f"descr:{name}"


def save_key(name: str) -> str:
    return f"save:{name}"


def generate_key(name: str) -> str:
    return f"gen:{name}"


# Widgets einer Ergebniszeile: Nach dem Namen des Eintrags folgt der Schlüssel der Zeile (row_key, z. B. prompt-1)
def prompt_key(name: str, row_key: str) -> str:
    return f"prompt:{name}:{row_key}"


def copy_key(name: str, row_key: str) -> str:
    return f"copy:{name}:{row_key}"


def history_key(name: str, row_key: str) -> str:
    return f"hist:{name}:{row_key}"


def talk_key(name: str, row_key: str) -> str:
    return f"talk:{name}:{row_key}"


def file_key(name: str, row_key: str, n: int) -> str:
    """Knopf zum Herunterladen der n-ten erzeugten Datei einer Zeile (Issue #43)."""
    return f"file:{name}:{row_key}:{n}"


def box_key(name: str, row_key: str) -> str:
    """Aufklappfeld einer Zeile mit einem erzeugten Bild: Es meldet sein Auf- und Zuklappen (Issue #132)."""
    return f"box:{name}:{row_key}"


# Namensfeld je Art des Eintrags (label_kind eines Anbieters, bei Gemini auch mit dem Hintergrund-Modus)
def label_key(kind: str) -> str:
    return f"label_{kind}"
