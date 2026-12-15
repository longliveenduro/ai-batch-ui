# 8. Architektur

Teil der Dokumentation von AI Batch UI, Übersicht in der [README](../README.md#inhalt).

Bewusst ohne Klassen und ohne Datenbank: Die Logik steht als Funktionen im Paket `aibui`, die Oberfläche im Hauptskript `src/ai_batch_ui.py`. Streamlit führt das **Hauptskript** bei **jeder** Interaktion von oben nach unten neu aus, die Module von `aibui` dagegen nur beim ersten Import. Alles, was länger leben muss, steckt deshalb in Dateien, in `st.session_state` oder in `runtime()`.

## Landkarte (Dateien von oben nach unten)

Ein Modul von `aibui` importiert nur Module, die in dieser Tabelle über ihm stehen. So gibt es keine Importzyklen (ein Test prüft es, die Liste steht auch in `src/aibui/__init__.py`).

| Datei | Inhalt |
|---|---|
| `src/aibui/config.py` | Konstanten (siehe 6.2), `_base_dir()` (Wurzel), `prepare_folders()` (legt `conf/` und `data/` an) |
| `src/aibui/keys.py` | Schlüssel im Session State und der Widgets (Issue #66), ohne Streamlit und ohne andere Module: die festen als Konstanten (`SEL`), die zusammengesetzten als Funktionen (`result_key(name)`). Regeln und Tabelle: „Session-State- und Widget-Schlüssel“ unten |
| `src/aibui/logs.py` | Protokoll (Issue #52), ohne Streamlit: `setup_logging()` (richtet `data/logs/ai-batch-ui.log` und das Terminal ein, ein Aufruf je Rerun genügt), `MaskingFormatter` und `mask_secrets()` (Schlüssel und Tokens in jeder Zeile unkenntlich machen), `error_text()` (Text eines Fehlers für Oberfläche und Protokoll: eine Zeitüberschreitung als Satz, beim Verbinden mit dem Hinweis auf IPv6), `is_timeout()`, `is_connect_timeout()` und `causes()` (der Fehler samt Ursachen), `log_hint()` (Satz mit dem Ort des Protokolls), `size_text()` und `versions_text()` |
| `src/aibui/network.py` | Netzwerk (Issue #52), ohne Streamlit: `prefer_ipv4()` (ersetzt `socket.getaddrinfo` durch eine Fassung, die den Servern aus `IPV4_FIRST_HOSTS` ihre IPv4-Adressen vor die IPv6-Adressen stellt, das Hauptskript ruft es bei jedem Rerun auf), `ipv4_first()` (die stabile Umordnung) und `is_listed()` (gehört ein Rechnername dazu) |
| `src/aibui/files.py` | Dateien als Eingabe (Issue #16), ohne Streamlit und SDK: `FILE_TYPES` (Endung → Art und MIME-Typ), `TEXT_EXTENSIONS`, `OFFICE_EXTENSIONS` (Endungen, die Claude als Dokument nicht annimmt), `KIND_LABELS`, `file_info()` (Art und MIME-Typ einer Datei, `ValueError` bei unbekanntem Typ), `mime_kind()` (Art zu einem MIME-Typ, zugleich der Inhaltstyp der Interactions API) und `file_mime()` (MIME-Typ einer hochgeladenen Gemini-Datei). Welche Arten und Endungen ein Anbieter annimmt, steht seit Issue #86 in dessen Eintrag in `PROVIDERS` (Felder `kinds` und `excluded`), die Prüfung dazu in `providers.py`: Sie braucht die Angaben aller Anbieter, und `files.py` steht in der Liste unter `providers.py` |
| `src/aibui/records.py` | Ergebniszeilen und Verlaufseinträge als benannte Strukturen (Issue #60), ohne Streamlit und ohne ein anderes Modul von `aibui`: `Row` und `Entry` (`TypedDict`: alle Felder mit ihren Typen, Abschnitt 7 sagt, was sie bedeuten), `new_row()` und `new_entry()` (Konstruktoren mit Standardwerten: Zeilenleser und `run_start()` bauen Zeilen und Einträge nur darüber), `keyed_prompts()` (der Schlüssel jeder Einzelanfrage, `prompt-1`, `prompt-2`, …: Alle vier Starts nehmen ihn von hier, Issue #61) und `token_count()` (liest eine positive Token-Zahl aus Zeilen und Nutzungsdaten) |
| `src/aibui/history.py` | `runtime()` (prozessweit: `lock`, die Sperre für den Verlauf), `load_jobs()` (`-> list[Entry]`), `mutate_jobs(lock, change)` (Issue #71) |
| `src/aibui/rows.py` | Zeilenleser für Gemini und Hilfen: `pick()`, `parse_line()` (Batch), `sort_rows()` (Zeilen nach der Nummer im Schlüssel ordnen), `parse_results()` (mit wählbarem Zeilenleser), für den Hintergrund-Modus `as_dict()` und `parse_interaction()` |
| `src/aibui/drive.py` | `drive_service()` (OAuth, Neuanmeldung bei `RefreshError`), `drive_id()` (ID aus Link), `recent_pdfs()` (die 50 zuletzt geänderten PDFs als `{Anzeigename: ID}` für die Liste im Formular, Issue #61), `drive_fetch()` (PDF laden/exportieren) |
| `src/aibui/gemini.py` | `gemini_client()` (Client mit dem Zeitlimit `GEMINI_TIMEOUT_MS`, Issue #52), `upload_file()` (Files API + `data/pdf_files.json`, wartet höchstens `FILE_PROCESSING_SECONDS` darauf, dass Gemini die Datei verarbeitet hat), `batch_part()` (Dateiteil einer Anfrage), `start_batch()` (JSONL bauen, hochladen, `batches.create`), `fetch_gemini_batch()` (Status, bei `JOB_STATE_SUCCEEDED` die Ergebnisse), `cancel_gemini_batch()` und `BATCH_DONE` (die Endzustände des Batches) |
| `src/aibui/background.py` | Hintergrund-Modus (Interactions API, Long Decode): `input_part()` (Eingabeteil je Datei), `interaction_request()` (Anfrage), `create_interaction()` (mit Wiederholung), `start_background()` (alle Prompts starten, liefert Name, Schlüssel und Interaktions-IDs für den Eintrag, den `run_start()` baut), `fetch_background()` (Stand, Zeilen, Endzustand), `cancel_background()` und `BACKGROUND_DONE` (die Endzustände, die `fetch_background()` meldet, Teil des Felds `done` von Gemini) |
| `src/aibui/openai_batch.py` | `openai_client()` (lädt das Paket erst hier), `upload_file_openai()` (Files API + `data/openai_files.json`), `openai_file_part()` (Dateiteil einer Anfrage), `openai_request()` (Anfragerumpf), `start_openai_batch()` (JSONL bauen, hochladen, `batches.create`), `openai_error_text()`, `parse_openai_line()`, `fetch_openai_batch()` (Status, Ausgabe- und Fehlerdatei), `cancel_openai_batch()` und `OPENAI_DONE` (die Endzustände) |
| `src/aibui/claude_batch.py` | `claude_client()` (lädt das Paket erst hier), `claude_filename()` (Dateiname für die Files API), `claude_mime()` (MIME-Typ für den Upload: Sie bildet nur ab, ob Claude die Datei annimmt, prüft `check_files()` vor dem Upload, `ValueError` nur bei einem Typ, den die App gar nicht kennt), `file_alive()` (lebt die Datei noch lange genug), `upload_file_claude()` (Files API + `data/claude_files.json`), `claude_file_part()` (Dateiblock einer Anfrage), `claude_request()` (Anfragerumpf, auf Wunsch mit Cache-Marke), `start_claude_batch()` (Anfragen bauen, JSONL zur Kontrolle ablegen, Batch anlegen), `claude_error_text()`, `claude_refusal_text()`, `claude_finish()`, `parse_claude_line()`, `fetch_claude_batch()` (Status, bei `ended` die Ergebnisse), `cancel_claude_batch()`, `CLAUDE_DONE` (der Endzustand) sowie `CLAUDE_CACHE_WRITE` und `claude_cache_writes()` (das Schreiben in den Cache aus `usage` je Lebensdauer, Issue #39 und #87) |
| `src/aibui/providers.py` | `PROVIDERS` (am Ende der Datei: je Anbieter ein `Provider` mit den Schlüsseln, Texten und Grenzen seiner Formularfelder, Issue #62, Abschnitt 6.2, seit Issue #86 mit den Arten und Endungen von Dateien, den Endzuständen, der Art im Standardnamen und den Funktionen `make_client`, `upload_file`, `start`, `fetch`, `cancel` und `parse_line`, und seit Issue #87 mit `efforts`, `cache_writes`, `comparison_note`, `costs_help` und `costs_note`), `make_client()` (ruft die Funktion aus dem Eintrag: der Gemini-Client bekommt das Zeitlimit `GEMINI_TIMEOUT_MS`), `entry_provider()` und `entry_spec()` (Anbieter eines Eintrags und dessen Beschreibung), `entry_mode()` (`background` oder `batch`, `sync` nur für ältere Einträge), `is_done()` (ist ein Status ein Endzustand des Anbieters des Eintrags), `refresh()` (Status + Ergebnisse laden und das Endergebnis sichern: bei Hintergrund-Einträgen über `fetch_background()`, sonst über die Funktion `fetch` des Anbieters), `batch_info()`, `cancel_batch()` (`cancel_background()` oder die Funktion `cancel` des Anbieters), `naming_provider()` (der Anbieter, der die Namen erzeugt), `background_providers()` (die Anbieter mit Hintergrund-Modus als Text für Meldungen), `check_files()`, `excluded_problem()` und `types_overview()` (Prüfung der Dateien und Hilfetext am Datei-Feld, aus `kinds` und `excluded` aller Anbieter) und `upload_to_provider()` (prüft eine Datei und lädt sie mit der Funktion `upload_file` des Anbieters hoch) |
| `src/aibui/models.py` | Modelltabelle (Issue #64), ohne Streamlit: `MODELS` (ein Eintrag je Modell als unveränderliche Dataclass `Model`: Anbieter, Name, `prices` aus `Period` und `Tier`, `efforts`, `best`; Aufbau: Abschnitt 6.2), `PRICES_AS_OF`, `EFFORTS_AS_OF`, `MAX_MODELS`, `built_in()` (die Tabelle nach Anbieter und Modellname), `best_model()` (das beste Modell eines Anbieters, Issue #45) |
| `src/aibui/pricefile.py` | Preisdatei (Issue #39, als eigenes Modul seit Issue #78), ohne Streamlit: `read_price_file()` (liest `conf/prices.toml` und liefert die Preise je Anbieter und Modell als Preisstände (`Period`) und die Fehlertexte, Format und Regeln: Abschnitt 6.6) in vier Schritten: `_read()` (Datei lesen), `_entry()` (einen Eintrag `[[price]]` prüfen), `_collect()` (die Einträge den Modellen zuordnen) und `_assemble()` (daraus die Preisstände je Modell machen) |
| `src/aibui/pricing.py` | Preise (Issue #12), ohne Streamlit: rechnet mit den Preisen der Modelltabelle (`models.py`) und den Angaben des Anbieters (`PROVIDERS`, Issue #87): `BATCH_FACTOR`, `current_prices()` (die geltende Tabelle, Issue #39: `built_in()`, überlagert von der Preisdatei aus `pricefile.py`, nur die Preise), `find_model()` (ordnet den Namen aus dem Feld „Modell“ der Tabelle zu), `price_tier()` (Preise der Stufe zur Länge eines Prompts), `run_day()` (Tag, dessen Preise für einen Lauf gelten), `model_choices()` (die Modelle eines Anbieters für das Feld „Modell“, das teuerste zuerst, Issue #11), `default_model()` (das vorausgewählte Modell: das beste laut `best_model()`, nicht unbedingt der erste Eintrag, Issue #45), `model_costs()` (Kosten an einem Tag, samt den schon feststehenden späteren Preisen; den Hintergrund-Modus zeigt die Tabelle über `has_background`), `price_text()`, `costs_markdown()` (Text der Infobox), `costs_caption()` und `costs_help()` (Zeile darunter samt Tooltip aus `Provider.costs_help`), `today()` (das Datum, Tests ersetzen es) |
| `src/aibui/efforts.py` | Denktiefen je Modell (Issue #10), ohne Streamlit: liest die Stufen eines Modells aus der Modelltabelle (Feld `efforts`, Abschnitt 6.7) und die eines Anbieters aus `PROVIDERS` (Issue #87): `STANDARD`, `all_levels()` (alle Stufen eines Anbieters), `effort_levels()` (Stufen eines Modells der Tabelle, sonst alle des Anbieters), `effort_choices()` (Optionen des Felds „Denktiefe“), `effort_note()` (Hinweis bei einer Stufe, die das Modell nicht kennt) |
| `src/aibui/costs.py` | Kosten eines Laufs (Issue #39), ohne Streamlit: `run_costs()` (geschätzte Kosten aus den Token der Zeilen und den Preisen, bei einem Anbieter mit `has_background` mit dem Vergleich Batch gegen Hintergrund-Modus, Issue #87), `standard_cost()` (eine Zeile zum Standardpreis, mit `cache_writes` aus dem Eintrag des Anbieters), `KINDS` (Abrechnungsart und Faktor je Betriebsart), `cost_text()`, `row_cost_text()`, `run_cost_text()`, `no_price_text()` und `costs_note()` (die Texte der Anzeige, ergänzt aus `comparison_note` und `costs_note` des Anbieters) |
| `src/aibui/talk.py` | Gesprächsverlauf als Text: `entry_group()` (Prompts pro Gespräch, über 1 nur bei älteren synchronen Einträgen), `talk_safe()`, `conversation_text()`, `parse_conversation()`, `history_turns()`, `short_prompt()` |
| `src/aibui/naming.py` | Namen der Einträge (ohne Streamlit): `label_kind()` (Art des Eintrags aus der Beschreibung des Anbieters, gibt Standardname und Schlüssel des Namensfelds vor), `default_label()` (Standardname), `naming_source()` (Text für das Modell), `clean_name()`, `generate_name()` (ein Aufruf von `generate_content`), `choose_label()` (welcher Name beim Start gilt, ein Fehler stoppt den Start nie), Suche mit `entry_text()`, `matches()` und `search_jobs()`, `file_stem()` (Dateiname des Markdown-Downloads) |
| `src/aibui/starts.py` | Start einer Anfrage (Issue #61), ohne Streamlit: `StartRequest` (alles, was ein Start braucht, vom Hauptskript aus den Widgets gesammelt), `NamingSettings` (wie der Name entsteht), `StartResult` (der gespeicherte Eintrag, ob sein Name erzeugt wurde, warum nicht) und `Launched` (was der Anbieter angelegt hat), `run_start()` (alle Schritte des Starts, jeden meldet es über `progress(text)`), `unique_files()` (gleiche Dateien nur einmal), `start_at_provider()` (Hintergrund-Interaktionen oder den Batch mit der Funktion `start` aus dem Eintrag des Anbieters anlegen) und `no_client()` |
| `src/aibui/plaintext.py` | Antwort als Klartext zum Kopieren (Issue #35), ohne Streamlit: `plain_text()` (Markdown ohne Markdown-Zeichen: Listen mit `BULLET`, Tabellen mit Tabulatoren, Links als „Text (Adresse)“, Formeln unverändert, zwischengespeichert) mit den Bausteinen `block_texts()`, `block_text()`, `list_text()`, `table_text()`, `inline_text()`, `link_text()`, `bare()` und `protect()` (schützt Formeln vor dem Parser). Gelesen wird mit markdown-it-py (`PARSER`: CommonMark mit Tabellen und Durchgestrichenem, HTML aus) |
| `src/aibui/forms.py` | Verlauf und Formular: `FORM_KEYS` und `COMMON_FORM_KEYS` (Schlüssel der Formularfelder, Abschnitt 6.2), `entry_label()`, `fill_form()` (Hilfe), `reuse_inputs()` und `continue_conversation()` (Callbacks), `delete_entry()` (Callback), `save_details()` und `generate_title()` (Callbacks für Name und Beschreibung), `update_entry()` und `keep_visible()` (Hilfen) |
| `src/aibui/copy_button.py` | Kopierknopf unter jeder Antwort (Issue #35, eigenes Modul seit Issue #63): `copy_button()` (das Symbol „Antwort als Text kopieren“, eine Komponente aus `COPY_HTML`, `COPY_CSS` und `COPY_JS`) und `copy_component()` (meldet sie einmal je Prozess an) |
| `src/aibui/export.py` | Markdown-Export (Issue #63), ohne Streamlit: `results_markdown()` (je Zeile Überschrift mit Schlüssel, Prompt und Antwort bzw. Fehler, für den Knopf „Ergebnisse als Markdown“) |
| `src/aibui/polling.py` | Entscheidung nach einem Abruf (Issue #63), ohne Streamlit: `poll_outcome()` (aus dem Zähler der Fehler in Folge und der Ausnahme: `weiter`, `melden` oder `aufgeben`, mit dem neuen Zähler) und `is_fatal()` (HTTP 403 und 404 über `code` oder `status_code`: endgültig). Den Zähler im Session State hält `_poll_entry()` in `views.py` |
| `src/aibui/views.py` | Anzeige: `model_field()` (das Feld „Modell“ der Seitenleiste, Issue #11), `effort_field()` (das Feld „Denktiefe“ des Formulars, Issue #10), `show_costs()` (die Kosten-Infobox der Seitenleiste, bei Fehlern in der Preisdatei mit einer Warnung), `show_text()`, `show_prompt()`, `request_details()`, `talk_tools()`, `show_rows()` (Ergebnisse mit Token und geschätzten Kosten, zeichnet mit `_show_totals()`, `_show_row()`, `_finish_notes()` und `_row_caption()`, der Export kommt aus `export.py`), `legacy_sync_panel()`, `job_panel()` (läuft als Fragment, ruft `_poll_entry()` und `_show_job_status()`) |
| `src/ai_batch_ui.py` | Hauptskript, nur Oberfläche: richtet gleich zu Beginn das Protokoll (`setup_logging()`) und IPv4 zuerst (`prefer_ipv4()`) ein, Seitenleiste (Anbieter, Keys, Modell mit Kosten-Infobox, Namen der Einträge), `client_for()` (Client je Anbieter, `None` ohne Key), `naming_client()` (Client des Anbieters, der die Namen erzeugt, heute Gemini, auch bei einem Lauf mit einem anderen Anbieter), Tabs, `with tab_new:` (Formular + Start-Handler: baut die `StartRequest` aus den Widgets und ruft `run_start()`. Dessen Meldefunktion `progress()` schreibt den Schritt ins Statusfeld und merkt ihn sich: Bei einem Fehler steht er in der Meldung und im Statusfeld, der Fehler kommt mit Traceback ins Protokoll), `with tab_jobs:` (Suche, Auswahl, Buttons, Fragment mit dem Client des Eintragsanbieters) |

Die Grenze zwischen Logik und Oberfläche ist die Paketgrenze: Das Hauptskript importiert aus `aibui`, `aibui` importiert es nie (ein Test prüft es). Gezeichnet wird nur in `views.py` und `copy_button.py` (der Kopierknopf ist eine eigene Komponente). Die übrigen Module sind ohne Oberfläche testbar (siehe 9.3): `forms.py` und `providers.py` nutzen von Streamlit nur `st.session_state`, `history.py` nur `@st.cache_resource`, `naming.py`, `starts.py`, `models.py`, `pricefile.py`, `pricing.py`, `costs.py`, `plaintext.py`, `export.py`, `polling.py` und `records.py` nichts. `views.py` läuft in den Tests über `AppTest`. Die Fixture `app` in `tests/conftest.py` lädt alle Module von `aibui` als ein Objekt.

## Datenfluss Start

Für alle vier Wege (Gemini als Batch, Gemini im Hintergrund, OpenAI, Claude) derselbe Ablauf. Die Datenflüsse darunter beginnen mit dem, was am Start je Anbieter anders ist.

```text
Formular ──► Start-Handler (Hauptskript): StartRequest aus den Widgets bauen, run_start(client, rt, request, progress) rufen
         ──► Drive-Dateien laden: drive_fetch() je ID (Schritt „Lade PDFs aus Google Drive …“, nur mit Drive-Dateien)
         ──► Uploads zuerst, dann Drive; gleiche Dateien per SHA-256 entfernen (unique_files())
         ──► upload_to_provider(): je Datei mit check_files() prüfen und mit der Funktion upload_file des Anbieters hochladen
             (Schritt „Lade Datei k von n zu <Anbieter> hoch …“)
         ──► Name wählen: choose_label(), siehe Datenfluss Namen (Schritt „Erzeuge den Namen …“, nur wenn das Modell ihn erzeugt)
         ──► start_at_provider() (Schritt „Starte …“): start_background() oder die Funktion start des Anbieters
             (start_batch(), start_openai_batch() oder start_claude_batch())
             → Launched: Name des Eintrags (Batch-ID, im Hintergrund ein eigener Name), Prompts je Schlüssel (keyed_prompts()),
               nur im Hintergrund die Interaktions-IDs
         ──► new_entry() baut den Verlaufseintrag, mutate_jobs() speichert ihn vorn in data/batch_jobs.json
         ──► StartResult(entry, generated, name_error) zurück an den Handler: Erfolg melden, sel setzen, jobs_search leeren
Fehler   ──► in jedem Schritt: Die Ausnahme kommt unverändert beim Handler an, gespeichert ist dann nichts. Der Handler nennt den
             zuletzt gemeldeten Schritt in der Meldung „Start fehlgeschlagen bei …“, setzt das Statusfeld auf Fehler und
             protokolliert mit Traceback (Issue #52).
```

## Datenfluss Batch

```text
Start    ──► wie im Datenfluss Start, mit upload_file() je Datei: Files API (MIME-Typ nach Endung, wiederverwendet über data/pdf_files.json)
         ──► start_batch(): JSONL (key + request je Prompt) in data/requests_<ts>.jsonl,
             JSONL per Files API hochladen (mime_type "jsonl"), client.batches.create(model, src)
         ──► run_start() speichert den Verlaufseintrag (provider Gemini, ohne state) in data/batch_jobs.json
Jobs-Tab ──► Fragment alle 10 s: refresh() → fetch_gemini_batch() → client.batches.get(name)
         ──► bei JOB_STATE_SUCCEEDED: client.files.download(dest.file_name) → parse_results() → rows
         ──► Endzustand (state, rows, error, api_model) in den Eintrag schreiben → ab da kein Abruf mehr nötig
```

## Datenfluss Batch (OpenAI)

```text
Start    ──► wie im Datenfluss Start, mit upload_file_openai() je Datei: Files API (Zweck user_data, bei Bildern vision, Ablauf nach 3 Tagen,
             wiederverwendet über data/openai_files.json)
         ──► start_openai_batch(): JSONL (custom_id + Anfrage je Prompt) in data/requests_openai_<ts>.jsonl,
             JSONL per Files API hochladen (Zweck batch), client.batches.create(input_file_id, endpoint, completion_window)
         ──► run_start() speichert den Verlaufseintrag (provider OpenAI, ohne state) in data/batch_jobs.json
Jobs-Tab ──► Fragment alle 10 s: refresh() → fetch_openai_batch() → client.batches.retrieve(id)
         ──► bei completed, expired, cancelled oder failed: output_file_id und error_file_id per files.content laden
             → parse_results(…, parse_openai_line) → rows
         ──► Endzustand (state, rows, error, api_model) in den Eintrag schreiben → ab da kein Abruf mehr nötig
```

## Datenfluss Batch (Claude)

```text
Start    ──► wie im Datenfluss Start, mit upload_file_claude() je Datei: Files API (Name bereinigt, MIME-Typ PDF, text/plain oder Bild, Ablauf nach
             3 Tagen, wiederverwendet über data/claude_files.json, solange die Datei noch 26 Stunden lebt)
         ──► start_claude_batch(): Anfragen (custom_id + params je Prompt, auf Wunsch mit Cache-Marke auf der letzten
             Datei) als JSONL in data/requests_claude_<ts>.jsonl, client.messages.batches.create(requests)
         ──► run_start() speichert den Verlaufseintrag (provider Claude, ohne state) in data/batch_jobs.json
Jobs-Tab ──► Fragment alle 10 s: refresh() → fetch_claude_batch() → client.messages.batches.retrieve(id)
         ──► bei processing_status ended: client.messages.batches.results(id) → parse_claude_line() je Ergebnis
             → sort_rows() → rows
         ──► Endzustand (state, rows, api_model) in den Eintrag schreiben → ab da kein Abruf mehr nötig
Abbruch  ──► cancel_batch() → cancel_claude_batch() → client.messages.batches.cancel(id) (Status canceling, danach ended)
```

## Datenfluss Hintergrund

```text
Start    ──► wie im Datenfluss Start, mit upload_file() je Datei (wie beim Batch)
         ──► start_background(): je Prompt client.interactions.create(model, input=[Dateien als document, image, audio oder video + uri, Prompt],
             generation_config={max_output_tokens, thinking_level}, background=True, store=True)
             → Interaktions-ID. Scheitert einer, werden die schon gestarteten abgebrochen.
         ──► run_start() speichert den Verlaufseintrag (provider Gemini, mode background, interactions {Schlüssel: ID}, ohne state) in data/batch_jobs.json
Jobs-Tab ──► Fragment alle 10 s: refresh() → fetch_background() → client.interactions.get(id) je Prompt
             (Zeilen aus der letzten Abfrage bleiben stehen, beendete Interaktionen werden nicht erneut geladen)
         ──► beendet (alles außer in_progress/queued): parse_interaction() → Zeile. Text = alle model_output-Schritte
         ──► alle beendet: Endzustand (state, rows, error, api_model) in den Eintrag schreiben, danach kein Abruf mehr
Abbruch  ──► cancel_batch() → cancel_background() → client.interactions.cancel(id) je Prompt
```

## Datenfluss Namen

```text
Start    ──► (Schritt „Erzeuge den Namen …“ im Datenfluss Start) Feld „Name“ leer, Namensvergabe an und Gemini API-Key da?
             ja:   choose_label() → generate_name(): client.models.generate_content(model, contents=Auszug der Prompts,
                   config={system_instruction, thinking_level, max_output_tokens, Zeitlimit}) → clean_name()
                   Scheitert der Aufruf oder kommt kein Text: Standardname, der Start läuft weiter, Warnung mit dem Grund
             nein: Standardname <Art>-<Datum>-<Uhrzeit> mit Art gemini, background-gemini, openai oder claude (label_kind(), ein eingetippter Name gilt immer)
         ──► Der Name geht als label in den Eintrag und als Anzeigename an den Anbieter (Gemini: display_name,
             OpenAI: metadata.description, Claude: nichts, die Message Batches API kennt keinen Namen). Danach ist die Suche im Jobs-Tab leer und der Eintrag ausgewählt.
Jobs-Tab ──► Popover „Name und Beschreibung“: save_details() bzw. generate_title() ändern label und description
             nur in data/batch_jobs.json (unter der Sperre, auf dem frischen Stand der Datei), setzen sel auf den
             neuen Namen und leeren jobs_search, falls der Eintrag nicht mehr zur Suche passt
```

## Streamlit-Besonderheiten, die man kennen muss

- **Tab-Erkennung**: `st.tabs(TABS, key=keys.VIEW, on_change="rerun")`. `tab_jobs.open` sagt, ob der Jobs-Tab offen ist. Der Inhalt versteckter Tabs läuft trotzdem, gesteuert wird über `.open`. Ein Tab-Wechsel löst einen **vollständigen Rerun** aus. Das unterbricht jedes Skript, das gerade lange läuft (Uploads im Start-Handler). Lange Arbeit gehört deshalb zum Anbieter: Der Start (`run_start()`) legt sie nur an, danach fragt das Fragment den Stand ab (siehe `start_background()`).
- **Polling per Fragment**: `st.fragment(run_every=POLL_SECONDS if polling else None)(job_panel)(...)`. Die Entscheidung `polling` wird bei jedem vollen Lauf neu getroffen (Tab offen und Eintrag läuft). Um einen laufenden Timer zu beenden, ruft das Fragment `st.rerun()` auf (voller Rerun). Die Argumente eines Timer-Reruns sind **veraltet** (Stand des letzten vollen Laufs). Ein Fragment muss veränderliche Daten deshalb selbst neu laden (`job_panel` nutzt `batch_info()` und die Session).
- **Button im Fragment, der das Formular füllt**: Ein Klick im Fragment (die Ergebnisse laufen in `job_panel`) löst nur einen Fragment-Lauf aus. „Gespräch fortsetzen“ füllt das Formular deshalb in einem **Callback** (`continue_conversation`: Widget-Werte lassen sich nur setzen, bevor das Widget im Lauf erzeugt wurde) und ruft danach `st.rerun()` auf, damit ein voller Lauf das Formular zeigt und den Tab wechselt. Im `AppTest` ist schon der erste Lauf voll. Dort verbraucht er den einmaligen Hinweis `reused_note`, im Browser erscheint er nach dem Rerun.
- **Felder, die einen Lauf lang fehlen**: Streamlit vergisst den Wert eines Widgets, das in einem Lauf nicht gezeichnet wird (Felder des anderen Anbieters, alles hinter `st.stop()` bei fehlendem API-Key). Das Backend behält dabei teils noch Werte, der Browser baut das Feld aber mit dem Standardwert neu auf: Das Modellfeld war leer, „Max. Ausgabe-Token“ stand auf 256, die Denktiefe auf „Standard“, Prompts und Systemanweisung waren weg. Darum weist das Hauptskript jeden Wert aus `FORM_KEYS` vor dem Zeichnen neu zu (`st.session_state[key] = st.session_state[key]`; die Liste besteht aus den gemeinsamen Feldern und den Schlüsseln aus der Beschreibung jedes Anbieters, Abschnitt 6.2). Das hält ihn am Leben und schickt ihn mit `set_value` an den Browser. `AppTest` sieht den Fehler nicht, weil es nur den Wert im Backend zeigt. Die Tests in `test_openai.py` und `test_claude.py` prüfen deshalb, was die App dem Browser schickt (`proto.set_value`, Hilfsfunktion `sent_to_browser`). Namensfelder (`label_*`), die Suche und die Auswahl im Jobs-Tab (`jobs_search`, `sel`), der Anbieterschalter und der Tab-Zustand (`view`) brauchen das nicht, ein Test hält die Ausnahmen fest. Die Einstellungen der Namensvergabe (`auto_name`, `name_model`, `name_think`) stehen dagegen in `FORM_KEYS`.
- **Text im Feld erst nach dem Verlassen** (Issue #36): `st.text_area` überträgt den Text erst, wenn man das Feld verlässt oder Strg+Enter drückt (`on_change="rerun"`). `live=` kennt in Streamlit 1.67 nur `st.text_input` (einzeilig), `st.text_area` nicht. Bis zur Übernahme kennt der Server den Text nicht: Die Zeile „N Prompt(s) erkannt“ und die Warnung zum Gesprächsverlauf zeigen den alten Stand, und alles, was daran hängt, läuft dem Tippen hinterher. Der Start-Button hing früher mit `disabled=` am Text. Er war grau, obwohl ein Aufruf möglich war, und ein Klick darauf entschied ein Wettlauf: Der Klick nimmt dem Feld den Fokus, die Übernahme löst einen Rerun aus (im Browser rund 0,3 s), erst danach ist der Button aktiv. War der Klick vorher vorbei, ging er verloren, dauerte er länger, startete der Lauf trotz grauem Button. Umgekehrt blieb der Button nach dem Löschen des Texts aktiv. Darum sperrt `disabled=` nur noch, was sofort feststeht (`problems`, aus dem Datei-Feld, das ohne Verzögerung überträgt), und der Klick prüft den Text (`start`). Browser und Server verarbeiten Übernahme und Klick im selben Lauf, der Handler sieht also den neuen Text (im Browser geprüft). Ein Zustand, der am Text hängt, gehört nicht in `disabled=`, solange `st.text_area` kein `live` kennt. **Grenze:** Verschiebt sich beim Übernehmen das Layout über dem Button (in der Gesprächsfortsetzung verschwindet die Warnung, sobald der neue Prompt übernommen ist), geht ein Klick verloren, der länger dauert als der Rerun (gemessen: bis etwa 150 ms Druck startete jeder Klick, ab 300 ms keiner, der zweite Klick geht durch). **Verworfen:** eine Komponente, die nach einer Tipppause per Skript Strg+Enter im Feld auslöst. Fokus, Cursor und Text blieben dabei erhalten (im Browser mit einem eingespielten Skript geprüft), aber sie hinge an Streamlits Tastaturbehandlung, `AppTest` könnte sie nicht prüfen, und nach dem Tippen bliebe ein Zeitfenster von rund 0,7 s mit grauem Button. `AppTest` zeigt nur den Zustand nach jedem Lauf und sieht die Verzögerung nicht: `test_the_prompt_text_never_locks_the_start_button` prüft deshalb den Zustand vor dem Klick, die Klick-Tests `test_a_click_…` die Meldungen.
- **Komponente für den Kopierknopf** (Issue #35): `st.components.v2.component()` meldet eine Komponente beim Laufzeitsystem an. `copy_component()` tut das einmal je Prozess (`@st.cache_resource`) und nicht bei jedem Aufruf, denn derselbe Name würde sich mehrfach anmelden. Der Aufruf der zurückgegebenen Funktion (`copy_component()(key=…, data=…)`) zeichnet die Komponente und gibt ihr die Daten. Ändern sich die Daten, ruft Streamlit das JavaScript der Komponente erneut auf (laut Doku und im Browser geprüft), der Knopf kopiert also nie einen veralteten Text. Die Komponente läuft ohne iframe und erbt das Theme über CSS-Variablen wie `--st-text-color`. `AppTest` kennt sie nur als `UnknownElement` vom Typ `bidi_component`: Die Tests lesen Schlüssel und Daten aus dessen Protokoll (`copy_texts()` in `tests/helpers.py`). Klick und Zwischenablage prüft `AppTest` nicht.
- **Sperre für den Verlauf**: `rt = runtime()` ist prozessweit geteilt und enthält nur noch die Sperre `rt.lock` (jede Browser-Sitzung läuft in einem eigenen Thread, die App startet selbst keine Threads mehr). Schreibzugriffe auf den Verlauf nur über `mutate_jobs(rt.lock, …)` (liest unter Sperre, schreibt atomar über `batch_jobs.tmp` + `os.replace`).
- **Module und Hauptskript**: Streamlit führt das Hauptskript bei jedem Lauf neu aus, die Module von `aibui` dagegen nur beim ersten Import (danach kommen sie aus dem Importspeicher von Python). Darum steht auf Modulebene kein Streamlit-Aufruf außer Dekoratoren wie `@st.cache_resource` (ein Test prüft es), und `st.set_page_config` bleibt im Hauptskript, weil es der erste Streamlit-Aufruf sein muss. Konstanten wie `DATA_DIR` werden einmal je Prozess berechnet. Ändert man beim Entwickeln eine Datei von `aibui`, wirft Streamlit alle beobachteten Module aus dem Importspeicher, und der nächste Lauf importiert sie neu (nur mit Datei-Beobachter, siehe 6.3).
- **Importpfad**: Beim Start mit `streamlit run` nimmt Streamlit den Ordner des Hauptskripts in `sys.path` auf, deshalb findet `import aibui` den Ordner daneben. `AppTest` tut das erst in neueren Versionen (in 1.56.0 noch nicht), darum trägt `pytest.ini` `src` mit `pythonpath = src` ein. Ein Test, der eine Kopie des Hauptskripts an einen anderen Ort stellt, ergänzt den Pfad selbst.

## Session-State- und Widget-Schlüssel

Alle Schlüssel stehen in `src/aibui/keys.py` (Issue #66), im übrigen Quelltext nie als Text: Ein fester Schlüssel ist eine Konstante, die so heißt wie er in Großbuchstaben (`sel` als `keys.SEL`), ein zusammengesetzter eine Funktion (in der Tabelle in Klammern, z. B. `keys.result_key(name)` für `res:<name>`). Ein Test hält fest, dass außerhalb von `keys.py` kein Schlüssel als Text steht, und listet die Schlüssel mit ihren Werten (`tests/test_keys.py`). Diese Tabelle wird von Hand mit `keys.py` abgeglichen (Abschnitt 9.4): Ein neuer Schlüssel gehört in `keys.py`, in die Liste des Tests und hierher. Die Schlüssel der Felder, die je Anbieter anders heißen (`model_*`, `think`, `effort`, `effort_claude`, `max_*`, `cache_claude`), nennt die Beschreibung des Anbieters in `PROVIDERS` (Abschnitt 6.2) mit diesen Konstanten. Das Hauptskript und `fill_form()` lesen sie dort.

| Schlüssel | Zweck |
|---|---|
| `view` | aktiver Tab. `reuse_inputs` und `continue_conversation` setzen ihn auf „Neue Anfrage“ |
| `provider` | Anbieter-Radio der Seitenleiste (`PROVIDERS`). `fill_form()` setzt es, wenn ein Eintrag übernommen wird |
| `model_gemini`, `model_openai`, `model_claude` | Combobox „Modell“ je Anbieter (Issue #11, `model_field()`). `fill_form()` setzt den Wert beim Übernehmen, auch einen Namen, der nicht in der Liste steht |
| `mode` | Modus-Radio (`MODE_BATCH` / `MODE_BG`). Mit OpenAI und Claude wird es nicht angezeigt |
| `system`, `raw` | Systemanweisung, Prompts-Textfeld |
| `think`, `effort`, `effort_claude` | Combobox „Denktiefe“ bei Gemini, OpenAI bzw. Claude (Issue #10, `effort_field()`, Voreinstellung per `setdefault` darin). `fill_form()` setzt den Wert beim Übernehmen, auch eine Stufe, die nicht in der Liste steht |
| `max_batch`, `max_bg`, `max_openai`, `max_claude` | Ausgabe-Token je Modus bei Gemini bzw. bei OpenAI und Claude (Voreinstellung per `setdefault`) |
| `cache_claude` | Kästchen „Dateien im Prompt-Cache halten“ (nur bei Claude, Voreinstellung aus per `setdefault`, in `FORM_KEYS`) |
| `label_gemini`, `label_background-gemini`, `label_openai`, `label_claude` (`label_key()`) | Namensfeld für Gemini-Batch, Gemini im Hintergrund, OpenAI bzw. Claude (leer = Name aus dem Prompt oder Standardname) |
| `auto_name`, `name_model`, `name_think` | Einstellungen „Namen der Einträge“ in der Seitenleiste (Voreinstellung per `setdefault`, alle drei in `FORM_KEYS`) |
| `jobs_search` | Suchfeld im Jobs-Tab. Der Start-Handler leert es, damit der neue Eintrag sichtbar ist, `keep_visible()` nach dem Umbenennen, wenn der Eintrag nicht mehr passt |
| `sel` | Auswahl im Jobs-Tab (Wert = `entry_label(eintrag)`). Der Start-Handler setzt ihn auf den neuen Eintrag |
| `drive_pdfs` | `{Anzeigename: Drive-ID}` der geladenen Drive-Liste |
| `reused_note` | einmaliger Hinweis nach „Eingaben übernehmen“ und „Gespräch fortsetzen“ (wird beim Anzeigen entfernt) |
| `name_note` | einmaliger Hinweis über der Liste im Jobs-Tab, wenn „Name aus dem Prompt erzeugen“ scheiterte (wird beim Anzeigen entfernt) |
| `title:<name>` (`title_key()`), `descr:<name>` (`description_key()`) | Felder „Name“ und „Beschreibung“ im Popover „Name und Beschreibung“ je Eintrag (Voreinstellung per `setdefault` aus dem Eintrag, die Callbacks setzen sie nach dem Speichern) |
| `res:<name>` (`result_key()`) | Ergebnisstand eines Batches oder Hintergrund-Eintrags in der Sitzung (`state`, `rows`, `error`, `model`) |
| `err:<name>` (`error_key()`), `errn:<name>` (`error_count_key()`) | letzte Abruffehlermeldung, Zähler aufeinanderfolgender Fehler |
| `detail:<name>` (`detail_key()`) | Schalter „Gesendete Anfrage im Detail“ je Eintrag |
| `prompt:<name>` (`prompt_key()`), `hist:<name>` (`history_key()`) | Schalter „Prompt im Wortlaut“ und „Verlaufstext zeigen“ je Ergebnis (nach dem Eintragsnamen folgt `:` und der Prompt-Schlüssel, z. B. `prompt-1`) |
| `copy:<name>` (`copy_key()`) | Kopierknopf unter jeder Antwort (Komponente, Issue #35, `copy_button()`), zusammengesetzt wie bei `prompt:<name>` |
| Button-Schlüssel | `chk:`, `cx:` (Batch bzw. Hintergrund-Läufe prüfen/abbrechen), `dl:` (Download), `reuse:`, `del:`, `save:`, `gen:` (Name speichern bzw. aus dem Prompt erzeugen), `talk:` (Gespräch fortsetzen) jeweils plus Eintragsname (bei `talk:` danach `:` und der Prompt-Schlüssel). Die Funktionen heißen `check_key()`, `cancel_key()`, `download_key()`, `reuse_key()`, `delete_key()`, `save_key()`, `generate_key()` und `talk_key()` |
