"""Zeigt die Radon-Werte aus tests/test_complexity.py und wie viel Luft bis zu den Grenzen bleibt.

Aufruf (im Projektordner): python scripts/complexity_report.py [Ordner mit src/ und tests/, Standard: .]
Beispiel für den Vorher-Nachher-Vergleich:
git worktree add /tmp/base main; python scripts/complexity_report.py /tmp/base
"""
import re
import sys
from pathlib import Path

from radon.complexity import cc_rank, cc_visit
from radon.metrics import mi_rank, mi_visit

root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
limits = dict(re.findall(r"^(MAX_BLOCK_CC|MAX_AVERAGE_CC|MAX_MODULE_AVERAGE_CC|MIN_MI) = (\d+)",
                         (root / "tests/test_complexity.py").read_text("utf-8"), re.M))
limits = {k: int(v) for k, v in limits.items()}
files = sorted((root / "src").rglob("*.py"))
per_file = {f.relative_to(root).as_posix(): cc_visit(f.read_text("utf-8")) for f in files}
blocks = [(rel, b) for rel, bs in per_file.items() for b in bs]

top = sorted(blocks, key=lambda x: -x[1].complexity)[:8]
overall = sum(b.complexity for _, b in blocks) / len(blocks)
module_avgs = {rel: sum(b.complexity for b in bs) / len(bs) for rel, bs in per_file.items() if bs}
worst_module = max(module_avgs, key=module_avgs.get)
mis = {f.relative_to(root).as_posix(): mi_visit(f.read_text("utf-8"), multi=True) for f in files}
worst_mi = min(mis, key=mis.get)

print(f"Stand: {root}")
print(f"Einzelblock   höchste Komplexität {top[0][1].complexity} (Grenze {limits['MAX_BLOCK_CC']}, "
      f"Note {cc_rank(top[0][1].complexity)})")
for rel, b in top:
    print(f"    {b.complexity:3d} {cc_rank(b.complexity)}  {rel}:{b.lineno} {b.fullname}")
print(f"Gesamt        Durchschnitt {overall:.2f} (Grenze {limits['MAX_AVERAGE_CC']}, Note {cc_rank(overall)})")
print(f"Modul         schlechtester Durchschnitt {module_avgs[worst_module]:.2f} in {worst_module} "
      f"(Grenze {limits['MAX_MODULE_AVERAGE_CC']}, Note {cc_rank(module_avgs[worst_module])})")
print(f"Wartbarkeit   niedrigster MI {mis[worst_mi]:.2f} in {worst_mi} "
      f"(Grenze {limits['MIN_MI']}, Note {mi_rank(mis[worst_mi])})")
