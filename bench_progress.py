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

# Measured versions in chronological order: (short label, long label, base result file, note,
# files overlaid on top for the levels they measured, kind). kind 'commit' = adopted version,
# 'rejected' = tried and not adopted (shown with "Afficher les régressions"). An attempt measured on
# a few levels keeps the base version's results for the other levels.
M5_BASE = ["m5_cache_worst3.json"]
VERSIONS = [
    ("R0", "Origine, sans limite de temps", "baseline.json",
     "Plafond 2000 générations, aucune limite de temps.", None, 'commit'),
    ("R0 · 60 s", "Origine, règle des 60 s", "baseline_60s.json",
     "Mêmes essais, tout essai de plus de 60 s compte comme un échec.", None, 'commit'),
    ("M1", "Détection de boucle", "loopdetect.json",
     "Arrêt d'une simulation dès que l'état du jeu se répète.", None, 'commit'),
    ("M2 · p5", "Distance par les couloirs (poids 5)", "loopdetect.json",
     "Rejeté. Niveau 27 mesuré seul ; les autres niveaux reprennent M1.", ["exp_m2_w5.json"], 'rejected'),
    ("M2 · p50", "Distance par les couloirs (poids 50)", "loopdetect.json",
     "Rejeté. Niveau 27 mesuré seul ; les autres niveaux reprennent M1.", ["exp_m2_w50.json"], 'rejected'),
    ("M3", "Copies rapides", "m3_fastcopy.json",
     "Copie de la carte et des génomes sans copy.deepcopy. Limite en temps CPU.", None, 'commit'),
    ("M4", "Timeout traité comme une mort ordinaire", "m3_fastcopy.json",
     "Rejeté. Niveaux 21, 27, 28 mesurés ; les autres reprennent M3.", ["exp_m4.json"], 'rejected'),
    ("M5", "Cache des simulations", "m3_fastcopy.json",
     "Niveaux 21, 27, 28 mesurés ; les autres sont identiques à M3 par construction.", M5_BASE, 'commit'),
    ("M5 · gène", "Mutation gène par gène", "m3_fastcopy.json",
     "Rejeté. Niveaux 21, 27, 28 mesurés ; les autres reprennent M5.", M5_BASE + ["exp_m5_pergene_worst3.json"], 'rejected'),
    ("M6", "Mutation locale", "m6_local.json",
     "Une mutation sur deux déplace l'objet vers une case à 2 pas ou moins.", None, 'commit'),
    ("M6 · t0,5", "Taux de mutation de base 0,5", "m6_local.json",
     "Rejeté. Niveaux 21, 27, 28 mesurés ; les autres reprennent M6.", ["exp_m7_rate0.5.json"], 'rejected'),
    ("M6 · t0,7", "Taux de mutation de base 0,7", "m6_local.json",
     "Rejeté. Niveaux 21, 27, 28 mesurés ; les autres reprennent M6.", ["exp_m7_rate0.7.json"], 'rejected'),
    ("M7 · r60", "Redémarrage après 60 générations", "m7_restart60.json",
     "Rejeté. Tous les niveaux mesurés.", None, 'rejected'),
    ("M7", "Redémarrage après 120 générations sans progrès", "m7_restart120.json",
     "Toute la population, élites comprises, repart de zéro quand le meilleur score stagne.", None, 'commit'),
    ("M7 · r200", "Redémarrage après 200 générations", "exp_m7_restart200_full.json",
     "Rejeté. Tous les niveaux mesurés.", None, 'rejected'),
    ("M8 · 1pt", "Gènes rangés + croisement en un point", "exp_m8_onepoint_full.json",
     "Rejeté. Tous les niveaux mesurés.", None, 'rejected'),
    ("M8 · unif", "Gènes rangés + croisement uniforme", "m7_restart120.json",
     "Rejeté. Niveaux 21, 23, 27, 28 mesurés ; les autres reprennent M7.", ["exp_m8_order_uniform.json"], 'rejected'),
    ("M8 · mix", "Gènes rangés + croisement mélangé", "m7_restart120.json",
     "Rejeté. Niveaux 21, 23, 27, 28 mesurés ; les autres reprennent M7.", ["exp_m8_order_mixed.json"], 'rejected'),
    ("M9", "Simulation plus rapide", "m9_fastsim.json",
     "Regard vers les sacs sauté sans sac, signature d'état précalculée, moteur réutilisé.", None, 'commit'),
    ("M10", "Réinitialisation partielle de la carte", "m10_fastreset.json",
     "Entre deux parties, seules les cases qu'une partie peut modifier sont restaurées.", None, 'commit'),
    ("M10 · 30", "M10 remesuré sur 30 essais par niveau", "m10_t30.json",
     "Même code que M10, 30 essais par niveau (au plus 3 lents) : mesure de contrôle, plus sévère.", None, 'rejected'),
    ("M10 · p100", "Population de 100 (30 essais)", "exp_m11_pop100_t30.json",
     "Rejeté. Égalité sur la cible (24/27), moyenne moins bonne.", None, 'rejected'),
    ("M11 · dbl", "Enfants en double remplacés (30 essais)", "m10_t30.json",
     "Rejeté. Niveaux 21, 27, 28 mesurés ; les autres reprennent M10 à 30 essais.", ["exp_m11_dedup.json"], 'rejected'),
    ("M11 · t3", "Tournoi de 3 (30 essais)", "m10_t30.json",
     "Rejeté. Niveaux 21, 27, 28 mesurés ; les autres reprennent M10 à 30 essais.", ["exp_m11_tourn3.json"], 'rejected'),
    ("M11 · l75", "Mutation locale 3 fois sur 4 (30 essais)", "exp_m11_local75_t30.json",
     "Non concluant : 25/27 ici mais 24/27 sur un autre jeu de graines, comme M10.", None, 'rejected'),
    ("M10 · r60", "Redémarrage après 60 générations (sur M10)", "exp_m11_restart60.json",
     "Rejeté. Tous les niveaux mesurés.", None, 'rejected'),
    ("M10 · r80", "Redémarrage après 80 générations (sur M10)", "exp_m11_restart80.json",
     "Rejeté. Tous les niveaux mesurés.", None, 'rejected'),
]


def load(name):
    return json.loads((RESULTS / name).read_text())


def build():
    names, versions = {}, []
    for short, long, fname, note, overlays, kind in VERSIONS:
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
                         'in_target': in_target, 'cpu_note': cpu_note, 'kind': kind})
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
