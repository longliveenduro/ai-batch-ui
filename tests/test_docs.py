"""Prüft, dass die Doku (README und docs/) und der Code zusammenpassen, damit sie nicht still veraltet."""
import re

from helpers import DOC_FILES, DOCS_DIR, PACKAGE_DIR, README_FILE, ROOT, SOURCE_FILES, docs_text

DOCS = docs_text()  # README und alle Dateien in docs/ als ein Text: Die Abschnitte 2 und 4 bis 14 stehen in docs/
README = README_FILE.read_text("utf-8")
APP = "\n".join(p.read_text("utf-8") for p in SOURCE_FILES)  # Hauptskript und alle Module von aibui
TEST_FILES = sorted((ROOT / "tests").glob("*.py"))
TESTS_SOURCE = "\n".join(p.read_text("utf-8") for p in TEST_FILES)
README_MAX_BYTES = 16 * 1024  # die README ist der kurze Einstieg: Was darüber hinausgeht, gehört nach docs/

# Namen, die die Doku erwähnt, die aber aus Bibliotheken oder dem Python-Kern stammen
EXTERNAL_FUNCTIONS = {"generate_content", "create", "count_tokens", "model_dump", "exec", "get", "setdefault", "tabs",
                      "fragment", "rerun", "run", "set_value", "from_file", "getattr", "compile", "split", "join",
                      "resolve", "mkdir", "read_text", "write_text", "glob", "upload", "download", "cancel"}
EXTERNAL_CONSTANTS = {"GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "AI_BATCH_UI_HOME", "MAX_TOKENS", "STOP", "SAFETY", "RUNNING",
                      "DONE", "FAILED", "CANCELLED", "INTERRUPTED", "PENDING", "STREAMLIT_LOGGER_LEVEL",
                      "GEMINI_UI_HOME"}  # alter Name von AI_BATCH_UI_HOME, steht nur im Hinweis zur Umbenennung (Issue #18)


def defined_functions(source):
    return set(re.findall(r"^\s*(?:def|class) ([A-Za-z_][A-Za-z_0-9]*)", source, flags=re.M))


def headings(text):
    """Überschriften eines Markdown-Texts als (Ebene, Text). Zeilen in Codeblöcken zählen nicht, dort stehen
    Kommentare mit #."""
    found, in_code = [], False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_code = not in_code
        elif not in_code and (match := re.match(r"(#{1,6}) (.+)", line)):
            found.append((len(match.group(1)), match.group(2).strip()))
    return found


def doc_with(heading):
    """Text der einen Datei der Doku, in der die Überschrift steht."""
    found = [p.read_text("utf-8") for p in DOC_FILES
             if any(title == heading for _, title in headings(p.read_text("utf-8")))]
    assert len(found) == 1, f"Die Überschrift „{heading}“ steht nicht in genau einer Datei der Doku"
    return found[0]


def test_functions_named_in_the_readme_exist():
    named = set(re.findall(r"`([A-Za-z_][A-Za-z_0-9]*)\(", DOCS))
    unknown = sorted(n for n in named - EXTERNAL_FUNCTIONS if n not in defined_functions(APP + TESTS_SOURCE))
    assert not unknown, f"In der Doku genannt, im Code nicht (mehr) vorhanden: {unknown}"


def test_constants_named_in_the_readme_exist():
    named = set(re.findall(r"`([A-Z][A-Z_]{3,})`", DOCS))
    unknown = sorted(n for n in named - EXTERNAL_CONSTANTS
                     if not re.search(rf"^{n}\s*=", APP + "\n" + TESTS_SOURCE, flags=re.M))
    assert not unknown, f"In der Doku genannt, im Code nicht (mehr) definiert: {unknown}"


def test_session_and_widget_keys_in_the_readme_exist_in_the_code():
    heading = "Session-State- und Widget-Schlüssel"
    rest = doc_with(heading).split(f"## {heading}")[1]
    section = re.split(r"\n#{1,2} ", rest, maxsplit=1)[0]  # bis zur nächsten Überschrift (gleiche oder höhere Ebene)
    keys = set()
    for line in section.splitlines():
        match = re.match(r"\|\s*((?:`[^`]+`(?:,\s*)?)+)\s*\|", line)
        if match:
            keys |= {k.replace("<name>", "") for k in re.findall(r"`([^`]+)`", match.group(1))}
    assert {"view", "mode", "sel", "raw"} <= keys, "Tabelle der Schlüssel nicht gefunden oder unvollständig"
    # Schlüssel dürfen im Code auch zusammengesetzt sein (z. B. "label_" + Art): dann genügt das Präfix bis zum letzten "_"
    unknown = sorted(k for k in keys if f'"{k}' not in APP and f'"{k.rsplit("_", 1)[0]}_' not in APP)
    assert not unknown, f"In der Doku genannte Schlüssel fehlen im Code: {unknown}"


