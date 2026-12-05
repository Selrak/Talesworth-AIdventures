"""Build the animated progress page (one dot per benchmark trial, one frame per GA version).

Usage:
    python bench_progress.py OUT.html

VERSIONS lists the measured versions in order; append a line after each new benchmark.
"""
import json
import math
import statistics
import sys
from pathlib import Path

RESULTS = Path(__file__).with_name("bench_results")
# Main target: 90% of the trials of every level within 5 s in the GUI. The GUI spreads simulations on
# all cores; measured GUI time = 0.15-0.27 x single-core CPU time of the benchmark, so we use 0.2.
TARGET_GUI_S = 5.0
GUI_RATIO = 0.2

# (short label, long label, result file, note, files overlaid on top for some levels)
VERSIONS = [
    ("R0", "Origine, sans limite de temps", "baseline.json",
     "Plafond 2000 générations, aucune limite de temps.", None),
    ("R0 · 60 s", "Origine, règle des 60 s", "baseline_60s.json",
     "Mêmes essais, tout essai de plus de 60 s compte comme un échec.", None),
    ("M1", "Détection de boucle", "loopdetect.json",
     "Arrêt d'une simulation dès que l'état du jeu se répète.", None),
    ("M3", "Copies rapides", "m3_fastcopy.json",
     "Copie de la carte et des génomes sans copy.deepcopy. Limite en temps CPU.", None),
    ("M5", "Cache des simulations", "m3_fastcopy.json",
     "Niveaux 21, 27, 28 mesurés ; les autres sont identiques à M3 par construction.",
     ["m5_cache_worst3.json"]),
    ("M6", "Mutation locale", "m6_local.json",
     "Une mutation sur deux déplace l'objet vers une case à 2 pas ou moins.", None),
    ("M7", "Redémarrage après 120 générations sans progrès", "m7_restart120.json",
     "Toute la population, élites comprises, repart de zéro quand le meilleur score stagne.", None),
    ("M9", "Simulation plus rapide", "m9_fastsim.json",
     "Regard vers les sacs sauté sans sac, signature d'état précalculée, moteur réutilisé.", None),
    ("M10", "Réinitialisation partielle de la carte", "m10_fastreset.json",
     "Entre deux parties, seules les cases qu'une partie peut modifier sont restaurées.", None),
]


def load(name):
    return json.loads((RESULTS / name).read_text())


def build():
    names, versions = {}, []
    for short, long, fname, note, overlays in VERSIONS:
        data = load(fname)
        cpu_note = 'cpu' not in data['results'][0]
        trials = {(r['level'], r['trial']): r for r in data['results']}
        for ov in overlays or []:
            for r in load(ov)['results']:
                trials[(r['level'], r['trial'])] = r
        for row in data['summary']:
            names[row['level']] = row['name']
        pts = [[l, t, r['generations'], 1 if r['solved'] else 0, round(r.get('cpu', r['time']) * GUI_RATIO, 3)]
               for (l, t), r in sorted(trials.items())]
        per_level = {}
        for l, t, g, ok, _ in pts:
            per_level.setdefault(l, []).append(g)
        stats = {l: [statistics.mean(v), statistics.stdev(v) if len(v) > 1 else 0.0] for l, v in per_level.items()}
        p90s = {}
        for l in per_level:
            ts = sorted(p[4] if p[3] else math.inf for p in pts if p[0] == l)
            p90s[l] = ts[max(0, math.ceil(0.9 * len(ts)) - 1)]
        in_target = sum(1 for v in p90s.values() if v <= TARGET_GUI_S)
        overall = statistics.mean(m for m, s in stats.values())
        worst = max(stats, key=lambda l: stats[l][0])
        fails = sum(1 for p in pts if not p[3]) / len(pts)
        versions.append({'short': short, 'long': long, 'note': note, 'points': pts,
                         'stats': {str(l): [round(m, 1), round(s, 1)] for l, (m, s) in stats.items()},
                         'overall': round(overall, 1), 'worst': worst, 'fails': round(fails, 3),
                         'p90': {str(l): (None if v == math.inf else round(v, 3)) for l, v in p90s.items()},
                         'in_target': in_target, 'cpu_note': cpu_note})
    levels = sorted(names)
    return {'levels': levels, 'names': {str(l): names[l] for l in levels}, 'versions': versions,
            'target': TARGET_GUI_S, 'ratio': GUI_RATIO}


PAGE = (Path(__file__).with_name("bench_progress_template.html")).read_text(encoding="utf-8")


def main():
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "progress.html")
    out.write_text(PAGE.replace("__DATA__", json.dumps(build(), separators=(',', ':'))), encoding='utf-8')
    print(f"wrote {out} ({out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
