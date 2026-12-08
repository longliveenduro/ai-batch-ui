# 5. Kosten sparen: Batch und Caching

Teil der Dokumentation von AI Batch UI, Übersicht in der [README](../README.md#inhalt).

## Carbon-Besonderheiten (laut Google-Doku, Stand 11.11.2026)

Carbon (`gemini-4-carbon`, seit 10.11.2026) und sein Vorgänger Argon haben laut Google dieselbe Schnittstelle, dieselben Denkstufen, dasselbe Kontextfenster und denselben Preis. Der Umstieg ist deshalb nur ein anderer Modellname. Der Unterschied: Carbon verbraucht bei schweren Aufgaben mehr Denk-Token und braucht länger. Die Tabelle gilt für beide Modelle, wo nichts anderes steht. Ältere Verlaufseinträge behalten ihr Modell (z. B. `gemini-4-argon`), „Eingaben übernehmen“ trägt es im Feld „Modell“ wieder ein.

| Thema | Verhalten | Folge in der App |
|---|---|---|
| Modell-ID | `gemini-4-carbon` (Vorgänger: `gemini-4-argon`) | steht in der Liste im Feld „Modell“ (Issue #11) und ist dort als bestes Gemini-Modell vorausgewählt (Issue #45, Kennzeichen `best` in der Modelltabelle) |
| Denktiefe | `thinking_level` ∈ {`low`, `medium`, `high`}, bei Neon und Hydrogen auch `xhigh`. Ohne Angabe gilt `medium` (Neon und Hydrogen: `high`) | Auswahl „Denktiefe“ mit den Stufen des Modells, „Standard“ sendet nichts |
| Denk-Token | zählen zum Limit `max_output_tokens` und werden wie Ausgabe-Token berechnet (Preisseite). Carbon kann mehr davon verbrauchen als Argon. Google empfiehlt ein Limit ab 32.768, zum Sparen die Denktiefe zu senken | Warnung bei `MAX_TOKENS`, Voreinstellungen 32.768 (Batch) und 262.144 (Hintergrund) |
| Explizites Caching | wird für Carbon (wie für Argon) nicht unterstützt, Aufrufe mit `cached_content` entfallen | kein `cached_content` in der App |
| Implizites Caching | automatisch ab 4.096 Token, gecachte Eingabe-Token 95 % günstiger, keine Garantie | Dateien ganz vorn in fester Reihenfolge |
| Batch | JSONL-Datei mit Zeilen `{"key", "request"}`, 50 % des Standardpreises, Ziel 24 Stunden, Ergebnisse 6 Wochen abrufbar | Batch-Modus |
| Batch-Ausgabelimit | 32.768 Token, kein Long Decode (API-Fehler sonst: „max_output_tokens cannot exceed 32768“). Der Batch läuft über `generateContent` (nicht streamend: 32.768 je Anfrage), und die Interactions API, die 65.536 und Long Decode kennt, bietet laut Google noch keinen Batch. Beobachtet bei Argon, für Carbon nennt die Doku keinen anderen Wert (ungeprüft). Prüfen lässt es sich so: `BATCH_MAX_OUT` auf `65536` setzen und einen kleinen Batch starten, lehnt die API ab, erscheint der Fehler schon beim Start | Feld im Batch-Modus begrenzt |
| Ausgabe pro Anfrage | `generateContent`: 32.768 (nicht streamend), 65.536 (streamend). Das SDK setzt automatisch fort (Long Decode), bis 1.048.576 | nicht genutzt: Der Batch bleibt bei 32.768, Long Decode gibt es im Modus „Hintergrund“ |
| Hintergrund (Long Decode) | Interactions API: 65.536 je Interaktion, wenn `background` fehlt oder `max_output_tokens` nicht gesetzt ist (höhere Werte ohne `background=true` lehnt die API mit 400 ab). Mit `background=true` (verlangt `store=true`) und `max_output_tokens` über 65.536 setzen Googles Server die Antwort in Schritten zu je 64K Token fort, bis 1.048.576 minus Eingabe, Laufzeit bis 24 Stunden. Jedes Token jedes Schritts wird berechnet, wiederholte Eingabe ist durch implizites Caching 95 % günstiger. Google bewahrt Interaktionen bei kostenpflichtigen Konten bis zu 55 Tage auf (in AI Studio auf 7, 14, 28 oder 55 Tage einstellbar), bei kostenlosen 1 Tag | Modus „Hintergrund“, Feld bis 1.048.576, Voreinstellung 262.144 (Empfehlung der Doku für schwere Aufgaben) |
| Timeouts | mindestens 15 bis 20 Minuten pro Aufruf empfohlen (Carbon denkt länger als Argon) | nicht nötig: Batch und Hintergrund-Modus warten nicht auf die Antwort, die App legt nur an, fragt ab und bricht ab (im früheren synchronen Modus waren es 25 Minuten) |
| Preis | wie Argon. Standard je 1 Mio. Token: 2 $ Eingabe und 10 $ Ausgabe (inklusive Denk-Token) bis 30.11.2026, ab 01.12.2026 4 $ und 20 $. Batch: die Hälfte | die Kosten-Infobox unter „Modell“ (Abschnitt 4) nennt die Preise für Batch und Hintergrund und kündigt den Wechsel vom 01.12.2026 an |
| Thought Signatures | Modellantwort unverändert in den Verlauf zurückgeben | entfällt: Die App sendet keinen Mehr-Runden-Verlauf mehr, „Gespräch fortsetzen“ schickt den Verlauf als Text (Abschnitt 11) |

## Cache-Strategie der App

Implizites Caching vergleicht den **Anfang (Prefix)** einer Anfrage mit früheren Anfragen. Deshalb gilt in jeder Anfrage dieselbe Reihenfolge:

```text
[Systemanweisung]  [Datei 1] [Datei 2] …  [Prompt]
 ^ stabil           ^ immer gleiche Reihenfolge, ganz vorn      ^ variabel, ganz hinten
```

- Nichts Variables (Zeitstempel, IDs, Prompt-Text) vor die Dateien setzen.
- Andere Dateimenge oder -reihenfolge, andere Systemanweisung oder anderes Modell ergeben einen anderen Prefix und damit keine Treffer.
- Hochgeladene Dateien werden über ihren SHA-256 in `data/pdf_files.json` gemerkt, damit dieselbe Datei-Referenz (URI) auch nach einem Neustart benutzt wird, solange die Files API sie noch hält (derzeit 48 Stunden). Ob Google intern Dateiinhalt oder Datei-Referenz vergleicht, ist nicht dokumentiert. Eine gleiche Referenz ist der sicherere Weg.
- **Batch** läuft asynchron, die Verarbeitungszeitpunkte bestimmt Google. Zu implizitem Caching im Batch steht in der Doku nichts. Die Batch-Doku nennt Caching dort nur über `cached_content` (explizit, bei Carbon nicht möglich).
- **Hintergrund** startet alle Prompts gleichzeitig. Ein Cache-Treffer für die Dateien ist deshalb weniger wahrscheinlich, weil keine erste Anfrage den Cache vorher füllt. Bei Long Decode zählt `total_input_tokens` die Eingabe jedes 64K-Schritts erneut mit (vor allem als Cache-Token) und ist deshalb viel größer als der Kontext. Für dessen Größe gilt: Token der Dateien plus Denk- plus Ausgabe-Token.
- Sicher sparen lässt sich nur, wenn die Datei gar nicht mehrfach gesendet wird (mehrere Fragen in einem Prompt) oder mit explizitem Caching. Das kennen Carbon und Argon nicht, und bei Claude (Kästchen „Prompt-Cache“, siehe unten) ist der Gewinn in einem Batch nicht garantiert. Mehrere Fragen in einem Prompt sind in der App nicht eingebaut.

## Beobachtung aus der Praxis

Erster echter Batch (19.10.2026, noch mit Argon): 3 Prompts, 1 PDF, je rund 80.260 Eingabe-Token, Denk-Token 2.188 bis 3.359, Ausgabe-Token 1.133 bis 1.827. **Cache-Token: überall 0.** Das deckt sich mit der Annahme, dass Batch bei Argon keine verlässlichen impliziten Treffer liefert. Für Carbon liegt noch keine eigene Beobachtung vor. Ob die API das Feld in Batch-Ergebnissen unter anderem Namen führt, lässt sich im einklappbaren `usage`-JSON jeder Antwort prüfen (die App liest `cachedContentTokenCount`, `cached_content_token_count`, `totalCachedTokens`, `total_cached_tokens`).

Erster Carbon-Batch (12.11.2026, der Eintrag aus Issue #19): Denktiefe `high`, max. 32.768 Ausgabe-Token, Eingabe 32.407 Token. Ergebnis: `finishReason: MAX_TOKENS` mit 32.765 Denk- und nur 3 Ausgabe-Token, also keine Antwort: Carbon hat das gesamte Limit mit Denken verbraucht. Abhilfe: Modus „Hintergrund“ mit höherem Limit (Long Decode) oder eine niedrigere Denktiefe.

## OpenAI-Besonderheiten (laut OpenAI-Doku, Stand 10.11.2026)

| Thema | Verhalten | Folge in der App |
|---|---|---|
| Schnittstelle | Die App nutzt nur die Responses API (Batch-Endpunkt `/v1/responses`). Sie nimmt `reasoning` und Dateien als `file_id` entgegen | `OPENAI_ENDPOINT` |
| Batch | JSONL-Datei mit Zeilen `{"custom_id", "method", "url", "body"}`, 50 % des Standardpreises, Fenster `24h`. Eine Batch-Datei darf nur Anfragen an **ein** Modell enthalten, höchstens 50.000 Anfragen und 200 MB | Batch-Modus, ein Modell je Batch |
| Warteschlangenlimit | OpenAI begrenzt je Modell und Kontostufe die Summe der Token aller eingereihten Batches. Eine lange Datei zählt in jedem Prompt voll mit. Überschreitet ein Batch das Limit, endet er mit `failed` | Der Fehlertext (typisch `token_limit_exceeded`) steht im Eintrag |
| Dokumente und Text | Files API mit Zweck `user_data`, in der Anfrage als `input_file` mit `file_id`. Pro Datei unter 50 MB, zusammen höchstens 50 MB je Anfrage. Außer bei PDFs liest das Modell nur den Text (Bilder und Diagramme in Word- oder PowerPoint-Dateien gehen verloren), von Tabellen je Blatt nur die ersten 1.000 Zeilen | `upload_file_openai()`, `openai_file_part()` |
| Bilder | Files API mit Zweck `vision`, in der Anfrage als `input_image` mit `file_id` (`.png`, `.jpg`, `.jpeg`, `.webp`). `detail` wird nicht gesetzt (`auto`) | `upload_file_openai()`, `openai_file_part()` |
| Audio und Video | nimmt die App bei OpenAI nicht an: Die Dokumentation zu Dateieingaben kennt dafür keine Typen | `check_files()` sperrt den Start |
| PDF-Token | OpenAI schickt Text **und** Seitenbilder des PDFs ans Modell, das erhöht die Eingabe-Token. `detail` (`auto`, `low`, `high`) steuert die Bildverarbeitung. `auto` bedeutet bei GPT-5.6 und neuer `high`, bei älteren Modellen `low` | `detail` wird nicht gesetzt (Idee in Abschnitt 11) |
| Denktiefe | `reasoning.effort` mit `none`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max`. Welche Stufen ein Modell kennt, ist verschieden (`gpt-6-astra` kennt kein `none`) | Auswahl „Denktiefe“ mit den Stufen des Modells (Abschnitt 6.7), „Standard“ sendet nichts. Die API lehnt unpassende Stufen ab, ein Hinweis unter dem Feld warnt davor |
| Denk-Token | zählen zu `max_output_tokens` und sind in `output_tokens` enthalten (`output_tokens_details.reasoning_tokens`) | `parse_openai_line()` trennt sie ab |
| Caching | automatisch ab 1.024 Token bei gleichem Prefix, ohne Parameter. Bei GPT-5.6 und neuer wird das Schreiben in den Cache gesondert berechnet (`cache_write_tokens` in den Nutzungsdaten) | Dateien ganz vorn. Spalte „Cache“ = `cached_tokens` |
| Dateien bei OpenAI | `user_data`-Dateien bleiben bis zum Löschen, wenn man keinen Ablauf setzt (mit Ablauf: 1 Stunde bis 30 Tage) | Ablauf nach 3 Tagen (`OPENAI_FILE_TTL`) |
| Ergebnisse | `output_file_id` (Antworten) und `error_file_id` (fehlgeschlagene Anfragen). Bei `expired` und `cancelled` liegen dort die bis dahin fertigen Antworten und die übrigen Fehler | `fetch_openai_batch()` liest beide Dateien |

Die **Cache-Strategie** (Reihenfolge `[Systemanweisung] [Datei 1] [Datei 2] … [Prompt]`) gilt bei OpenAI genauso: Die Anfragen eines Batches laufen in unbestimmter Reihenfolge und Zeit, ob und wie oft sie Treffer bekommen, ist unbekannt. Die Preise für Eingabe, Cache-Lesen und Cache-Schreiben stehen je Modell auf der OpenAI-Preisseite.

## Claude-Besonderheiten (laut Anthropic-Doku, Stand 18.11.2026)

| Thema | Verhalten | Folge in der App |
|---|---|---|
| Schnittstelle | Message Batches API: je Prompt eine Anfrage `{"custom_id", "params"}`, `params` sind die Parameter der Messages API. Das SDK nimmt eine Liste, keine JSONL-Datei. `custom_id` erlaubt 1 bis 64 Zeichen aus Buchstaben, Ziffern, `_` und `-` | `start_claude_batch()` und `claude_request()`. Die App legt dieselben Zeilen zur Kontrolle in `data/requests_claude_<unixzeit>.jsonl` ab. Schlüssel `prompt-1`, `prompt-2`, … |
| Batch | 50 % des Standardpreises, höchstens 100.000 Anfragen oder 256 MB je Batch, die meisten Batches enden innerhalb einer Stunde, Anfragen, die nach 24 Stunden noch offen sind, verfallen (`expired`). Die Ergebnisse bleiben 29 Tage nach dem Anlegen abrufbar | Batch-Modus. Die App sichert die Ergebnisse lokal, sobald der Batch endet |
| Ergebnisse | Erst wenn der Batch endet (`processing_status` `ended`), je Anfrage als `succeeded`, `errored`, `canceled` oder `expired`. Die Reihenfolge entspricht nicht der der Anfragen, es zählt `custom_id`. Die Parameter prüft die API erst am Ende, ein falscher Wert erscheint deshalb als `errored` je Anfrage | `fetch_claude_batch()` lädt die Ergebnisse, `parse_claude_line()` macht Zeilen daraus, `sort_rows()` ordnet sie nach der Nummer |
| Abbruch | Der Batch geht auf `canceling` und endet dann. Anfragen, die noch nicht begonnen hatten, sind `canceled`. Abgebrochene, abgelaufene und fehlgeschlagene Anfragen werden nicht berechnet | „Batch abbrechen“ (`cancel_batch()`) |
| Denktiefe | `output_config.effort` mit `low`, `medium`, `high`, `xhigh`, `max`. Ohne Angabe gilt die Voreinstellung des Modells (`high`, bei Opus 5.5 und Haiku 5.5 `medium`). Die aktuellen Modelle denken adaptiv, ein `thinking`-Parameter ist nicht nötig. Die vier aktuellen Modelle kennen alle fünf Stufen, ältere nicht alle (`xhigh` fehlt etwa bei Opus 4.6 und Sonnet 4.6) | Auswahl „Denktiefe“ mit den Stufen des Modells (Abschnitt 6.7), „Standard“ sendet nichts. Die API lehnt unpassende Stufen je Anfrage ab |
| Denk-Token | zählen zu `max_tokens` und werden als Ausgabe-Token berechnet, auch wenn der Denktext nicht zurückkommt. `usage.output_tokens_details.thinking_tokens` nennt ihren Anteil | `parse_claude_line()` trennt sie ab |
| Ausgabelimit | `max_tokens` ist Pflicht. Die aktuellen Modelle erlauben bis 128.000, im Batch bei einigen Modellen mit einem Beta-Header (`output-300k-2026-03-24`) bis 300.000 | Feld bis 128.000 (`CLAUDE_MAX_OUT`, Voreinstellung 32.768). Den Beta-Header setzt die App nicht (Abschnitt 11) |
| Dokumente, Text und Bilder | Files API (ohne Beta-Header), in der Anfrage als `file_id`: PDF und `text/plain` als `document`-Block, Bilder als `image`-Block. Word, PowerPoint und Excel liest Claude nicht als Dokument. Dateinamen müssen 1 bis 255 Zeichen lang sein und dürfen u. a. weder `:` noch `?` noch `*` noch Schrägstriche enthalten | `upload_file_claude()`, `claude_file_part()`, `claude_mime()`, `claude_filename()`. `check_files()` sperrt Office-Dateien, Audio und Video |
| Dateien bei Anthropic | Mit `expires_in_seconds` lässt sich eine Lebensdauer von 1 Stunde bis 90 Tagen setzen. Die Metadaten einer abgelaufenen Datei liefert die API noch eine Weile, die Datei selbst nicht mehr | Ablauf nach 3 Tagen (`CLAUDE_FILE_TTL`). Eine gemerkte Datei wird nur wiederverwendet, wenn sie noch mindestens 26 Stunden lebt (`CLAUDE_FILE_MIN_LEFT`), denn ein Batch läuft bis zu 24 Stunden (`file_alive()`) |
| Caching | nur explizit: `cache_control` auf einem Block markiert den Prefix bis dorthin (Reihenfolge Systemanweisung, dann Nachrichten). Lebensdauer 5 Minuten (Voreinstellung) oder 1 Stunde (`ttl`). Schreiben kostet das 1,25-fache (5 Minuten) bzw. das Doppelte (1 Stunde) des Eingabepreises, Lesen höchstens ein Zehntel. Die Mindestlänge liegt je nach Modell zwischen 512 und 4.096 Token, Kürzeres wird nicht gecacht. Anthropic rät bei Batches zur 1 Stunde und nennt Trefferquoten von 30 bis 98 % | Kästchen „Dateien im Prompt-Cache halten (1 Stunde)“ (`CLAUDE_CACHE_TTL`): Die Marke sitzt auf der letzten Datei jeder Anfrage |
| Eingabe-Token | `input_tokens` zählt nur Token ohne Cache, dazu kommen `cache_read_input_tokens` und `cache_creation_input_tokens` | Spalte „Eingabe“ = Summe, „Cache“ = gelesen |
| Abschlussgründe | `end_turn`, `max_tokens`, `refusal`, `model_context_window_exceeded` u. a. | `STOP`, `MAX_TOKENS`, sonst in Großbuchstaben (Abschnitt 4) |

Die **Cache-Strategie** (Reihenfolge `[Systemanweisung] [Datei 1] [Datei 2] … [Prompt]`) gilt bei Claude genauso, nur dass Claude den Prefix nicht von selbst vergleicht: Die Marke auf der letzten Datei sagt, bis wohin er gilt. Der Prompt steht dahinter und darf sich unterscheiden.

**Wann lohnt sich der Prompt-Cache?** Die Anfragen eines Batches laufen gleichzeitig, und ein Eintrag steht erst zur Verfügung, wenn die erste Antwort begonnen hat. Eine Anfrage, die nicht trifft, schreibt den Cache selbst und zahlt dafür den Aufschlag. Das ist eine eigene Rechnung, keine Angabe von Anthropic: Mit Aufschlag 2 (1 Stunde) und Lesefaktor 0,1 kosten die Dateien bei N Prompts ohne Cache das N-fache ihres Eingabepreises F. Mit Cache sind es 2·F für die erste Anfrage plus für jede weitere p·0,1·F bei einem Treffer und 2·F bei einem Fehlversuch (p ist der Anteil der Treffer). Gleichstand gibt es bei N = 3 ab p ≈ 0,8, bei N = 10 ab p ≈ 0,6 und bei N = 20 ab p ≈ 0,55. Bei einem einzelnen Prompt kostet der Cache immer das Doppelte. Darum ist das Kästchen aus, solange man es nicht anschaltet, und es lohnt sich erst bei vielen Prompts zu denselben Dateien. Ob die Treffer tatsächlich zustande kommen, zeigt die Spalte „Cache“ der Ergebnisse (und im rohen `usage` `cache_creation_input_tokens`).
