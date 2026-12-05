"""Benchmark the genetic solver on the original levels.

Runs N independent trials per level, all in parallel (one process per trial, each trial
evaluating its population serially), and reports per level: mean / std of generations to
solve, failure rate, mean simulations (generations x population) and mean wall time.

A trial "solves" a level when the solver returns a winning genome (exit reached, and the gem
collected when the level has one) within the time limit (default 60 s of CPU time of the
trial's process, so machine sleep and core contention do not count; 0 = none). A failure
(generation cap or time limit) counts as GENERATIONS (the cap) in the mean.
"generations" = number of generations evaluated (winning generation index + 1).

Usage:
    python bench_solver.py                       # all valid levels, 10 trials
    python bench_solver.py --levels 15,28 --trials 10
    python bench_solver.py --label baseline      # also saves bench_results/baseline.json
    python bench_solver.py --compare bench_results/baseline.json
"""
import argparse
import math
import contextlib
import io
import json
import os
import random
import statistics
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

# Levels the engine cannot play: 19/25/30 bonus rooms and 33 (no exit, treasure chests, dragon),
# 22/32 (rogue/thief not simulated). See flash_decompress/README.md.
EXCLUDED_LEVELS = {19, 22, 25, 30, 32, 33}
RESULTS_DIR = Path(__file__).with_name("bench_results")
# 5 s in the GUI (pool on 10 cores) ~ 25 s of single-core CPU in this benchmark (measured ratio 0.15-0.27).
TARGET_CPU = 25.0


def level_name(n):
    from original_levels import ORIGINAL_LEVELS
    return ORIGINAL_LEVELS[n - 1][:40].replace('~', '').replace('`', ' ').strip()


def run_trial(level_num, trial, max_gens, time_limit, seed_offset=0):
    """One full solver run, in-process. Returns a result dict."""
    with contextlib.redirect_stdout(io.StringIO()):
        from original_levels import ORIGINAL_LEVELS
        from level import load_as3_level
        from engine import GameEngine
        from genetic_solver import GeneticSolver

        seed = 1000 * level_num + trial + seed_offset
        random.seed(seed)
        level_data = load_as3_level(ORIGINAL_LEVELS[level_num - 1])
        solver = GeneticSolver(GameEngine, level_data)
        if max_gens:
            solver.GENERATIONS = max_gens
        t0, c0 = time.time(), time.process_time()
        genome, gen, cataclysms = solver.solve(log_file_path=os.devnull, parallel=False, quiet=True,
                                               time_limit=time_limit or None)
        elapsed = time.time() - t0
        cpu = time.process_time() - c0
    timed_out = bool(time_limit) and cpu > time_limit
    solved = genome is not None and gen < solver.GENERATIONS and not timed_out
    return {
        'level': level_num, 'trial': trial, 'seed': seed, 'solved': solved, 'timed_out': timed_out,
        'generations': gen + 1 if solved else solver.GENERATIONS,
        'evaluations': solver.evaluations, 'cataclysms': cataclysms,
        'time': elapsed, 'cpu': cpu, 'population': solver.POPULATION_SIZE, 'cap': solver.GENERATIONS,
    }


def p90(values):
    """Smallest value v such that at least 90% of the values are <= v (inf if none)."""
    vals = sorted(values)
    return vals[max(0, math.ceil(0.9 * len(vals)) - 1)]


def summarize(results):
    by_level = {}
    for r in results:
        by_level.setdefault(r['level'], []).append(r)
    rows = []
    for lvl, rs in sorted(by_level.items()):
        gens = [r['generations'] for r in rs]
        rows.append({
            'level': lvl, 'name': level_name(lvl), 'trials': len(rs),
            'mean': statistics.mean(gens), 'std': statistics.stdev(gens) if len(gens) > 1 else 0.0,
            'max': max(gens), 'fail_rate': sum(not r['solved'] for r in rs) / len(rs),
            'mean_evals': statistics.mean(r['evaluations'] for r in rs),
            'mean_time': statistics.mean(r['time'] for r in rs),
            'mean_cpu': statistics.mean(r.get('cpu', r['time']) for r in rs),
            # Main target: the CPU time under which at least 90% of the trials finish (failures = inf).
            'p90_cpu': p90([r.get('cpu', r['time']) if r['solved'] else math.inf for r in rs]),
        })
    return rows


