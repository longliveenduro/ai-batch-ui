"""Prüft die Code-Komplexität des Quelltexts (Issue #83, #92, #93, #128, #129) mit radon und bricht den Build bei zu
hohen Werten.

Grenzwerte:
- Einzelner Block (Funktion, Methode, Klasse): höchstens 10 (Radon-Note B; bei 11 bricht der Build). Die Grenze folgt
  dem höchsten Wert im Code (heute 10: forms.fill_form, logs.setup_logging, openai_batch.fetch_openai_batch,
  providers.refresh und views._show_job_status) und wird nur gesenkt, nie angehoben; Note C beginnt bei 11.
- Gesamtdurchschnitt über alle Blöcke in src/: höchstens 5 (Radon-Note A).
- Moduldurchschnitt je Datei mit Blöcken: höchstens 5 (Radon-Note A).
- Maintainability Index (MI) je Datei in src/: mindestens 20 (Radon-Note A).
"""
from radon.complexity import cc_rank, cc_visit
from radon.metrics import mi_rank, mi_visit

from helpers import ROOT, SOURCE_FILES

MAX_BLOCK_CC = 10
MAX_AVERAGE_CC = 5
MAX_MODULE_AVERAGE_CC = 5
MIN_MI = 20


def _source_blocks():
    """Alle Radon-Blöcke je Quelldatei als (relativer Pfad, Blöcke)."""
    return [(path.relative_to(ROOT).as_posix(), cc_visit(path.read_text("utf-8"))) for path in SOURCE_FILES]


def test_no_block_exceeds_maximum_complexity():
    """Keine Funktion, Methode oder Klasse darf eine Komplexität über 10 haben (Note B bis 10; Note C beginnt bei
    11)."""
    all_blocks = _source_blocks()
    assert any(blocks for _, blocks in all_blocks)
    offenders = [
        f"{rel}:{b.lineno}: {b.fullname} — CC {b.complexity} (Note {cc_rank(b.complexity)}, erlaubt bis {MAX_BLOCK_CC})"
        for rel, blocks in all_blocks
        for b in blocks
        if b.complexity > MAX_BLOCK_CC
    ]
    assert not offenders, "Zyklomatische Komplexität zu hoch:\n" + "\n".join(offenders)


def test_average_complexity_stays_low():
    """Gesamtdurchschnitt (Note A) und Moduldurchschnitt (Note A) bleiben innerhalb der Grenzen."""
    all_blocks = _source_blocks()
    flat = [b for _, blocks in all_blocks for b in blocks]
    assert flat
    overall = sum(b.complexity for b in flat) / len(flat)
    assert overall <= MAX_AVERAGE_CC, (
        f"Durchschnittliche Komplexität {overall:.2f} (Note {cc_rank(overall)}) übersteigt {MAX_AVERAGE_CC}"
    )
    offenders = []
    for rel, blocks in all_blocks:
        if not blocks:
            continue
        avg = sum(b.complexity for b in blocks) / len(blocks)
        if avg > MAX_MODULE_AVERAGE_CC:
            offenders.append(
                f"{rel}: Durchschnitt {avg:.2f} (Note {cc_rank(avg)}, erlaubt bis {MAX_MODULE_AVERAGE_CC})")
    assert not offenders, "Moduldurchschnitt der Komplexität zu hoch:\n" + "\n".join(offenders)


def test_maintainability_index_stays_grade_a():
    """Jede Quelldatei erreicht mindestens Radon-Note A beim Maintainability Index (erfasst auch Top-Level-Code)."""
    offenders = []
    for path in SOURCE_FILES:
        rel = path.relative_to(ROOT).as_posix()
        mi = mi_visit(path.read_text("utf-8"), multi=True)
        if mi < MIN_MI:
            offenders.append(f"{rel}: MI {mi:.2f} (Note {mi_rank(mi)}, mindestens {MIN_MI})")
    assert not offenders, "Maintainability Index zu niedrig:\n" + "\n".join(offenders)
