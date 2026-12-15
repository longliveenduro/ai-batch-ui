# 6. Konfiguration

Teil der Dokumentation von AI Batch UI, Übersicht in der [README](../README.md#inhalt).

## 6.1 API-Key und Modell

- Seitenleiste „Gemini API-Key“, „OpenAI API-Key“ und „Claude API-Key“ (Passwortfelder) oder die Umgebungsvariablen `GEMINI_API_KEY`, `OPENAI_API_KEY` und `ANTHROPIC_API_KEY` (werden als Vorbelegung genutzt). Die Keys werden nicht gespeichert. Gebraucht wird der Key des gewählten Anbieters, dazu die der anderen Anbieter, wenn man deren Verlaufseinträge abfragen will.
- Seitenleiste „Anbieter für neue Anfragen“: `Gemini` (Voreinstellung), `OpenAI` oder `Claude`.
- Seitenleiste „Modell“ (Issue #11), je Anbieter ein eigenes Feld als Combobox (`st.selectbox` mit `accept_new_options=True` und `required=True`, gezeichnet von `model_field()` in `views.py`). Die Liste kommt aus der Modelltabelle `MODELS` (`src/aibui/models.py`, Issue #64; `model_choices()` in `pricing.py`): die aktuellen Modelle des Anbieters, höchstens `MAX_MODELS`, dazu die Modelle aus `conf/prices.toml` (Abschnitt 6.6, die Grenze gilt nur für `MODELS`), das teuerste zuerst. Sortiert wird nach dem Ausgabepreis am heutigen Tag, bei gleichem Preis gilt die Reihenfolge der Tabelle. Weil sich Preise ändern, ändert sich auch die Reihenfolge: Bei Gemini 4 ist bis 30.11.2026 Neon das teuerste Modell und steht vorn, ab 01.12.2026 sind es Carbon und Argon (Gleichstand, Carbon steht in der Tabelle zuerst). Bei OpenAI steht das ältere `gpt-6-astra` (10/50 USD) vor dem neueren `gpt-6.2-astra` (8/40 USD), weil es mehr kostet: Die Reihenfolge folgt dem Preis, nicht dem Alter und nicht der Qualität. **Vorausgewählt ist deshalb nicht der erste Eintrag, sondern das beste Modell des Anbieters** (Issue #45): `default_model()` liest es aus dem Kennzeichen `best` in `MODELS` (`gemini-4-carbon`, `gpt-6.2-astra`, `claude-fable-5-2`). Die Voreinstellung hängt weder vom Preis noch vom Tag ab. Eine laufende Sitzung behält ihre Wahl, nur eine neue Sitzung nimmt die Voreinstellung. Nennt die Tabelle für den Anbieter kein bestes Modell, gilt der erste Eintrag der Liste. Ein Modell aus `conf/prices.toml` ändert die Voreinstellung nicht, auch wenn es das teuerste ist. Ein anderer Name lässt sich eintippen. Gemini: Die App ist auf die Gemini-4-Modelle zugeschnitten (Batch-Limit, `thinking_level`-Werte, Caching-Annahmen), ein anderes Modell ist möglich, aber nicht erprobt. OpenAI: Jedes Modell mit Responses API, Batch API und Dateieingabe (bei Bildern: Bildeingabe) geht (Namen laut OpenAI-Doku und Preisseite, Stand 21.11.2026). Claude: Jedes aktuelle Modell mit Message Batches API und Dateieingabe über die Files API geht (Namen laut Anthropic-Doku, Stand 18.11.2026). Für die Denktiefe muss das Modell `effort` kennen. Die Stufen im Feld „Denktiefe“ folgen dem gewählten Modell (Abschnitt 6.7).
- Optional die Umgebungsvariable `AI_BATCH_UI_HOME`: Ordner, unter dem `conf/` und `data/` liegen. Voreinstellung ist der Projektordner (der Ordner über `src/`), unabhängig vom Arbeitsordner. Nützlich für getrennte Datenbestände und für Tests. Bis Issue #18 hieß die Variable `GEMINI_UI_HOME`, der alte Name wird nicht mehr gelesen.

## 6.2 Konstanten im Code (`src/aibui/config.py`)

| Konstante | Wert | Bedeutung |
|---|---|---|
| `PROVIDER_GEMINI`, `PROVIDER_OPENAI`, `PROVIDER_CLAUDE` | „Gemini“, „OpenAI“, „Claude“ | Anbieter. Alle stehen im Pflichtfeld `provider` der Verlaufseinträge |
| `BASE` | Projektordner: Ordner über `src/` (liegt das Paket `aibui` in keinem Ordner namens `src`, der Ordner mit dem Paket), oder `AI_BATCH_UI_HOME` | Wurzel für `conf/` und `data/` (`_base_dir()`) |
| `CONF_DIR` | `BASE/conf` | Zugangsdaten, geheim |
| `DATA_DIR` | `BASE/data` | erzeugte Daten |
| `CREDENTIALS_FILE`, `TOKEN_FILE` | `conf/credentials.json`, `conf/token.json` | Drive-OAuth-Client und Drive-Login |
| `PRICES_FILE` | `conf/prices.toml` | eigene Preise, optional (Issue #39, Abschnitt 6.6) |
| `HISTORY` | `data/batch_jobs.json` | Verlauf und Ergebnisse |
| `FILES_DB` | `data/pdf_files.json` | Datei-Hash → Datei in der Gemini Files API (der Dateiname stammt aus der Zeit, als nur PDFs möglich waren) |
| `OPENAI_FILES_DB` | `data/openai_files.json` | Datei-Hash → Datei in der OpenAI Files API |
| `CLAUDE_FILES_DB` | `data/claude_files.json` | Datei-Hash → Datei in der Files API von Anthropic |
| `LOG_DIR`, `LOG_FILE` | `data/logs`, `data/logs/ai-batch-ui.log` | Protokoll der App (Issue #52, Abschnitt 7) |
| `SCOPES` | `drive.readonly` | Drive-Berechtigung (nur lesen) |
| `POLL_SECONDS` | `10` | Abstand der automatischen Prüfung |
| `MIN_OUT` | `256` | kleinster Wert im Feld „Max. Ausgabe-Token“ (alle Anbieter), auch beim Übernehmen eines Eintrags |
| `BATCH_MAX_OUT` | `32768` | Batch-Limit für Ausgabe-Token |
| `BG_MAX_OUT` | `1_048_576` | Obergrenze im Hintergrund-Modus (Long Decode auf Googles Servern, minus Eingabe) |
| `BG_DEFAULT_OUT` | `262_144` | Voreinstellung im Hintergrund-Modus (Empfehlung der Google-Doku für schwere Aufgaben) |
| `BG_RUNNING` | `in_progress`, `queued` | Status einer Hintergrund-Interaktion, solange sie läuft (jeder andere gilt als Ende) |
| `MAX_POLL_ERRORS` | `3` | So viele Abruffehler in Folge stoppen die automatische Prüfung |
| `GEMINI_TIMEOUT_MS` | `120_000` | Zeitlimit je HTTP-Anfrage an Gemini in Millisekunden (Issue #52). Das SDK hat von sich aus keines: Antwortet der Server nicht, wartet die App ewig. Es gilt für jeden Aufruf des Gemini-Clients (`gemini_client()` in `gemini.py`, gebaut von `make_client()`), also Hochladen, Batch anlegen und abfragen, Ergebnisse laden und Hintergrund-Läufe, und zwar je Phase (Verbinden, Senden, Warten auf die Antwort), nicht für den ganzen Vorgang. Beim Verbinden gilt es je Adresse des Servers (siehe `IPV4_FIRST_HOSTS`) |
| `IPV4_FIRST_HOSTS` | `(".googleapis.com", ".openai.com", ".anthropic.com")` | Server, zu denen die App IPv4 vor IPv6 versucht (Issue #52, `src/aibui/network.py`). Eine Endung mit Punkt, damit „evilgoogleapis.com“ nicht dazugehört. Eine leere Liste `()` schaltet es ab |
| `FILE_PROCESSING_SECONDS`, `FILE_POLL_SECONDS` | `600`, `2` | So lange wartet `upload_file()` nach dem Hochladen darauf, dass Gemini die Datei verarbeitet hat (Status „PROCESSING“), und in diesem Abstand fragt es nach. Danach bricht es mit einer Meldung ab (Issue #52). Die Zeit vor dem Verarbeiten, das Hochladen selbst, zählt nicht dazu |
| `LOG_MAX_BYTES`, `LOG_BACKUPS` | `1_000_000`, `3` | Ab dieser Größe beginnt eine neue Protokolldatei, die alte heißt dann `ai-batch-ui.log.1`. So viele ältere Dateien bleiben (`.1` bis `.3`), noch ältere werden gelöscht |
| `LOG_LEVEL` | „INFO“ | Ab dieser Stufe nimmt das Protokoll Meldungen auf: DEBUG, INFO, WARNING oder ERROR |
| `TABS` | „Neue Anfrage“, „Jobs und Ergebnisse“ | Tab-Namen (auch Schlüsselwerte für `view`) |
| `MODE_BATCH`, `MODE_BG` | Radio-Texte | Werte des Modus-Schalters |
| `OPENAI_ENDPOINT` | `/v1/responses` | Endpunkt der OpenAI Batch API (JSONL-Zeile und `batches.create`) |
| `OPENAI_MAX_OUT` | `128_000` | Obergrenze für Ausgabe-Token bei OpenAI, je Modell kann sie niedriger sein |
| `OPENAI_FILE_TTL` | 3 Tage | Ablauf hochgeladener Dateien bei OpenAI (erlaubt sind 1 Stunde bis 30 Tage) |
| `CLAUDE_MAX_OUT` | `128_000` | Obergrenze für Ausgabe-Token bei Claude, je Modell kann sie niedriger sein |
| `CLAUDE_FILE_TTL` | 3 Tage | Ablauf hochgeladener Dateien bei Anthropic (erlaubt sind 1 Stunde bis 90 Tage) |
| `CLAUDE_FILE_MIN_LEFT` | 26 Stunden | So lange muss eine gemerkte Datei noch leben, damit die App sie wiederverwendet: Ein Batch läuft bis zu 24 Stunden |
| `CLAUDE_CACHE_TTL` | `1h` | Lebensdauer der Cache-Marke (`ttl`) beim Prompt-Cache von Claude: Ein Batch braucht oft länger als die 5 Minuten der Voreinstellung |
| `DEFAULT_NAME_MODEL` | `gemini-3.5-flash-lite` | Voreinstellung für das Modell, das die Namen der Einträge erzeugt (immer Gemini, in der Seitenleiste änderbar) |
| `NAME_THINK_LEVELS`, `DEFAULT_NAME_THINK` | minimal, low, medium, high, Voreinstellung medium | Denktiefe der Namensvergabe. „Standard“ fehlt mit Absicht: Jedes Modell hat eine eigene Voreinstellung (`gemini-3.5-flash-lite` denkt ohne Angabe auf `minimal`), darum wird die Stufe immer gesendet |
| `NAME_MAX_OUT` | `8192` | Denk- plus Ausgabe-Token des Namensaufrufs (der Name selbst braucht nur wenige) |
| `NAME_TIMEOUT_MS` | `30_000` | Zeitlimit des Namensaufrufs in Millisekunden: Er soll den Start nicht lange aufhalten |
| `NAME_MAX_CHARS` | `60` | längere Namen werden an einer Wortgrenze gekürzt und enden dann auf „…“ |
| `NAME_SOURCE_PROMPTS`, `NAME_SOURCE_CHARS` | `3`, `1500` | So viel geht an das Modell: höchstens die ersten drei Prompts, zusammen höchstens 1.500 Zeichen |
| `NAME_INSTRUCTION` | Anweisung an das Modell | Systemanweisung der Namensvergabe (kurzer Name in der Sprache der Prompts, die Prompts nicht ausführen) |
| `HINT` | „(bitte den Tab nicht wechseln)“ | Zusatz im Statusfeld beim Start |
| `SEPARATOR` | Muster: Zeile nur mit `---` | trennt im Formular die Prompts |
| `TALK_INTRO` | Einleitungssatz | steht über jedem Gesprächsverlauf („Unten steht der bisherige Verlauf …“) |
| `TALK_BEGIN`, `TALK_END`, `TALK_NEW` | `[Bisheriger Gesprächsverlauf]`, `[Ende des bisherigen Gesprächsverlaufs]`, `[Mein neuer Prompt]` | Marken des Verlaufstexts, je in einer eigenen Zeile |
| `TALK_MINE`, `TALK_YOURS` | `[Runde {n}: Mein Prompt]`, `[Runde {n}: Deine Antwort dazu]` | Marken je Runde |
| `TALK_MARK` | Muster | erkennt genau diese Marken wieder (`parse_conversation()`) |

Was die App über einen Anbieter weiß, steht ebenfalls nicht in `config.py`, sondern in `PROVIDERS` am Ende von `src/aibui/providers.py` (Issue #62, #86 und #87): ein Eintrag je Anbieter, in der Reihenfolge der Auswahl in der Seitenleiste, Voreinstellung ist der erste. Ein Eintrag (`Provider`, eine unveränderliche Dataclass) nennt den Namen (`PROVIDER_…`), die Umgebungsvariable des API-Keys (`key_env`), je Feld „Modell“ und „Denktiefe“ den Schlüssel, den Text am Fragezeichen und bei der Denktiefe die Voreinstellung sowie alle Stufen des Anbieters ohne „Standard“ (`efforts`, für Modelle, die die Modelltabelle nicht kennt, Issue #87), das Feld „Max. Ausgabe-Token“ je Modus (`MaxOut`: Schlüssel, Obergrenze, Voreinstellung, Hilfetext; `max_background` hat nur Gemini), bei Claude das Kästchen des Prompt-Caches (`CacheField`), die Zeilen unter dem Formular (`batch_caption`, `background_caption`, `batch_window`, `files_hint`), die Art des Eintrags im Jobs-Tab (`batch_label`) und die Zusätze für die Tooltips der Kosten-Infobox und der geschätzten Kosten (`costs_help`, `costs_note`, bei einem Anbieter mit Hintergrund-Modus auch `comparison_note`, Issue #87). Dazu die Arten von Dateien, die er annimmt (`kinds`), bei Claude die Endungen, die er trotz passender Art ablehnt, samt Rest der Meldung (`excluded`, `ExcludedFiles`), die Art des Eintrags im Standardnamen (`label_kind`: `gemini`, `openai`, `claude`), die Endzustände seines Batches (`done`, bei Gemini die des Batches und des Hintergrund-Modus), ob er die Namen der Einträge erzeugt (`creates_names`, genau ein Anbieter, heute Gemini) und seine Funktionen: `make_client`, `upload_file`, `start`, `fetch`, `cancel`, der Zeilenleser `parse_line` und optional `cache_writes` (bei Claude `claude_cache_writes()`, Issue #87). Das Hauptskript, `fill_form()`, `check_files()`, `run_start()`, `refresh()`, `cancel_batch()`, `efforts`, `pricing` und `costs` lesen den Eintrag, statt den Anbieter zu vergleichen. `FORM_KEYS` (`src/aibui/forms.py`) sind die Schlüssel der Formularfelder, deren Werte vor jedem Lauf neu zugewiesen werden, damit sie einen Anbieterwechsel überstehen (siehe „Streamlit-Besonderheiten“ in Abschnitt 8): die gemeinsamen (`COMMON_FORM_KEYS`) und die aus den Einträgen abgeleiteten (`Provider.form_keys()`). Ein Test prüft, dass kein Eintrag ein Feld offen lässt.

Die **Schlüssel** im Session State und der Widgets stehen ebenfalls nicht in `config.py`, sondern als Konstanten und Funktionen in `src/aibui/keys.py` (Issue #66, Tabelle in Abschnitt 8). Die Beschreibung des Anbieters nennt die Schlüssel ihrer Felder mit diesen Konstanten.

Die **Preise** der Kosten-Infobox (Issue #12), die **Liste der Modelle** im Feld „Modell“ (Issue #11), das **beste Modell** je Anbieter (Issue #45) und die **Denktiefen** je Modell (Issue #10) stehen nicht in `config.py`, sondern in einer Tabelle: `MODELS` in `src/aibui/models.py` (Issue #64), ein Eintrag je Modell. Ein Eintrag (`Model`, eine unveränderliche Dataclass) nennt den Anbieter, den Namen, die Standardpreise in USD je 1 Mio. Token (`prices`: Preisstände `Period` mit dem Tag, ab dem ein Preis gilt, und Preisstufen `Tier` nach der Länge des Prompts), die Stufen der Denktiefe (`efforts`, Abschnitt 6.7) und das Kennzeichen `best` (das qualitativ beste Modell des Anbieters, die Voreinstellung im Feld „Modell“: Genau ein Modell je Anbieter trägt es, ein Test prüft es). Dazu stehen in `models.py` `MAX_MODELS` (`5`: So viele Modelle hat die Tabelle je Anbieter höchstens, ein Test prüft es), `PRICES_AS_OF` (Stand der Preise, steht unter der Infobox) und `EFFORTS_AS_OF` (Stand der Denktiefen). In `src/aibui/pricing.py` bleibt `BATCH_FACTOR` (`0.5`: Der Batch kostet bei allen drei Anbietern die Hälfte), in `src/aibui/claude_batch.py` steht `CLAUDE_CACHE_WRITE` (`1.25` bei fünf Minuten, `2` bei einer Stunde Lebensdauer: so viel mal den Eingabepreis kostet bei Claude das Schreiben in den Cache, Issue #39 und #87. Ein Test prüft, dass `CLAUDE_CACHE_TTL` dort steht). Welches Modell im Feld „Modell“ vorausgewählt ist, sagt `best`, nicht der Preis: Die Liste folgt dem Preis, die Voreinstellung der Qualität. Das beste Modell nennt keine API, es folgt den Selbstauskünften der Anbieter (Abschnitte 11 und 12). Eigene Preise ohne Änderung am Code: Abschnitt 6.6. Änderungen an der eingebauten Tabelle: Abschnitt 9.2.

Die Voreinstellungen der Formularfelder stehen in der Beschreibung des Anbieters (`PROVIDERS`, siehe unten): Bei Gemini die Denktiefe `high`, die Ausgabe-Token im Batch 32.768 und im Hintergrund `BG_DEFAULT_OUT`. Bei OpenAI die Denktiefe „Standard“ und Ausgabe-Token 32.768. Bei Claude die Denktiefe „Standard“, Ausgabe-Token 32.768 und der Cache-Schalter aus. Wiederholungen bei vorübergehenden Fehlern: `create_interaction()` (Hintergrund) versucht es bis zu dreimal, Pause 10 s und 20 s, nur bei 429: Nach einem 5xx könnte die Interaktion schon angelegt sein, und ein zweiter Aufruf würde sie doppelt berechnen. Das SDK wiederholt 5xx selbst, kurz und höchstens zweimal.

## 6.3 Streamlit-Konfiguration (optional, `.streamlit/config.toml`)

```toml
[server]
fileWatcherType = "none"   # vermeidet „inotify watch limit reached“ unter Linux, Änderungen am Code laden dann nicht automatisch
maxUploadSize = 500        # MB pro hochgeladener Datei (Standard 200)
```

Streamlit liest diese Datei aus `.streamlit/` im **Arbeitsordner**, in dem `streamlit run` gestartet wird, nicht aus `conf/`. Am besten startet man die App im Projektordner (dann passt auch der Pfad `src/ai_batch_ui.py`).

## 6.4 Google Drive einrichten (optional)

Nur nötig für „PDFs aus Google Drive hinzufügen“. Der Datei-Upload funktioniert ohne.

1. [Google Cloud Console](https://console.cloud.google.com) mit dem Konto öffnen, auf dessen Drive zugegriffen werden soll. Neues Projekt anlegen (die Drive API ist kostenlos, ein Rechnungskonto sollte dafür in der Regel nicht nötig sein).
2. **Drive API aktivieren**: `https://console.cloud.google.com/flows/enableapi?apiid=drive.googleapis.com`, Projekt wählen, aktivieren.
3. **Google Auth Platform** (Menü) → „Get started“: App-Name, Support-E-Mail, Zielgruppe „External“ (mit Workspace-Konto „Internal“), Kontakt-E-Mail, Richtlinie akzeptieren.
4. Nur bei „External“: unter „Audience“ die eigene Google-Adresse als **Test user** eintragen (sonst „Zugriff blockiert“).
5. Unter „Data Access“ den Scope `https://www.googleapis.com/auth/drive.readonly` hinzufügen.
6. Unter „Clients“ → „Create client“ → Anwendungstyp **Desktop-App** → JSON herunterladen und als `conf/credentials.json` ablegen (der Ordner `conf/` liegt im Projektordner neben `src/` und wird beim Start angelegt).
7. In der App „Meine PDFs aus Drive laden“. Beim ersten Zugriff öffnet sich der Browser zur Freigabe (Warnung „Google hat diese App nicht überprüft“ über „Erweitert“ bestätigen). Danach liegt `conf/token.json` vor.

Hinweise:

- Im Status „Testing“ (Zielgruppe „External“) läuft die Freigabe nach **7 Tagen** ab. Die App öffnet dann selbstständig erneut den Browser zur Anmeldung (`drive_service()` fängt `RefreshError`). Dauerhaft vermeidet das „Publish app“ unter „Audience“ (Status „In production“, Warnung bleibt) oder ein Workspace-Konto mit „Internal“.
- Ohne `conf/credentials.json` meldet die App einen klaren Fehler samt Zielordner. `conf/token.json` zu löschen erzwingt eine neue Anmeldung.
- Menünamen der Konsole können je nach Sprache und Version abweichen. Maßgeblich ist der Drive-Python-Quickstart (Abschnitt 12).

## 6.5 Abhängigkeiten

| Paket | Mindestversion | Wofür |
|---|---|---|
| `streamlit` | 1.67.0 | Oberfläche. `st.tabs` kennt mit `key` und `on_change` den aktiven Tab (`.open`), und `AppTest` unterstützt Datei-Uploads. Ältere Versionen werden nicht unterstützt. |
| `google-genai` | 3.3.0 | Gemini-SDK (Files API, Batch-API, Interactions API für den Hintergrund-Modus). Ältere Versionen werden nicht unterstützt. |
| `openai` | 3.51.0 | OpenAI-SDK (Files API, Batch API). `files.create` kennt den Parameter `expires_after`, mit dem die App hochgeladene Dateien ablaufen lässt. Wird erst bei OpenAI-Nutzung importiert: Ohne das Paket läuft Gemini weiter, und die App meldet bei OpenAI, was fehlt. Ältere Versionen werden nicht unterstützt. |
| `anthropic` | 2.10.0 | Anthropic-SDK (Files API, Message Batches API). `files.upload` kennt den Parameter `expires_in_seconds`, mit dem die App hochgeladene Dateien ablaufen lässt, und `Usage` führt `output_tokens_details.thinking_tokens`. Wird erst bei Claude-Nutzung importiert: Ohne das Paket läuft Gemini weiter, und die App meldet bei Claude, was fehlt. Ältere Versionen werden nicht unterstützt. |
| `markdown-it-py` | 3.0.0 | Markdown-Parser nach CommonMark für den Kopierknopf (Issue #35): `plain_text()` in `src/aibui/plaintext.py` liest damit die Antworten so wie Streamlit und wandelt sie in Klartext um. Reines Python (hängt nur von `mdurl` ab), wird beim Start der App importiert. Ältere Versionen werden nicht unterstützt. |
| `google-api-python-client`, `google-auth-oauthlib` | beliebig | Drive-Zugriff (werden erst bei Drive-Nutzung importiert) |
| `pytest` | 8 | nur für die Tests (`requirements-dev.txt`) |
| `pyyaml` | 6 | nur für die Tests (`requirements-dev.txt`), prüft die Workflow-Datei |
| `radon` | 6 | nur für die Tests (`requirements-dev.txt`), misst zyklomatische Komplexität und Wartbarkeitsindex |
| `pyright` | 1.1.414 | nur für die Tests (`requirements-dev.txt`), prüft die Typen von Einträgen und Zeilen (Abschnitt 9.1, Regel 14). Das pip-Paket ist ein Wrapper um das Node.js-Programm und lädt es beim ersten Aufruf nach, dafür braucht es Netzwerk. |
| `ruff` | 0.17.7 | nur für die Tests (`requirements-dev.txt`), prüft den Stil: Zeilenlänge, Reihenfolge der Importe und typische Fehler (Abschnitt 9.1, Regel 11) |

Die Mindestversionen (Python 3.12, Streamlit 1.67.0, google-genai 3.3.0, openai 3.51.0, anthropic 2.10.0, markdown-it-py 3.0.0) sind die Versionen, mit denen die Testsuite zuletzt vollständig lief (Abschnitt 12). Ältere Versionen werden nicht unterstützt, der Code enthält keine Ausweichzweige dafür. Beim Anheben der Mindestversionen `requirements.txt`, die Voraussetzungen in Abschnitt 3 und, bei Python, die Matrix des Workflows (Abschnitt 9.5) und `target-version` in `pyproject.toml` mitziehen. `tests/test_ci.py` meldet Abweichungen bei der Python-Version im Workflow und in `target-version`; die übrigen Angaben in der Doku werden von Hand abgeglichen.

## 6.6 Eigene Preise (`conf/prices.toml`, Issue #39)

Die Preise der Kosten-Infobox, der Auswahl im Feld „Modell“ und der geschätzten Kosten eines Laufs stehen in der Modelltabelle `MODELS` (`src/aibui/models.py`, Abschnitt 6.2). Wer andere Preise braucht (ein Anbieter hat sie geändert, ein Rabatt, ein neues Modell), muss den Code nicht anfassen: Die optionale Datei `conf/prices.toml` (`PRICES_FILE`) ändert Preise oder ergänzt Modelle. Es ist eine TOML-Datei mit einem Eintrag `[[price]]` je Preis. TOML erlaubt Kommentare und braucht kein Zusatzpaket (das Modul `tomllib` gehört zu Python 3.12). Die Datei kennt nur Preise: Denktiefen und das Kennzeichen „bestes Modell“ gibt sie nicht vor, sie bleiben in `MODELS`. Gelesen und geprüft wird die Datei in `src/aibui/pricefile.py` (`read_price_file()`, Issue #78), `current_prices()` in `pricing.py` legt das Ergebnis über die eingebaute Tabelle. Die Zahlen im Beispiel sind erfunden.

```toml
# conf/prices.toml: eigene Preise in USD je 1 Mio. Token im Standardtarif. Der Batch ergibt sich daraus (halber Preis).
# Ein Modell hier ersetzt alle eingebauten Preise dieses Modells, ein neuer Name ergänzt die Auswahl im Feld „Modell“.

[[price]]
provider = "Gemini"        # Gemini, OpenAI oder Claude
model = "gemini-4-neon"    # klein geschrieben, ohne Datumsstand
input = 3.5                # neue Eingabe-Token
output = 16                # Ausgabe, einschließlich Denk-Token
cache = 0.20               # Eingabe-Token aus dem Cache (ohne Cache-Rabatt: derselbe Wert wie input)

# Ein neues Modell mit einem Preiswechsel: Der Preisstand ohne from gilt von jeher, ein weiterer gilt ab dem Tag in from.
[[price]]
provider = "Claude"
model = "claude-sonnet-5-6"
input = 2
output = 10
cache = 0.10

[[price]]
provider = "Claude"
model = "claude-sonnet-5-6"
from = 2027-01-01
input = 3
output = 15
cache = 0.30

# Stufen nach der Länge des Prompts: up_to nennt die Obergrenze in Token, die letzte Stufe hat keine.
# Ein längerer Prompt zahlt den Preis der letzten Stufe für die ganze Anfrage.
[[price]]
provider = "OpenAI"
model = "gpt-6.3-astra"
up_to = 272_000
input = 8
output = 40
cache = 0.40

[[price]]
provider = "OpenAI"
model = "gpt-6.3-astra"
input = 16
output = 60
cache = 0.80
```

- **Schlüssel**: `provider`, `model`, `input`, `output` und `cache` sind Pflicht, `from` (ein Datum, auch als Text wie `"2027-01-01"`) und `up_to` (eine ganze Zahl über 0) sind optional. Preise sind Zahlen ab 0, kein Text und kein `true`. Der Anbieter heißt `Gemini`, `OpenAI` oder `Claude` (Groß- und Kleinschreibung egal), der Modellname wird klein geschrieben, ein Vorspann `models/` entfällt (wie bei `find_model()`).
- **Ersetzen, nicht ergänzen**: Steht ein eingebautes Modell in der Datei, gilt für dieses Modell nur noch, was dort steht. Wer eine Stufe oder einen eingebauten Preiswechsel behalten will, schreibt ihn mit hin. Modelle, die nicht in der Datei stehen, behalten ihre eingebauten Preise. Ersetzt werden nur die Preise: Die Denktiefen und das Kennzeichen „bestes Modell“ eines Modells ändert die Datei nie.
- **Neue Modelle** erscheinen zusammen mit den eingebauten in der Combobox „Modell“, nach Ausgabepreis sortiert (bei Gleichstand stehen die eingebauten vorn). `MAX_MODELS` gilt nur für `MODELS`, die Datei darf mehr Modelle nennen. Ein neues Modell mit dem höchsten Ausgabepreis steht damit vorn, ist aber nicht vorausgewählt: Die Voreinstellung bleibt das Modell mit dem Kennzeichen `best` (Issue #45), auch wenn die Datei dessen Preise ändert. Für ein neues Modell zeigt das Feld „Denktiefe“ alle Stufen des Anbieters (Abschnitt 6.7).
- **Preisstände und Stufen**: Einträge mit demselben Anbieter und Modell gehören zusammen. Der erste Preisstand hat kein `from`, und in jedem Preisstand hat genau eine Stufe kein `up_to` (die letzte). Die Reihenfolge in der Datei ist egal.
- **Ohne Neustart**: Die App liest die Datei bei jedem Neuzeichnen, ein geänderter Preis gilt beim nächsten Klick. Auch die Kosten fertiger Läufe ändern sich dann, denn sie werden jedes Mal neu berechnet (den Preisstand bestimmt der Starttag des Laufs, nicht der Tag der Änderung).
- **Fehler**: Die App stürzt wegen der Datei nie ab. Ein Fehler in einem Eintrag (fehlender oder unbekannter Schlüssel, Text statt Zahl, doppelter Eintrag, fehlende letzte Stufe) macht das betroffene Modell ungültig, für das dann die eingebauten Preise gelten, und eine Warnung in der Seitenleiste nennt Eintrag und Grund. Unbekannte Schlüssel zählen bewusst als Fehler: Ein Tippfehler wie `upto` ließe den Preis sonst stumm falsch gelten. Ist die Datei kein gültiges TOML, gelten alle eingebauten Preise.

## 6.7 Denktiefen je Modell (`MODELS` in `src/aibui/models.py`, Issue #10 und #64)

Welche Stufen der Denktiefe ein Modell kennt, hängt vom Modell ab: `gpt-6-astra` lehnt `none` ab, `gemini-4-neon` kennt `xhigh`, `gemini-4-carbon` nicht. Das Feld „Denktiefe“ (Abschnitt 4) zeigt darum die Stufen des gewählten Modells. Sie stehen fest im Feld `efforts` des Eintrags, den `MODELS` für das Modell hat (Stufen von der niedrigsten zur höchsten, ohne „Standard“), und werden gepflegt wie die Preise, im selben Eintrag: Preise und Stufen eines Modells stehen an einer Stelle, ein Test achtet auf Aufbau und Reihenfolge. `EFFORTS_AS_OF` (ebenfalls in `models.py`) nennt den Tag, an dem die Stufen mit den Modellseiten der Anbieter abgeglichen wurden (Quellen: Abschnitt 12, Rezept: Abschnitt 9.2). `src/aibui/efforts.py` liest sie nur.

| Anbieter | Modelle | Stufen (dazu immer „Standard“) |
|---|---|---|
| Gemini | `gemini-4-carbon`, `gemini-4-argon` | `low`, `medium`, `high` |
| Gemini | `gemini-4-neon`, `gemini-4-hydrogen` | `low`, `medium`, `high`, `xhigh` |
| OpenAI | `gpt-6-astra`, `gpt-6.2-astra`, `gpt-6.2-sol` | `low`, `medium`, `high`, `xhigh`, `max` |
| OpenAI | `gpt-6.1-terra`, `gpt-6-luna` | `none`, `low`, `medium`, `high`, `xhigh`, `max` |
| Claude | `claude-fable-5-2`, `claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5` | `low`, `medium`, `high`, `xhigh`, `max` |

So arbeitet das Feld:

- `effort_levels()` liest den Modellnamen wie die Preise (`find_model()`: Groß- und Kleinschreibung, ein Vorspann „models/“ und ein angehängter Stand wie in `gpt-6-astra-2026-09-01` zählen nicht, eine andere Fassung wie `gpt-6-astra-pro` ist ein anderes Modell). Kennt die Modelltabelle das Modell, gelten die Stufen seines Eintrags. Sonst gelten alle Stufen des Anbieters (Feld `efforts` seines Eintrags in `PROVIDERS`, Abschnitt 6.2), und es gibt keinen Hinweis. Das gilt auch für ein Modell, das nur in `conf/prices.toml` steht: Die Datei nennt keine Denktiefen.
- `effort_field()` in `views.py` zeichnet die Combobox (`st.selectbox` mit `accept_new_options=True` und `required=True`, wie das Feld „Modell“). `effort_choices()` liefert die Optionen: „Standard“, die Stufen des Modells und der aktuelle Wert, falls er nicht dazugehört (ein getippter Name, die Stufe eines vorigen Modells oder ein Wert aus einem Eintrag im Verlauf). Er bleibt so sichtbar, bis man eine andere Stufe wählt. Ein Wechsel des Modells ändert die gewählte Stufe nie.
- `effort_note()` liefert den Hinweis unter dem Feld, wenn das Modell die gewählte Stufe laut Tabelle nicht kennt. Der Start bleibt möglich, denn die Tabelle kann veraltet sein. Was man tippt, geht unverändert an die API (nur Leerzeichen am Rand fallen weg).
- `fill_form()` übernimmt bei „Eingaben übernehmen“ jede gespeicherte Stufe, auch eine eigene.

Ob die App die Stufen aus der API lesen kann, beantwortet Abschnitt 11.