def print_report(rows, previous=None):
    prev = {r['level']: r for r in previous} if previous else {}
    print(f"{'lvl':>3} {'name':36} {'P90cpu':>7} {'mean':>7} {'std':>7} {'max':>5} {'fail':>5} {'sims':>9} {'cpu':>7}"
          + ("   Δmean" if prev else ""))
    for r in rows:
        pc = r.get('p90_cpu', math.inf)
        line = (f"{r['level']:>3} {r['name'][:36]:36} {('inf' if pc == math.inf else f'{pc:.1f}s'):>7}{' ' if pc <= TARGET_CPU else '!'}{r['mean']:7.1f} {r['std']:7.1f} {r['max']:5d} "
                f"{r['fail_rate']:5.0%} {r['mean_evals']:9.0f} {r.get('mean_cpu', r['mean_time']):6.1f}s")
        if r['level'] in prev:
            line += f"  {r['mean'] - prev[r['level']]['mean']:+7.1f}"
        print(line)
    ok = [r for r in rows if r.get('p90_cpu', math.inf) <= TARGET_CPU]
    misses = sorted((r for r in rows if r.get('p90_cpu', math.inf) > TARGET_CPU), key=lambda r: -r.get('p90_cpu', math.inf))
    print(f"\nTarget (90% of trials within {TARGET_CPU:.0f} s CPU ~ 5 s in the GUI): {len(ok)}/{len(rows)} levels; "
          f"misses: {', '.join(str(r['level']) for r in misses) or 'none'}")
    overall = statistics.mean(r['mean'] for r in rows)
    worst = max(rows, key=lambda r: r['mean'])
    print(f"\nOverall mean of level means: {overall:.1f} generations "
          f"(sims {statistics.mean(r['mean_evals'] for r in rows):.0f}, cpu {statistics.mean(r.get('mean_cpu', r['mean_time']) for r in rows):.1f}s)")
    print(f"Worst: level {worst['level']} \"{worst['name']}\" {worst['mean']:.1f} gens (std {worst['std']:.1f}, "
          f"fail {worst['fail_rate']:.0%})")
    if prev:
        prev_overall = statistics.mean(prev[l]['mean'] for l in prev if l in {r['level'] for r in rows})
        print(f"Previous overall on same levels: {prev_overall:.1f}")
    return overall, worst


def main():
    from original_levels import ORIGINAL_LEVELS
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--levels', help='comma-separated level numbers (default: all valid levels)')
    ap.add_argument('--trials', type=int, default=10)
    ap.add_argument('--workers', type=int, default=os.cpu_count())
    ap.add_argument('--max-gens', type=int, default=0, help='override the generation cap from the config')
    ap.add_argument('--time-limit', type=float, default=60.0,
                    help='seconds per trial before it counts as a failure (0 = no limit)')
    ap.add_argument('--seed-offset', type=int, default=0,
                    help='shift all seeds (another independent set of trials)')
    ap.add_argument('--label', help='save raw results and summary to bench_results/<label>.json')
    ap.add_argument('--compare', help='previous bench_results/*.json to compare against')
    args = ap.parse_args()

    levels = ([int(x) for x in args.levels.split(',')] if args.levels
              else [n for n in range(1, len(ORIGINAL_LEVELS) + 1) if n not in EXCLUDED_LEVELS])
    tasks = [(lvl, t) for t in range(args.trials) for lvl in levels]
    previous = json.loads(Path(args.compare).read_text())['summary'] if args.compare else None
    if previous:
        # Longest trials first (by previous mean time) so slow levels do not start last and
        # leave the other cores idle at the end of the run.
        prev_time = {r['level']: r.get('mean_cpu', r['mean_time']) for r in previous}
        tasks.sort(key=lambda lt: -prev_time.get(lt[0], 0.0))
    print(f"{len(levels)} levels x {args.trials} trials = {len(tasks)} runs on {args.workers} workers, "
          f"time limit {args.time_limit or 'none'}s", flush=True)

    results, t0 = [], time.time()
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        futures = [ex.submit(run_trial, lvl, t, args.max_gens, args.time_limit, args.seed_offset) for lvl, t in tasks]
        for i, f in enumerate(as_completed(futures), 1):
            r = f.result()
            results.append(r)
            print(f"[{i}/{len(tasks)} {time.time() - t0:6.0f}s] level {r['level']:2} trial {r['trial']}: "
                  f"{'solved' if r['solved'] else ('TIMEOUT' if r['timed_out'] else 'FAILED')} in {r['generations']} gens ({r['time']:.1f}s)", flush=True)

    rows = summarize(results)
    print()
    print_report(rows, previous)
    print(f"Total wall time: {time.time() - t0:.0f}s")
    if args.label:
        RESULTS_DIR.mkdir(exist_ok=True)
        out = RESULTS_DIR / f"{args.label}.json"
        out.write_text(json.dumps({'label': args.label, 'trials': args.trials, 'time_limit': args.time_limit, 'summary': rows,
                                   'results': results}, indent=1))
        print(f"Saved {out}")


if __name__ == '__main__':
    main()