def test_the_field_tables_in_section_7_list_exactly_the_fields_of_Entry_and_Row(app):
    """Abschnitt 7 beschreibt jedes Feld einmal. Die Namen stehen in den Tabellen und in den Typen in records.py."""
    for heading, type_ in (("Felder eines Eintrags", app.Entry), ("Felder einer Ergebniszeile", app.Row)):
        rest = doc_with(heading).split(f"### {heading}")[1]
        section = re.split(r"\n#{1,3} ", rest, maxsplit=1)[0]  # bis zur nächsten Überschrift (gleiche oder höhere Ebene)
        named = []
        for line in section.splitlines():
            match = re.match(r"\|\s*((?:`[^`]+`(?:,\s*)?)+)\s*\|", line)
            if match:
                named += re.findall(r"`([^`]+)`", match.group(1))
        assert named, f"Tabelle „{heading}“ nicht gefunden"
        assert len(named) == len(set(named)), f"In „{heading}“ ist ein Feld doppelt beschrieben"
        fields = set(type_.__annotations__)
        assert set(named) == fields, (f"„{heading}“ (Abschnitt 7) und {type_.__name__} (records.py) nennen nicht "
                                      f"dieselben Felder: nur in der Doku {sorted(set(named) - fields)}, "
                                      f"nur im Typ {sorted(fields - set(named))}")


def test_requirement_versions_are_documented():
    requirements = (ROOT / "requirements.txt").read_text()
    pinned = re.findall(r"^(streamlit|google-genai|openai|anthropic|markdown-it-py)(>=[0-9.]+)", requirements, flags=re.M)
    assert len(pinned) == 5
    for name, version in pinned:
        assert f"{name}{version}" in DOCS, f"{name}{version} aus requirements.txt fehlt in der Doku"


def test_project_files_named_in_the_readme_exist():
    for name in ("src/ai_batch_ui.py", "src/aibui", "requirements.txt", "requirements-dev.txt", "pytest.ini",
                 "README.md", "docs"):
        assert name in DOCS and (ROOT / name).exists(), f"{name} fehlt in der Doku oder im Projekt"


def test_every_package_module_is_described_in_the_readme():
    for path in PACKAGE_DIR.glob("*.py"):
        if path.name != "__init__.py":
            assert f"src/aibui/{path.name}" in DOCS, f"src/aibui/{path.name} wird in der Doku nicht erwähnt"


def test_package_modules_named_in_the_readme_exist():
    named = set(re.findall(r"src/aibui/([A-Za-z_0-9]+\.py)", DOCS))
    assert named, "Keine Module von aibui in der Doku gefunden"
    unknown = sorted(n for n in named if not (PACKAGE_DIR / n).exists())
    assert not unknown, f"In der Doku genannte Module fehlen in src/aibui/: {unknown}"


def test_every_test_module_is_described_in_the_readme():
    for path in TEST_FILES:
        if path.name.startswith("test_") or path.name in ("conftest.py", "fakes.py", "helpers.py"):
            assert path.name in DOCS, f"tests/{path.name} wird in der Doku nicht erwähnt"


# ---------- Aufbau der Doku: README als kurzer Einstieg, die übrigen Abschnitte in docs/ ----------
LINK = re.compile(r"\]\(([^)\s]+)\)")
REFERENCE = re.compile(r"Abschnitt(?:e|en)?\s+(\d+(?:\.\d+)?(?:(?:,\s*|\s+und\s+|\s+bis\s+|\s+oder\s+)\d+(?:\.\d+)?)*)")


def links(text):
    """Ziele aller Markdown-Links, ohne Codeblöcke und ohne Text in Backticks."""
    found, in_code = [], False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_code = not in_code
        elif not in_code:
            found += LINK.findall(re.sub(r"`[^`]*`", "", line))
    return found


