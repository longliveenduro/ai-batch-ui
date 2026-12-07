# 9. Weiterentwickeln

Teil der Dokumentation von AI Batch UI, Übersicht in der [README](../README.md#inhalt).

## 9.1 Spielregeln

1. **Erst diese Datei, die README und den Abschnitt der Doku zum Thema lesen** (Inhalt in der README), dann das Hauptskript `src/ai_batch_ui.py` und das Modul in `src/aibui/`, das zum Thema passt (Landkarte in Abschnitt 8). Kleine, gezielte Änderungen statt Umbauten. Logik gehört in ein Modul von `aibui`, das Hauptskript bleibt die Oberfläche. Ein neues Thema bekommt ein neues Modul, eingetragen in der Landkarte und in der Liste in `src/aibui/__init__.py`. Ein Modul importiert nur Module, die in dieser Liste über ihm stehen. Wächst eine Datei deutlich über etwa 1.000 Zeilen, wird sie nach Thema geteilt (Importe werden gecacht, nur das Hauptskript läuft bei jedem Rerun neu).
2. **Prefix stabil halten** (Abschnitt 5). Alles, was vor oder zwischen den Dateien steht, beeinflusst die Cache-Trefferquote.
3. **Verlauf nur über `mutate_jobs`** schreiben, nie `data/batch_jobs.json` direkt. Lesen mit `load_jobs()`. Einen Eintrag baut nur `new_entry()`, nie ein Dict-Literal, und aufgerufen wird es beim Start an einer einzigen Stelle: in `run_start()` (`src/aibui/starts.py`), nicht im Hauptskript und nicht in den Startfunktionen der Anbieter. Der Schlüssel der Einzelanfragen (`prompt-1`, `prompt-2`, …) kommt ebenso nur aus `keyed_prompts()` (`records.py`). Ein neues Eintragsfeld kommt als `NotRequired` in `Entry` und in `new_entry()` (beide in `src/aibui/records.py`), und Abschnitt 7 sagt, was es bedeutet (ein Test gleicht die Felder ab). Gelesen wird es mit `.get()`, weil alte Einträge es nicht haben. Ausnahme ist `provider`: Jeder neue Eintrag bekommt es, `Entry` führt es als Pflichtfeld (Abschnitt 7). Jeder gelesene Schlüssel (`j["…"]`, `j.get("…")`) muss ein Feld von `Entry` sein, ein Test prüft es (Abschnitt 9.3): Ein Tippfehler wie `j.get("provder")` liefert sonst nur `None`.
4. **Zeilenform nur in `Row` und `new_row()` ändern** (beide in `src/aibui/records.py`), neue Felder mit Standardwert, und Abschnitt 7 sagt, was sie bedeuten. Die vier Zeilenleser (`parse_line()`, `parse_openai_line()`, `parse_claude_line()` und `parse_interaction()`) rechnen den Wert aus und übergeben ihn an `new_row()`, ein Dict-Literal bauen sie nie (ein Test prüft, dass jeder genau die Felder von `Row` liefert). Anzeige in `show_rows()`. Alle Modi und Anbieter nutzen dieselbe Zeilenform, und gespeicherte Zeilen alter Läufe haben neue Felder nicht (`.get()`). Auch jeder gelesene Schlüssel einer Zeile (`r["…"]`, `r.get("…")`) muss ein Feld von `Row` sein, derselbe Test prüft es (Regel 3).
5. **Lange Arbeit nicht im Hauptskript abwarten.** Alles im Hauptskript kann durch einen Tab-Wechsel unterbrochen werden. `run_start()` legt die Arbeit beim Anbieter nur an (Batch oder Hintergrund-Interaktion) und speichert einen Verlaufseintrag, der Start-Handler baut nur die Anfrage und zeigt das Ergebnis, das Polling-Fragment fragt den Stand ab (Muster: `start_background()` → `fetch_background()` → `job_panel()`).
6. **Widgets, die per Code gesetzt werden sollen, brauchen einen `key`.** Voreinstellung über `st.session_state.setdefault(key, wert)` setzen und dem Widget kein `value=`/`index=` mitgeben (sonst Streamlit-Warnung). Widget-Zustand nur **vor** dem Erzeugen des Widgets im selben Lauf ändern (in Callbacks oder weiter oben im Skript), danach gibt es eine Ausnahme. Ein neues Formularfeld mit Schlüssel gehört außerdem in `FORM_KEYS`, sonst vergisst Streamlit seinen Wert, sobald es einen Lauf lang fehlt. Ein Test erinnert daran.
7. **Keine verschachtelten Expander** (Streamlit verbietet es). Popover in Spalten ist erlaubt.
8. **Fragmente**: Argumente sind in Timer-Läufen veraltet, Timer mit `st.rerun()` beenden, Zustände für Abbruchbedingungen aus Datei oder Session lesen.
9. **Fehler verständlich melden** (deutsch, mit Hinweis, was zu tun ist). Geheimnisse (API-Key, Tokens) nie loggen oder speichern (`mask_secrets()` fängt im Protokoll nur Reste ab). Ein Fehler, den ein `except` an die Oberfläche gibt oder verschluckt, gehört auch ins Protokoll: `log.exception()` mit Traceback oder `log.warning()` mit `error_text()`. Prompts und Dateiinhalte gehören nie hinein.
10. **Modellverhalten nicht raten.** Bei neuen Parametern die aktuelle Doku des Anbieters prüfen und im Zweifel die rohen `usage`-Daten und Fehlermeldungen der API ansehen. Carbon und Argon haben Eigenheiten (Abschnitt 5).
11. **Stil**: deutsche Oberflächentexte und Kommentare, 4 Leerzeichen, Zeilen bis etwa 120 Zeichen, flache Funktionen, Docstrings kurz.
12. **Kein Aufruf ohne Zeitlimit, keine Warteschleife ohne Frist** (Issue #52). Ein Aufruf, der nicht zurückkehrt, friert die ganze Sitzung ein: Stop-Knopf und Rerun brauchen dazu den nächsten Streamlit-Aufruf des Skripts, und der kommt nicht. Der Gemini-Client hat sein Zeitlimit aus `make_client()`, eine Schleife, die auf einen Anbieter wartet, braucht eine Frist mit einer Meldung (Muster: `upload_file()`). Ein neuer Client eines Anbieters muss ein Zeitlimit haben, bei OpenAI und Anthropic bringen die SDKs eines mit.
13. **Eine Aussage steht an einer Stelle.** Was schon in einem anderen Abschnitt steht, wird mit „siehe Abschnitt N“ verlinkt, nicht wiederholt. Die README bleibt der kurze Einstieg (`tests/test_docs.py` begrenzt ihre Länge), alles Ausführliche gehört nach `docs/`.

## 9.2 Rezepte

**Neuen Generierungsparameter hinzufügen (z. B. Temperatur)**

1. Widget mit `key` neben „Denktiefe“ ergänzen (Voreinstellung per `setdefault`, Schlüssel in `FORM_KEYS` aufnehmen).
2. Als Feld in `StartRequest` (`src/aibui/starts.py`) aufnehmen und im Start-Handler aus dem Widget füllen.
3. Den Wert an die Startfunktionen weiterreichen (`start_at_provider()`) und dort verwenden: in `start_batch()` im Dict `gen`, im Hintergrund-Modus in `interaction_request()` (`generation_config`), bei OpenAI in `openai_request()`, bei Claude in `claude_request()`.
4. Wert im Eintrag speichern: als Feld in `Entry` und als Angabe von `new_entry()` (Abschnitt 9.1, Regel 3), übergeben von `run_start()`, einer einzigen Stelle für alle Anbieter und Modi.
5. `reuse_inputs()` und die Beschriftung im Jobs-Tab erweitern.
6. Testen (9.3), für den Start in `tests/test_starts.py`. In der Carbon-Doku prüfen, ob der Parameter noch wirkt.

**Neuen Modus hinzufügen (z. B. ein weiterer Rabatt-Tarif)**

1. Konstante `MODE_…` und Eintrag im Modus-Radio.
2. Startfunktion nach dem Muster `start_background()` (liefert Name, Schlüssel und IDs), aufgerufen von `start_at_provider()`. Den Eintrag baut `run_start()` über `new_entry()`, dort kommt `mode="<neu>"` hinzu.
3. `job_panel()` verteilt nach `entry_mode()` (in `providers.py`, nennt die Betriebsart). Ein Modus, der wie ein Batch abgefragt wird, braucht kein neues Panel: Muster dafür ist der Hintergrund-Modus (Zweige in `refresh()` und `cancel_batch()`, eigene Beschriftung in `job_panel()`). Wer doch ein eigenes Panel braucht, ergänzt den Zweig in `job_panel()` und die Entscheidung `running` im `with tab_jobs:`-Block.
4. `reuse_inputs()` für den neuen Modus erweitern.

**Weiteren Anbieter ergänzen** (Muster: OpenAI, bei einem Anbieter mit SDK-Aufrufen statt JSONL-Datei: Claude)

1. Konstante `PROVIDER_…` und Eintrag in `PROVIDERS` (`config.py`), der Client in `make_client()` (`providers.py`).
2. Ein neues Modul nach dem Muster von `openai_batch.py` oder `claude_batch.py` (Upload, Start, Zeilen lesen, Status holen), eingetragen in der Landkarte und in `src/aibui/__init__.py`. Der Zeilenleser trägt `-> Row` und baut seine Zeile mit `new_row()`, dann laufen Anzeige, Download und „Gespräch fortsetzen“ unverändert. Ein Test verlangt Fälle für ihn in `READER_CASES` (`tests/test_records.py`).
3. In `starts.py` den Anbieter in `upload_function()` und `start_at_provider()` eintragen: `run_start()` baut den Eintrag mit `new_entry()` (Pflichtfeld `provider`: die Konstante des Anbieters) und speichert ihn. `entry_provider()`, `refresh()`, `cancel_batch()` (alle in `providers.py`), `fill_form()` (`forms.py`) und die Formularzweige im Hauptskript erweitern, die Endzustände des Anbieters in `DONE` aufnehmen.
4. Einen Fake mit echten SDK-Objekten nach dem Muster von `FakeOpenAI` oder `FakeClaude` bauen und Tests schreiben (9.3). Wo das SDK den HTTP-Client austauschen lässt, prüft ein Test den echten SDK-Code mit abgefangenem HTTP (Muster: `real_claude_client()`). Dateiarten und Endungen, die der Anbieter nicht annimmt, gehören in `PROVIDER_KINDS` und `PROVIDER_EXCLUDED` (`files.py`).

**Eigene Preise eintragen, ohne den Code zu ändern** (Issue #39): In `conf/prices.toml` je Preis einen Eintrag `[[price]]` anlegen (Format und Regeln: Abschnitt 6.6) und die App neu zeichnen lassen, ein Klick genügt. Die Warnung in der Seitenleiste nennt Fehler in der Datei. Die eingebaute Tabelle ändert man mit dem nächsten Rezept.

**Preis eines Modells ändern, ein Modell ergänzen oder entfernen** (Issue #12 und #11: Die Tabelle ist auch die Liste im Feld „Modell“, Issue #45: `BEST_MODELS` nennt das vorausgewählte Modell)

1. In `src/aibui/pricing.py` in `PRICES` unter dem Anbieter eintragen: der Modellname in Kleinbuchstaben ohne Datumsstand, dazu eine Liste von Preisständen `(gültig ab, Stufen)`. Der erste Preisstand hat `None` als Datum. Ein feststehender Preiswechsel ist ein weiterer Eintrag mit dem ersten Tag des neuen Preises. Eine Stufe ist `(Prompt bis … Token, Eingabe, Ausgabe, Cache)` in USD je 1 Mio. Token im **Standard**tarif, wie die Preisseite des Anbieters sie nennt, als `Decimal`. Die letzte Stufe hat `None` als Grenze. Der Batch wird nicht eingetragen, er ergibt sich mit `BATCH_FACTOR`. Jedes Modell in der Tabelle steht auch in der Combobox „Modell“, das teuerste zuerst und bei gleichem Preis in der Reihenfolge der Tabelle (das neuere oder stärkere zuerst). Je Anbieter sind es höchstens `MAX_MODELS`, die aktuellen: Kommt ein Modell dazu und wären es mehr, fliegt das älteste heraus, das das neue ersetzt. Es bleibt per Eintippen wählbar, nur kennt die Kosten-Infobox es dann nicht mehr. Vorausgewählt ist nicht das teuerste Modell, sondern das beste (Schritt 2).
2. In `BEST_MODELS` (gleiche Datei) steht je Anbieter das **beste** Modell, die Voreinstellung im Feld „Modell“ (Issue #45). Erscheint ein Modell, das der Anbieter selbst als sein stärkstes nennt (Quellen: Abschnitt 13), ersetzt es den Eintrag. Das beste Modell ist nicht automatisch das teuerste, und keine API nennt es (Abschnitt 11). Es muss in `PRICES` stehen: Fliegt es dort heraus oder fehlt ein Anbieter, schlägt `test_every_provider_has_a_best_model_and_the_price_table_knows_it` an. Ein Modell, das nur in `conf/prices.toml` steht, ändert die Voreinstellung nicht.
3. `PRICES_AS_OF` auf den Tag setzen, an dem die Tabelle mit den Preisseiten abgeglichen wurde, und denselben Tag in der Doku nennen (Kopf der README und Abschnitt 13, jeweils mit `PRICES_AS_OF`). Sonst schlägt `test_the_date_of_the_prices_is_named_with_its_constant_in_the_readme` an.
4. `pytest tests/test_pricing.py tests/test_models.py`. Ein Test prüft den Aufbau der Tabelle (Reihenfolge der Preisstände und Stufen, Cache < Eingabe < Ausgabe, höchstens `MAX_MODELS` Modelle je Anbieter), die übrigen nennen Preise einzelner Modelle und die erwartete Reihenfolge der Liste und gehören dann angepasst. Die Konstante `BEST` in `tests/test_models.py` hält die besten Modelle laut Issue #45 fest: Wechselt ein Anbieter sein bestes Modell, wird sie bewusst nachgezogen.
5. Nennt ein Anbieter für ein Modell einen anderen Batch-Rabatt als die Hälfte, reicht `BATCH_FACTOR` nicht: dann `_rows()` in `pricing.py` je Modell erweitern. Auch die Kostenrechnung (`KINDS` in `costs.py`) kennt nur einen Faktor je Betriebsart.
6. Ändert sich die Lebensdauer der Cache-Marke bei Claude (`CLAUDE_CACHE_TTL`), braucht sie einen Faktor in `CLAUDE_CACHE_WRITE`, sonst schlägt `test_the_constants_fit_together` an.
7. Ein neues Modell in `PRICES` braucht auch einen Eintrag in `EFFORTS` (nächstes Rezept), sonst schlägt `test_the_table_lists_exactly_the_models_of_the_price_table` an.

**Denktiefen eines Modells ändern, ein Modell ergänzen oder entfernen** (Issue #10: Die Tabelle bestimmt die Liste im Feld „Denktiefe“)

1. In `src/aibui/efforts.py` in `EFFORTS` unter dem Anbieter eintragen: derselbe Modellname wie in `PRICES`, dazu die Stufen von der niedrigsten zur höchsten, ohne „Standard“ (Quellen: die Modellseiten der Anbieter, Abschnitt 13). Zu jedem Modell in `PRICES` gehört ein Eintrag.
2. `EFFORTS_AS_OF` auf den Tag setzen, an dem die Tabelle mit den Modellseiten abgeglichen wurde, und denselben Tag in der Doku nennen (Kopf der README und Abschnitt 13, jeweils mit `EFFORTS_AS_OF`). Sonst schlägt `test_the_date_of_the_table_is_named_with_its_constant_in_the_readme` an.
3. Kennt das SDK eine neue Stufe (etwa `ultra`), nimmt man sie in die Liste des Anbieters in `config.py` auf (`THINK_LEVELS`, `OPENAI_EFFORTS` oder `CLAUDE_EFFORTS`, von niedrig nach hoch) und in die Listen der Modelle, die sie kennen. Bis dahin lässt sie sich im Feld eintippen. `test_the_levels_are_ones_the_sdk_schema_knows` prüft, dass das SDK jede Stufe der App kennt.
4. `pytest tests/test_efforts.py`. Die Tabelle `FACTS` in `tests/test_efforts.py` hält die Stufen laut Doku fest, sie gehört dann bewusst nachgezogen.

**Aufbau des Verlaufstexts ändern** (Einleitung, Marken, Beschriftung): `TALK_*` anpassen. `TALK_MARK` muss zu den Marken passen, `test_every_mark_constant_is_recognized_by_the_mark_pattern` meldet Abweichungen. Bereits gesendete Prompts bleiben nur dann „abflachbar“, wenn ihre Marken noch erkannt werden. Sonst gelten sie als gewöhnliche Prompts.

**Neues Ergebnisfeld anzeigen**: Feld in `parse_line()` berechnen, in `show_rows()` ausgeben (mit `.get()`), bei Bedarf in den Markdown-Download aufnehmen.

**Einen weiteren Dateityp zulassen**: In `src/aibui/files.py` die Endung samt Art und MIME-Typ in `FILE_TYPES` eintragen (Textdateien nur in `TEXT_EXTENSIONS`). Mehr ist nicht nötig: Upload, Anfrageteile, Prüfung und Hilfetext lesen die Tabelle. `tests/test_files.py` prüft, dass jede Zeile zu ihrer Art passt und dass die MIME-Typen in den Aufzählungen des SDK der Interactions API stehen. Eine ganz neue Art (neben Dokument, Bild, Audio, Video) braucht außerdem einen Eintrag in `KIND_LABELS` und `PROVIDER_KINDS` und einen Teil in `batch_part()`, `input_part()`, `openai_file_part()` und `claude_file_part()`. Bei Claude muss außerdem `claude_mime()` den MIME-Typ für den Upload kennen.

**Explizites Caching für andere Modelle**: Für Carbon und Argon nicht möglich. Für Modelle, die es unterstützen, wäre der Weg: Cache mit den Dateien anlegen (`client.caches.create(...)` mit Laufzeit), im Request nur noch `cached_content` referenzieren und die Dateien weglassen, Speicherkosten und Mindestgrößen beachten. Als Umschalter nur anzeigen, wenn das Modell es kann. Garantiert die Ersparnis, kostet aber Speicherzeit.

**Weitere Ideen** stehen in Abschnitt 11.

## 9.3 Automatisierte Tests

Die Testsuite liegt in `tests/` und braucht weder Internet noch API-Key. Alle Google-Dienste sind durch Ersatzobjekte ersetzt (`tests/fakes.py`), und jeder Test läuft in einem Wegwerf-Ordner (`AI_BATCH_UI_HOME`).

**Ausführen**

```bash
pip install -r requirements-dev.txt        # installiert zusätzlich pytest
pytest                                     # alle Tests (rund 1.000, je nach Rechner ein bis drei Minuten)
pytest -m "not ui"                         # nur die schnellen Tests ohne Oberfläche (einige Sekunden)
pytest tests/test_background.py -k cancel  # einzelne Datei oder Namensausschnitt
```

**Aufbau**

| Datei | Inhalt |
|---|---|
| `pytest.ini` | Einstellungen, Marker `ui` für die langsameren Oberflächentests, `pythonpath = src` (damit `import aibui` in den Tests klappt) |
| `tests/conftest.py` | Fixtures: `home` (Wegwerf-Ordner als `AI_BATCH_UI_HOME`, Dummy-Keys für alle Anbieter), `fresh_package` (importiert die Module von `aibui` in jedem Test neu, weil sie ihre Ordner beim Import aus `AI_BATCH_UI_HOME` berechnen, und setzt das Protokoll und `socket.getaddrinfo` zurück, die dem Prozess gehören und nicht dem Paket), `app` (alle Module von `aibui` als ein Objekt), `rt` (Ersatz für `runtime()`), `fake_time` (keine echten Pausen, in allen Modulen; `monotonic()` läuft nur durch `sleep()` weiter, damit sich Fristen ohne Warten prüfen lassen), `price_day` (alle Tests rechnen die Preise mit demselben Tag, sonst hingen die Reihenfolge der Modellliste und die Preise in der Infobox vom Datum des Laufs ab; der Marker `real_date` schaltet das ab), `pricing`, `on_day` (legt den Tag der Preise fest) und `use_all` (Ersatzdienste aller drei Anbieter). Dazu eine Sperre gegen echte API-Zugriffe und ein Sicherheitsnetz: ändert ein Test `conf/` oder `data/` im Projektordner, schlägt der Lauf am Ende fehl |
| `tests/fakes.py` | `FakeGemini` (Files API, Batch-API, Interactions API mit `create`, `get` und `cancel`, `models.generate_content` für die Namen, zeichnet Aufrufe auf), `make_interaction` (echte SDK-Interaktion), `make_name_response` (echte SDK-Antwort von `generate_content`), `ApiError`, `InteractionsError`, `ReadTimeout` und `ConnectTimeout` (wie die Zeitüberschreitungen von httpx), `FakeDrive` (zeichnet geladene und exportierte Dateien und die Aufrufe der Liste auf), `install`, `install_drive`. Für OpenAI: `FakeOpenAI` (Files API und Batch API, liefert echte SDK-Objekte `Batch` und `FileObject`), `make_openai_body` (Antwortrumpf wie in der Ausgabedatei), `OpenAIError`, `install_openai`. Für Claude: `FakeClaude` (Files API und Message Batches API, liefert echte SDK-Objekte `FileMetadata`, `MessageBatch` und `MessageBatchIndividualResponse`), `make_claude_message` (Antwort wie in den Ergebnissen), `claude_errored` (fehlgeschlagene Anfrage), `ClaudeError`, `install_claude`. Dazu `real_claude_client()` (echter SDK-Client, dessen HTTP-Anfragen an eine Testfunktion gehen) mit `json_response()`, `jsonl_response()`, `batch_json()` und `file_json()` |
| `tests/helpers.py` | Verlauf lesen und schreiben, die Doku als Text (`docs_text`), Eintrags-Vorlagen (`batch_entry`, `sync_entry`, `background_entry`, `finished_batch`, `finished_background`, `openai_entry`, `finished_openai_batch`, `claude_entry`, `finished_claude_batch`, `row`), AppTest-Kürzel (`new_app`, `new_openai_app`, `new_claude_app`, `click`, `set_prompts`, `captions`, `markdown`, `sent_to_browser`, `model_field` für das Feld „Modell“, `type_model` für getippten Text darin, `copy_buttons` und `copy_texts` für die Kopierknöpfe der Antworten) |
| `tests/test_logic.py` | reine Logik: Parser, Hilfsfunktionen, Ordner (Dateien im Projektordner bleiben liegen), Verlaufsdatei, Datei-Upload, Batch-Anfragen, Gesprächsverlauf als Text (Aufbau, Wiedereinlesen, mehrfaches Fortsetzen) |
| `tests/test_records.py` | Zeilen und Einträge als benannte Strukturen (Issue #60): jeder Zeilenleser liefert genau die Felder von `Row` (je Leser eine Antwort und ein Fall ohne Antwort), `new_row()` und `new_entry()` (Standardwerte, Feldreihenfolge wie die früheren Literale, ein falsch geschriebener Name ist ein `TypeError`), jeder Eintrag der vier Arten kommt nach Speichern und Laden unverändert zurück, die Vorlagen aus `tests/helpers.py` (auch die älteren ohne Pflichtfelder) bleiben lesbar, `records.py` braucht nur die Standardbibliothek, `keyed_prompts()` (der Schlüssel der Einzelanfragen entsteht nur dort, Issue #61). Dazu das Lesen (Issue #69): Ein Test durchsucht das Hauptskript und alle Module von `aibui` mit `ast` und prüft jeden Zugriff `name["…"]` und `name.get("…")` mit einem Text als Schlüssel dagegen, dass der Schlüssel ein Feld des Typs ist, den der Variablenname trägt (Tabelle `RECORD_VARIABLES`, ein neuer Variablenname für einen Eintrag oder eine Zeile gehört dort hinein). Die Meldung nennt Datei und Zeile. Nur lesende Zugriffe zählen, und andere Dicts (z. B. der Ergebnisstand `info`) bleiben außen vor |
| `tests/test_background.py` | Hintergrund-Modus: Anfrageaufbau (auch gegen das Schema des SDK, mit Dateien aller Arten), Start mit Wiederholung und Aufräumen bei Fehlern (`start_background()` liefert Name, Schlüssel und Interaktions-IDs und speichert nichts, Issue #61), Abfrage (laufend, beendet, `incomplete`, `failed`, `cancelled`, Long-Decode-Schritte), Abbruch, Zeilenparser, Oberfläche (Formular, Start, Jobs-Tab, Übernehmen, Hinweis bei abgeschnittenem Batch; Oberflächentests mit Marker `ui`) |
| `tests/test_drive.py` | Drive-Anmeldung (Token, Neuanmeldung, Netzwerkfehler), Laden von Dateien und die Liste der zuletzt geänderten PDFs (`recent_pdfs()`: Anzeigename mit Anfang der ID, die Argumente des Aufrufs) |
| `tests/test_files.py` | erlaubte Dateitypen (Issue #16): Art und MIME-Typ je Endung (auch gegen die Aufzählungen im SDK), Prüfung je Anbieter (bei Claude auch die abgelehnten Office-Endungen), Hilfetext. Die Oberfläche dazu prüfen `test_ui.py`, `test_openai.py` und `test_claude.py` |
| `tests/test_ui.py` | Oberfläche mit AppTest: Formular, Starts (auch mit Dokumenten, Bildern, Text und Audio), Sperre bei Dateitypen, die die App nicht kennt, Start-Button ohne Sperre durch den Prompt-Text und Prüfung beim Klick (Issue #36), Jobs-Tab, automatische Prüfung, Übernehmen, Löschen, Altbestand (ältere Einträge, auch synchrone, öffnen sich: Der Start ändert den Verlauf nicht und verschiebt keine Dateien), Ordnerlage, Prompt-Anzeige, Gespräch fortsetzen (Marker `ui`) |
| `tests/test_starts.py` | Start einer Anfrage (Issue #61), ohne Oberfläche: `run_start()` für alle vier Wege (Gemini als Batch, Gemini im Hintergrund, OpenAI, Claude) mit den Ersatzdiensten. Die gemeldeten Schritte in ihrer Reihenfolge, was beim Anbieter ankommt (Dateien zuerst, Schlüssel, Modell, Systemanweisung, Denktiefe, Ausgabegrenze), der gespeicherte Eintrag (alle Felder in der Reihenfolge von `new_entry()`, vorn im Verlauf), gleiche Dateien nur einmal, Dateien aus Drive, die Wahl des Namens (eingetippt, erzeugt, gescheitert, aus) und der Cache nur bei Claude. Bei jedem Fehler bleibt der Verlauf leer, und der letzte Schritt nennt die Stelle. Dazu die Anfrage (`StartRequest`, unveränderlich, nur benannte Argumente) und zwei Tests, dass das Hauptskript keine der Funktionen von `run_start()` mehr aufruft und kein Dict-Literal mit den Feldern eines Eintrags enthält |
| `tests/test_openai.py` | OpenAI-Anbindung: Anfrageaufbau, Datei-Upload (Dokumente, Text, Bilder), Ergebniszeilen, Status und Ergebnisdateien, Anbieter-Schalter, Formularwerte beim Anbieterwechsel (was die App dem Browser schickt), Start, Jobs-Tab, Übernehmen, Fortsetzen. Ein Test prüft, dass die Beispielantworten des Fakes gültige Objekte des SDK sind (Oberflächentests mit Marker `ui`) |
| `tests/test_claude.py` | Claude-Anbindung (Issue #2): Anfrageaufbau (auch gegen das Schema des SDK, mit und ohne Cache-Marke), Dateiname und MIME-Typ für die Files API, Datei-Upload (wiederverwenden, neu hochladen bei fehlender oder bald ablaufender Datei), Ergebniszeilen (Token mit Cache und Denken, Abschlussgründe, Fehler, Abbruch, Ablauf, Ablehnung), Status und Ergebnisse, Abbruch. Vier Tests lassen den echten SDK-Code laufen und fangen nur das HTTP ab (Upload, Batch anlegen, Status, Ergebnisse, Abbruch, 404). Oberfläche: Anbieter-Schalter, Formularwerte beim Anbieterwechsel zwischen allen drei Anbietern, Start (Dokumente, Text, CSV, Bilder, Sperre für Office-Dateien, Audio und Video), Prompt-Cache, Namensvergabe, Jobs-Tab, Übernehmen, Fortsetzen (Oberflächentests mit Marker `ui`) |
| `tests/test_naming.py` | Namen und Suche: Text für das Modell, Bereinigung der Antwort, Aufruf von `generate_content` (Modell, Denktiefe, Zeitlimit), Standardname je Anbieter bzw. Modus (`gemini-…`, `background-gemini-…`, `openai-…`) und Fallback darauf bei Fehlern und ohne Key, Suche, Dateiname; Oberfläche: Start in allen Modi und auch bei OpenAI, Einstellungen der Seitenleiste, Suche im Jobs-Tab, Name und Beschreibung ändern, Name aus dem Prompt erzeugen (Oberflächentests mit Marker `ui`) |
| `tests/test_pricing.py` | Kosten-Infobox (Issue #12): Aufbau der Preistabelle (höchstens 5 Modelle je Anbieter, zu jedem Modell der Liste gibt es einen Preis), Zuordnung des Modellnamens, Preiswechsel am 01.12.2026, Preisstufen nach der Länge des Prompts, Text der Infobox (ohne `$`, weil Streamlit es als Formel liest), der Stand der Preise in der README und die Infobox in der Seitenleiste für alle drei Anbieter, auch ohne API-Key (`ui`) |
| `tests/test_models.py` | Modell-Combobox (Issue #11): Liste aus der Preistabelle, Sortierung nach Kosten am jeweiligen Tag (auch Gleichstand und der Wechsel bei Gemini 4 am 01.12.2026), Voreinstellung = bestes Modell des Anbieters, nicht der erste Eintrag (Issue #45: `BEST_MODELS` ist vollständig, verweist auf Modelle der Tabelle und hängt nicht vom Tag ab, Rückfall auf den ersten Eintrag), Auswahl aus der Liste und getippter Name bis zum Start, ein Name aus dem Verlauf, den die Liste nicht kennt, die Liste ohne API-Key, „Modell für die Namen“ bleibt ein Textfeld (`ui`) |
| `tests/test_efforts.py` | Denktiefe je Modell (Issue #10): die Stufen jedes Modells laut Modellseiten, `EFFORTS` und `PRICES` nennen dieselben Modelle, Reihenfolge der Stufen, Abgleich mit dem Schema der SDKs (`ReasoningEffort`, `OutputConfigParam`, `ThinkingLevel`), Stand in der README, die Liste folgt dem Modell in der Seitenleiste, freie Eingabe (bleibt in der Liste und geht unverändert an die API, bei allen drei Anbietern), Hinweis bei einer Stufe, die das Modell nicht kennt, Eingaben übernehmen und Anbieterwechsel |
| `tests/test_costs.py` | Kosten eines Laufs und Preisdatei (Issue #39): `conf/prices.toml` lesen (Preise ändern und Modelle ergänzen, Stufen und Preisstände, großzügig gelesene Namen und Daten, jeder Fehlerfall mit seinem Text, wirkt ohne Neustart), die Rechnung mit von Hand nachgerechneten Beträgen je Anbieter (Cache, Denken, Stufen, Schreiben in den Cache bei Claude nach Lebensdauer, Preisstand des Starttags, Vergleich Batch gegen Hintergrund-Modus bei Gemini, ältere und unsinnige Zeilen), die Texte (ohne `$`), die Anzeige im Tab „Jobs und Ergebnisse“ und in der Seitenleiste (Warnung bei Fehlern in der Datei, neue Modelle in der Combobox) und das Beispiel der Preisdatei in Abschnitt 6.6 (Oberflächentests mit Marker `ui`) |
| `tests/test_copy.py` | Kopierknopf (Issue #35): `plain_text()` mit von Hand abgeleiteten Erwartungen für jede Auszeichnung (Hervorhebungen, Überschriften, Zeilenumbrüche, Listen mit Verschachtelung und lockere Listen, Tabellen, Code, Links und Bilder, Zitate, HTML, Formeln, Leerraum), zwei Eigenschaftstests über viele zufällige Texte mit festem Startwert (kein Wort geht verloren und kein Markdown-Zeichen bleibt, nie ein Fehler), ein Test, der das Skript des Knopfes auf reinen Text festlegt, einer für die einmalige Anmeldung der Komponente und die Oberfläche: ein Knopf je Antwort mit dem Klartext als Daten, keiner bei einem Fehlertext, bei jeder Art von Eintrag, der Schalter „Prompt im Wortlaut“ daneben, lange Antworten, und dass die Antwort nie in den Code der Komponente gerät (Oberflächentests mit Marker `ui`) |
| `tests/test_timeouts.py` | Zeitlimit und Wartefrist (Issue #52): `make_client()` gibt dem Gemini-Client ein Zeitlimit, `upload_file()` gibt nach `FILE_PROCESSING_SECONDS` mit einer Meldung auf (und zählt erst ab dem Ende des Hochladens), und das echte SDK endet bei `files.get`, `files.upload`, `batches.create`, `batches.get` und `interactions.get` gegen einen lokalen Server, der nie antwortet, mit einer Zeitüberschreitung statt zu hängen. Dazu die Oberfläche: Die Meldung nennt den Schritt, das Statusfeld steht auf Fehler |
| `tests/test_network.py` | IPv4 vor IPv6 (Issue #52): `ipv4_first()` ordnet stabil und lässt nichts weg, `prefer_ipv4()` wirkt nur auf die Server aus `IPV4_FIRST_HOSTS` und baut sich nur einmal ein, eine leere Liste schaltet es ab, das Hauptskript ruft es auf |
| `tests/test_logs.py` | Protokoll und Fehlertexte (Issue #52): Datei, Format, Terminal, Wechsel der Datei bei Größe und Ort, ein unbeschreibbarer Ordner, Schlüssel nie im Protokoll (auch nicht im Traceback), `is_timeout()` und `error_text()` für die Fehler aller Bibliotheken, und dass die Abläufe Schritte, Statuswechsel und Fehler schreiben, aber keine Prompts und Dateiinhalte |
| `tests/test_modules.py` | Aufbau des Pakets `aibui`: jedes Modul lässt sich einzeln importieren (keine Importzyklen), keines importiert das Hauptskript, auf Modulebene steht kein Streamlit-Aufruf |
| `tests/test_docs.py` | gleicht die Doku (README und `docs/`) und den Code ab: genannte Funktionen, Konstanten, Schlüssel, Versionen, Testdateien, Module von `aibui`, die Felder von `Entry` und `Row` (gegen die Tabellen in Abschnitt 7). Prüft auch den Aufbau der Doku: Links, Abschnittsnummern und Verweise darauf, Länge der README |
| `tests/test_ci.py` | prüft die GitHub-Actions-Datei: Auslöser, Befehle, Python-Versionen laut README, Rechte |

**Wie getestet wird**

- Die Module von `aibui` werden in jedem Test frisch importiert (Fixture `fresh_package`) und als `app` bereitgestellt (`app.parse_line(...)`: der Name wird in allen Modulen gesucht, `app.modules["history"]` liefert ein Modul selbst). Streamlit-Aufrufe darin laufen im „bare mode“, das ist gewollt.
- Die Oberfläche läuft in Streamlits `AppTest` (`new_app()`): Widgets per `key` ansprechen, Tabs über `at.session_state["view"]` wechseln, Uploads mit `at.file_uploader[0].set_value([(name, bytes, mime)])`.
- Die Comboboxen „Modell“ und „Denktiefe“ haben eine Eigenheit im `AppTest` (Streamlit 1.67): Er rechnet den Zustand einer Selectbox mit der Position des Werts in den Optionen und wirft einen `ValueError`, wenn der Wert fehlt, auch mit `accept_new_options`. Im Browser gibt es das Problem nicht. Darum hängt `type_model()` in `tests/helpers.py` den getippten Text an die Optionen des Test-Elements an (`type_effort()` tut dasselbe für das Feld „Denktiefe“), und `model_field()` und `effort_field()` in `views.py` nehmen den aktuellen Wert immer in die Optionen auf. Wer in einem Test einen Namen außerhalb der Liste in den Session State schreibt, setzt ihn vor dem ersten Lauf oder nimmt `type_model()` bzw. `type_effort()`. Wählt ein Test nach einem Modellwechsel eine Stufe, die erst das neue Modell kennt, lässt er die App zwischen Wechsel und Wahl einmal laufen. Die Prüfung `accept_new_options` und `required` steht im Protokoll des Elements (`box.proto`).
- Dienste ersetzt man mit `FakeGemini(...)` (Logiktests) bzw. `use_fake(...)` (Oberflächentests). `batch_state`, `get_error`, `batch_cached` und `batch_text` bestimmen, was die Batch-API meldet und was in den Ergebnissen steht. Für den Hintergrund-Modus bestimmt `interaction_results` je Interaktion, wie `interactions.get` antwortet (Argumente für `make_interaction` oder eine Exception), `interaction_create_errors` lässt einzelne `create`-Aufrufe scheitern. `name_text` und `name_error` bestimmen, was `models.generate_content` für die Namen antwortet, `name_calls` zeichnet die Aufrufe auf.
- OpenAI ersetzt `FakeOpenAI(...)` (in `test_openai.py` über `use_openai(...)`). `batch_status`, `failing`, `bodies` und `batch_errors` bestimmen, was die Batch API meldet und was in Ausgabe- und Fehlerdatei steht. Oberflächentests für OpenAI starten mit `new_openai_app()`: Der Anbieter ist dann schon gewählt, und die Namensvergabe ist aus (sie nutzt immer Gemini), es wird also nie ein Gemini-Client gebaut. Wer sie testen will, ruft `new_openai_app(auto_name=True)` auf und installiert einen `FakeGemini`.
- Claude ersetzt `FakeClaude(...)` (in `test_claude.py` über `use_claude(...)`). `batch_status`, `failing`, `answers`, `batch_text` und `batch_cached` bestimmen, was die Message Batches API meldet und was in den Ergebnissen steht, `gone` und `expiry` was die Files API über hochgeladene Dateien sagt. Oberflächentests starten mit `new_claude_app()` (wie bei OpenAI ohne Namensvergabe). `real_claude_client(handler)` baut einen echten Client des SDK, dessen HTTP-Anfragen an `handler` gehen: So prüfen Tests, welche Anfragen das SDK wirklich sendet (Pfade, Multipart-Upload, JSON-Rumpf, kein Beta-Header) und ob es echte JSONL-Ergebnisse richtig liest.
- Drive ersetzt `install_drive(...)`: Anmeldung und Dienst sind Fakes, `token.json` liegt dann in `conf/` des Wegwerf-Ordners.

**Ein neuer Test**

```python
from fakes import FakeGemini, install
from helpers import TAB_JOBS, click, new_app, read_history, set_prompts


def test_beispiel(monkeypatch, home):
    install(monkeypatch, FakeGemini(batch_cached=500))
    at = new_app()
    at.run()
    set_prompts(at, "Frage")
    click(at, "Batch starten")
    at.session_state["view"] = TAB_JOBS
    at.run()  # der Jobs-Tab fragt den Batch ab und sichert das Ergebnis
    at.run()
    assert read_history(home)[0]["rows"][0]["cached"] == 500
```

**Regeln für Tests**

1. Keine echten Dienste und kein Netzwerk. Wer den Fake-Client vergisst, bekommt sofort einen Fehler (automatische Fixture).
2. Nie im Projektordner schreiben, immer die Fixture `home` nutzen.
3. Pausen über `fake_time` überspringen, nie mit festem `sleep` warten.
4. Neue Funktion: Test in `test_logic.py`, bei einem Modus in der Datei des Modus (z. B. `test_background.py`). Neue Oberflächenfunktion: ein `ui`-Test. Neue Datei, Konstante, Schlüssel oder Funktion, die die Doku nennt: Doku anpassen, sonst schlägt `test_docs.py` an.
5. Ältere Einträge ohne neue Felder müssen offen bleiben. `test_entries_from_older_versions_still_open` ist das Muster dafür.

**Grenze der Tests.** Sie zeigen, dass die App mit Antworten in der Form des echten SDK richtig umgeht. Sie beweisen nicht, dass Google so antwortet wie `FakeGemini`, OpenAI wie `FakeOpenAI` und Anthropic wie `FakeClaude` (Caching, Limits, Fehlertexte). Das bleibt beim ersten echten Einsatz zu beobachten (Abschnitt 13).

## 9.4 Checkliste vor der Übergabe

- [ ] `pytest` läuft durch (bei reinen Logikänderungen genügt vorab `pytest -m "not ui"`).
- [ ] Neue Funktionen, Anzeigen und Abläufe haben einen Test (9.3), Fehlerfälle und ältere Einträge ohne neue Felder sind abgedeckt.
- [ ] Neue Voreinstellungen, Schlüssel, Funktionen und Dateien stehen in der Doku (Abschnitte 6, 7, 8). `tests/test_docs.py` prüft die wichtigsten Verweise.
- [ ] Es wird nicht behauptet, etwas sei mit der echten API geprüft, wenn es nur simuliert lief (Abschnitt 13).
- [ ] Liegt das Projekt auf GitHub: Der Lauf „Tests“ im Tab „Actions“ ist grün (Abschnitt 9.5).

## 9.5 Tests automatisch auf GitHub (GitHub Actions)

Die Datei `.github/workflows/tests.yml` führt die Testsuite auf GitHub aus, ohne dass man etwas tun muss.

**Wann.** Bei jedem Push, bei jedem Pull Request, auf Knopfdruck (Tab „Actions“ → „Tests“ → „Run workflow“) und einmal pro Woche (montags, 05:17 UTC). Der Wochenlauf ist gewollt: Die Abhängigkeiten stehen als `>=` in `requirements.txt`. Der Wochenlauf meldet, wenn eine neue Version von Streamlit oder eines der SDKs (google-genai, openai, anthropic) etwas bricht.

**Was.** Für jede Python-Version der Matrix (derzeit nur 3.12, die Mindestversion und zugleich die genutzte Version) installiert der Lauf `requirements-dev.txt` und führt `python -m pytest` aus, also dasselbe wie lokal. Es braucht weder API-Key noch Secrets, denn alle Dienste der Anbieter sind in den Tests ersetzt.

**Einrichten.** Der Projektordner muss das Hauptverzeichnis des Repositorys sein, denn dort liegt `.github/`. Repository anlegen, pushen, danach erscheint im Tab „Actions“ der Lauf „Tests“. Ein Badge für die README:

```markdown
![Tests](https://github.com/<benutzer>/<repository>/actions/workflows/tests.yml/badge.svg)
```

**Bewusste Entscheidungen**

- Nur Leserechte (`permissions: contents: read`), keine Secrets, `persist-credentials: false` beim Auschecken.
- Ein neuer Push bricht den noch laufenden Lauf desselben Branches ab (`concurrency`).
- `fail-fast: false`: Enthält die Matrix mehrere Python-Versionen, läuft jede zu Ende, damit man alle Ergebnisse sieht (derzeit steht nur 3.12 darin).
- Die Actions sind an Hauptversionen gebunden (`actions/checkout@v7`, `actions/setup-python@v6`, Stand November 2026). Neue Hauptversionen zieht man von Hand oder per Dependabot nach.

**Pflegen.** Ändert sich die Mindest- oder die genutzte Python-Version in Abschnitt 3, muss die Matrix im Workflow mitziehen, sonst schlägt `tests/test_ci.py` an. Neue Test-Abhängigkeiten gehören in `requirements-dev.txt`, nicht nur in den Workflow.

**Rote Läufe lesen**

- Rot, besonders im Wochenlauf: Das Log im Schritt „Tests ausführen“ lesen. Meist hat eine neue Paketversion etwas gebrochen. Lokal mit `pip install -U streamlit google-genai openai anthropic` bestätigen, dann den Code anpassen oder in `requirements.txt` eine Obergrenze setzen.
- Der Lauf startet gar nicht: meist ein YAML-Fehler. Die Meldung steht im Tab „Actions“. Lokal prüft `tests/test_ci.py` die Datei mit PyYAML.