def anchors(text):
    """Anker, die GitHub zu den Überschriften bildet: klein, ohne Satzzeichen, Leerzeichen als Bindestrich, ein
    zweiter gleicher Anker bekommt -1 angehängt."""
    seen, found = {}, set()
    for _, title in headings(text):
        base = re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-")
        found.add(base if base not in seen else f"{base}-{seen[base]}")
        seen[base] = seen.get(base, 0) + 1
    return found


def section_numbers():
    """Nummern aller Abschnitte und Unterabschnitte der Doku („6“, „6.6“), aus den Überschriften."""
    numbers = set()
    for path in DOC_FILES:
        for _, title in headings(path.read_text("utf-8")):
            if match := re.match(r"(\d+(?:\.\d+)?)[. ]", title):
                numbers.add(match.group(1))
    return numbers


def test_the_readme_stays_short():
    size = len(README.encode("utf-8"))
    assert size <= README_MAX_BYTES, (
        f"Die README ist {size / 1024:.1f} KiB lang, erlaubt sind {README_MAX_BYTES // 1024} KiB. "
        "Ausführliches gehört nach docs/ (Abschnitt 9.1, Regel 12).")


def test_docs_files_are_named_and_titled_by_their_section_number():
    files = sorted(DOCS_DIR.glob("*.md"))
    assert files, "docs/ enthält keine Dateien"
    for path in files:
        match = re.fullmatch(r"(\d\d)-[a-z0-9-]+\.md", path.name)
        assert match, f"docs/{path.name}: Der Name beginnt mit der Abschnittsnummer, z. B. 04-bedienung.md"
        number = int(match.group(1))
        level, title = headings(path.read_text("utf-8"))[0]
        assert level == 1 and title.startswith(f"{number}. "), (
            f"docs/{path.name} beginnt mit „{title}“, erwartet ist die Überschrift „# {number}. …“")


def test_every_docs_file_is_listed_in_the_table_of_contents_of_the_readme():
    for path in sorted(DOCS_DIR.glob("*.md")):
        assert f"](docs/{path.name})" in README, f"docs/{path.name} fehlt im Inhaltsverzeichnis der README"


def test_sections_are_numbered_without_gaps_or_duplicates():
    numbers = [int(match.group(1)) for level, title in headings(README)
               if level == 2 and (match := re.match(r"(\d+)\. ", title))]  # in der README stehen die Abschnitte 1 und 3
    for path in sorted(DOCS_DIR.glob("*.md")):
        numbers += [int(match.group(1)) for level, title in headings(path.read_text("utf-8"))
                    if level == 1 and (match := re.match(r"(\d+)\. ", title))]
    assert sorted(numbers) == list(range(1, len(numbers) + 1)), f"Abschnittsnummern der Doku: {sorted(numbers)}"


def test_relative_links_in_the_docs_point_to_existing_files_and_headings():
    checked = 0
    for path in DOC_FILES:
        for target in links(path.read_text("utf-8")):
            if re.match(r"[a-z]+:", target):  # http:, https:, mailto: gehören nicht hierher
                continue
            name, _, anchor = target.partition("#")
            destination = (path.parent / name).resolve() if name else path
            assert destination.exists(), f"{path.relative_to(ROOT)}: {target} zeigt auf keine Datei"
            if anchor:
                assert anchor in anchors(destination.read_text("utf-8")), (
                    f"{path.relative_to(ROOT)}: {target} zeigt auf keine Überschrift")
            checked += 1
    assert checked >= 20, f"Nur {checked} Links gefunden: Fehlen das Inhaltsverzeichnis oder die Rückverweise in docs/?"


def test_references_to_sections_name_existing_sections():
    existing = section_numbers()
    assert {"1", "13", "6.6", "9.2"} <= existing, f"Abschnittsnummern nicht gefunden: {sorted(existing)}"
    unknown = []
    for path in [*DOC_FILES, *SOURCE_FILES]:  # die Tests selbst nicht: Ein Testtext darf „Abschnitt 3“ sagen
        for match in REFERENCE.finditer(path.read_text("utf-8")):
            for number in re.findall(r"\d+(?:\.\d+)?", match.group(1)):
                if number not in existing:
                    unknown.append(f"{path.relative_to(ROOT)}: „{match.group(0)}“")
    assert not unknown, f"Verweise auf Abschnitte, die es nicht gibt: {unknown}"
