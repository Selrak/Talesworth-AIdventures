import contextlib
import random
import copy
import threading
import multiprocessing
import json
import os
import time
import statistics
import re
from datetime import timedelta
from level import load_as3_level
from original_levels import ORIGINAL_LEVELS
from pathlib import Path

LOG_FILE_PATH = Path(__file__).with_name("genetic_solver_last_run.log")

# Fitness points per move of corridor distance to the exit (M2; was 5 per Manhattan step).
DISTANCE_WEIGHT = int(__import__('os').environ.get('GA_DISTANCE_WEIGHT', 5))
# 'manhattan' (original: final Manhattan distance, not for timeouts) or 'bfs' (M2, experimental).
DISTANCE_MODE = __import__('os').environ.get('GA_DISTANCE_MODE', 'manhattan')
# Original behaviour: a timeout gets -10000 and no event / distance rewards (M4 turns it off).
TIMEOUT_PENALTY = __import__('os').environ.get('GA_TIMEOUT_PENALTY', '1') == '1'
# M5: simulation report cache (reports without path_history, ~1 KB each); cleared past this size.
CACHE_MAX_ENTRIES = 200_000
# Mutation operator: 'local' (M6, default: one gene; half the time to a tile within 2 moves), 'one'
# (original: one gene, uniform tile), 'pergene' (experiment).
MUTATION_MODE = __import__('os').environ.get('GA_MUTATION_MODE', 'local')
# M7: full restart after this many generations without improvement (0 = never; default 120).
RESTART_AFTER = int(__import__('os').environ.get('GA_RESTART_AFTER', 120))
# M8 (experiment): order genes by use in each genome's run, and crossover mode ('uniform', 'onepoint',
# or 'mixed' = one of the two at random for each child).
ORDER_GENES = __import__('os').environ.get('GA_ORDER_GENES', '0') == '1'
CROSSOVER_MODE = __import__('os').environ.get('GA_CROSSOVER', 'uniform')
# M11 (experiments): replace duplicate children, share of local moves in local mutation.
DEDUP_CHILDREN = __import__('os').environ.get('GA_DEDUP', '0') == '1'
LOCAL_PROB = float(__import__('os').environ.get('GA_LOCAL_PROB', 0.5))
GS_CONFIG_PATH = Path(__file__).with_name("genetic_solver_config.json")

DEFAULT_GS_CFG = {
    "population_size": 100,
    "generations": 10000,
    "base_mutation_rate": 0.2,
    "max_mutation_rate": 0.95,
    "tournament_size": 3,
    "elitism_count": 3,
}

def _as_int(name, v, lo=None, hi=None):
    v = int(v)
    if lo is not None and v < lo: v = lo
    if hi is not None and v > hi: v = hi
    return v

def _as_float(name, v, lo=None, hi=None):
    v = float(v)
    if lo is not None and v < lo: v = lo
    if hi is not None and v > hi: v = hi
    return v

def load_ga_config():
    data = {}
    if GS_CONFIG_PATH.exists():
        try:
            data = json.loads(GS_CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"Warning: could not read {GS_CONFIG_PATH.name} ({e}); using default solver settings.")
            data = {}

    cfg = {**DEFAULT_GS_CFG, **{k: data[k] for k in DEFAULT_GS_CFG.keys() if k in data}}
    # Experiments: GA_POPULATION_SIZE=..., GA_BASE_MUTATION_RATE=... etc. override the JSON.
    for k in DEFAULT_GS_CFG:
        env = os.environ.get('GA_' + k.upper())
        if env is not None:
            cfg[k] = float(env) if '.' in env else int(env)

    cfg["population_size"]    = _as_int("population_size", cfg["population_size"], lo=2)
    cfg["generations"]        = _as_int("generations", cfg["generations"], lo=1)
    cfg["tournament_size"]    = _as_int("tournament_size", cfg["tournament_size"], lo=2)
    cfg["elitism_count"]      = _as_int("elitism_count", cfg["elitism_count"], lo=0)
    cfg["base_mutation_rate"] = _as_float("base_mutation_rate", cfg["base_mutation_rate"], lo=0.0, hi=1.0)
    cfg["max_mutation_rate"]  = _as_float("max_mutation_rate", cfg["max_mutation_rate"], lo=0.0, hi=1.0)

    if cfg["max_mutation_rate"] < cfg["base_mutation_rate"]:
        cfg["max_mutation_rate"] = cfg["base_mutation_rate"]

    return cfg

def _genome_key(genome):
    # Items of the same type are interchangeable: the key ignores their order (M8).
    return tuple(sorted((g['type'], g['r'], g['c']) for g in genome))

def _order_by_use(genome, report):
    """M8: list each type's genes in the order Questy used them (bag picked up, gate closed) in this
    genome's own run, unused ones last. Same placement, so same phenotype; it only aligns genomes so
    that a one-point crossover keeps the beginning of the path that worked."""
    order = {}
    for ev in report.get('event_log', []):
        for prefix, kind in (('USED_LOOT_', 'LOOT'), ('CLOSED_GATE_', 'GATE')):
            if ev.startswith(prefix):
                r, c = ev[len(prefix):].split('_')
                order.setdefault((kind, int(r), int(c)), len(order))
    big = len(order)
    out = []
    for kind in ('LOOT', 'GATE'):
        genes = [g for g in genome if g['type'] == kind]
        genes.sort(key=lambda g: order.get((kind, g['r'], g['c']), big))
        out.extend(genes)
    return out

def _copy_genome(genome):
    """Genes are flat dicts of str/int: copying each dict is a full deep copy (M3, faster)."""
    return [dict(g) for g in genome]

_WORKER = {}  # M9: per-process engine reuse (and level sent once to each pool worker)

def _init_worker(engine_class, level_data):
    _WORKER['level'] = (engine_class, level_data)

def evaluate_genome_worker(args):
    """A wrapper to call the simulation for a single genome."""
    engine_class, level_data, genome, verbose = args
    if level_data is None:  # pool started with _init_worker: the level was sent once
        engine_class, level_data = _WORKER['level']
    key = (engine_class, id(level_data))
    if _WORKER.get('key') != key:
        _WORKER['key'], _WORKER['engine'] = key, engine_class(level_data, verbose=False)
    engine = _WORKER['engine']
    engine.placed_items.clear()  # reset_level would otherwise re-apply the previous genome's items
    
    placement_plan = []
    for g in genome:
        placement_plan.append({
            'type': 'loot' if g['type'] == 'LOOT' else 'one_way_gate',
            'r': g['r'],
            'c': g['c']
        })
        
    return engine.simulate_run(placement_plan, max_ticks=1000)

class GeneticSolver:
    def __init__(self, engine_class, level_data, progress_callback=None, verbose=False):
        self.engine_class = engine_class
        self.level_data = level_data
        self.verbose = verbose
        self._stop_event = threading.Event()
        
        cfg = load_ga_config()
        self.POPULATION_SIZE = cfg["population_size"]
        self.GENERATIONS = cfg["generations"]
        self.BASE_MUTATION_RATE = cfg["base_mutation_rate"]
        self.MAX_MUTATION_RATE = cfg["max_mutation_rate"]
        self.TOURNAMENT_SIZE = cfg["tournament_size"]
        self.ELITISM_COUNT = cfg["elitism_count"]
        self.current_mutation_rate = self.BASE_MUTATION_RATE

        # Heuristic: Does this level have puzzle traps (shooters/plates)?
        self.is_trap_puzzle = (self.level_data.stats.shooters > 0 and self.level_data.stats.plates > 0)

        # Build Inventory
        self.inventory = []
        for _ in range(level_data.initial_loot):
            self.inventory.append('LOOT')
        for _ in range(level_data.initial_gates):
            self.inventory.append('GATE')
            
        self.walkable_tiles = self._get_walkable_tiles()
        self._nearby_tiles = {t: [u for u in self.walkable_tiles if 0 < abs(u[0] - t[0]) + abs(u[1] - t[1]) <= 2]
                              for t in self.walkable_tiles}
        self.exit_tile = self.level_data.next_map_tile
        self.has_gem = bool(self.level_data.gems) and not self.level_data.gem_unreachable
        self.progress_callback = progress_callback
        
        # Novelty Archive to prevent loops/repetitive strategies
        self.behavior_archive = set()

        # M2: corridor distance to the exit (BFS on the static map, doors/gates/one-way gates
        # considered open, pits not traversed) and its weight in the fitness.
        self.exit_distance = self._compute_exit_distances()
        self.DISTANCE_WEIGHT = DISTANCE_WEIGHT

    def stop(self):
        self._stop_event.set()

    def solve(self, log_file_path=None, parallel=True, quiet=False, time_limit=None):
        """Runs the GA. Returns (best_genome, generation, cataclysms).

        generation < self.GENERATIONS means a winning genome was found at that generation index.
        parallel=False evaluates in-process (used by bench_solver.py, which parallelises trials instead).
        time_limit (seconds): give up after this much CPU time of this process (not wall time, so
        machine sleep and core contention do not count), like reaching the generation cap.
        After the run, self.evaluations holds the number of simulations performed.
        """
        if not quiet:
            print(f"--- Starting Genetic Solver ---")
            print(f"Inventory: {self.inventory}")
        self.evaluations = 0
        start_cpu = time.process_time()
        
        self._stop_event.clear()
        self.behavior_archive.clear()
        
        population = self._init_population()
        best_genome_overall = None
        best_fitness_overall = -float('inf')
        
        cataclysm_count = 0
        stagnation_counter = 0
        since_improvement = 0
        last_best_fitness = -float('inf')

        if parallel and multiprocessing.current_process().daemon:
            return None, 0, 0
        
        with open(log_file_path or LOG_FILE_PATH, 'w', encoding='utf-8') as log_file:
            def log_and_print(message):
                if not quiet:
                    print(message)
                log_file.write(message + '\n')

            log_and_print(f"--- Starting Genetic Solver (Trap Puzzle Mode: {self.is_trap_puzzle}) ---")

            report_cache = {}
            pool_ctx = (multiprocessing.Pool(initializer=_init_worker, initargs=(self.engine_class, self.level_data))
                        if parallel else contextlib.nullcontext())
            with pool_ctx as pool:
                map_fn = pool.map if parallel else (lambda f, xs: [f(x) for x in xs])
                for generation in range(self.GENERATIONS):
                    # 1. Evaluate Fitness
                    # M5: the engine is deterministic, so a genome already simulated in this run (elites,
                    # children identical to a parent, duplicates) reuses its report instead.
                    keys = [_genome_key(g) for g in population]
                    todo = {}
                    for key, genome in zip(keys, population):
                        if key not in report_cache and key not in todo:
                            todo[key] = genome
                    if parallel:  # the pool workers already hold the level (_init_worker)
                        work_args = [(None, None, genome, self.verbose) for genome in todo.values()]
                    else:
                        work_args = [(self.engine_class, self.level_data, genome, self.verbose) for genome in todo.values()]
                    if work_args:
                        for key, report in zip(todo, map_fn(evaluate_genome_worker, work_args)):
                            if DISTANCE_MODE != 'bfs':
                                report = {k: v for k, v in report.items() if k != 'path_history'}
                            report_cache[key] = report
                    reports = [report_cache[key] for key in keys]
                    self.evaluations += len(work_args)
                    if len(report_cache) > CACHE_MAX_ENTRIES:
                        report_cache.clear()

                    # 2. Calculate Fitness & Novelty
                    results = []
                    for i, report in enumerate(reports):
                        genome = population[i]
                        
                        # Novelty Check
                        signature = tuple(report.get('event_log', []))
                        is_novel = False
                        if signature and signature not in self.behavior_archive:
                            is_novel = True
                            self.behavior_archive.add(signature)
                        
                        fitness = self._calculate_fitness(report, is_novel)
                        if ORDER_GENES:
                            genome = _order_by_use(genome, report)
                        results.append((fitness, genome, report))
        
                    # Sort by fitness (descending)
                    results.sort(key=lambda x: x[0], reverse=True)
                    current_best_fitness, current_best_genome, current_best_report = results[0]
                    
                    # 3. Adaptive Mutation & Cataclysm Logic
                    if current_best_fitness > last_best_fitness:
                        stagnation_counter = 0
                        since_improvement = 0
                        last_best_fitness = current_best_fitness
                        self.current_mutation_rate = self.BASE_MUTATION_RATE
                    else:
                        stagnation_counter += 1
                        since_improvement += 1

                    # M7 (experiment): after RESTART_AFTER generations without improvement, start over from
                    # a fully random population (elites included): successful runs are short, and a stuck
                    # population keeps returning to its elites after each cataclysm.
                    is_restart = bool(RESTART_AFTER) and since_improvement >= RESTART_AFTER
                    if is_restart:
                        log_and_print(f"  [Restart] {since_improvement} generations without improvement.")
                        since_improvement = 0
                        stagnation_counter = 0
                        last_best_fitness = -float('inf')
                        self.current_mutation_rate = self.BASE_MUTATION_RATE
                    
                    # Cataclysm logic
                    is_cataclysm = False
                    if stagnation_counter > 25:
                        log_and_print(f"  [Cataclysm] Stagnation detected. Wiping bottom 70% of population.")
                        is_cataclysm = True
                        cataclysm_count += 1
                        stagnation_counter = 0 
                    elif stagnation_counter > 10:
                        self.current_mutation_rate = min(self.MAX_MUTATION_RATE, self.current_mutation_rate + 0.05)
                    
                    # Update Global Best
                    is_new_best = False
                    if current_best_fitness > best_fitness_overall:
                        best_fitness_overall = current_best_fitness
                        best_genome_overall = current_best_genome
                        is_new_best = True
        
                    # Progress Reporting
                    if self.progress_callback:
                        self.progress_callback(
                            generation, best_fitness_overall, 
                            best_genome_overall, is_new_best,
                            self.current_mutation_rate 
                        )
                    if generation % 10 == 0 or is_new_best:
                        event_log = current_best_report.get('event_log', [])
                        cause = current_best_report.get('cause_of_death', 'Alive')
                        log_and_print(f"Gen {generation}: Fit {current_best_fitness:.0f} | Rate {self.current_mutation_rate:.2f} | {cause} | Events: {event_log}")
                    
                    # ---------------------------------------------------------
                    # FIX: WIN CONDITION STRICTNESS
                    # ---------------------------------------------------------
                    # We ONLY return success if the engine actually reported success=True.
                    # Fitness alone is not trusted because of potential infinite loops.
                    if current_best_fitness >= 100000 and current_best_report['success']:
                        if self.has_gem and current_best_fitness < 105000:
                            pass # Found exit, but missed gem. Keep evolving.
                        else:
                            log_and_print(f"✔ SOLUTION FOUND in Gen {generation}!")
                            return current_best_genome, generation, cataclysm_count
        
                    if self._stop_event.is_set():
                        log_and_print(f"🛑 Solver stopped by user at Gen {generation}.")
                        break
                    if time_limit is not None and time.process_time() - start_cpu > time_limit:
                        log_and_print(f"⏱ Time limit of {time_limit}s reached at Gen {generation}.")
                        break
                    
                    # 4. Reproduction
                    next_gen = [_copy_genome(g) for f, g, r in results[:self.ELITISM_COUNT]]

                    if is_restart:
                        next_gen = self._init_population()
                    elif is_cataclysm:
                        random_fill_count = self.POPULATION_SIZE - len(next_gen)
                        next_gen.extend(self._init_population(count=random_fill_count))
                    else:
                        seen = {_genome_key(g) for g in next_gen} if DEDUP_CHILDREN else None
                        while len(next_gen) < self.POPULATION_SIZE:
                            parent_a = self._tournament_select(results)
                            parent_b = self._tournament_select(results)
                            child = self._mutate(self._crossover(parent_a, parent_b))
                            if seen is not None:
                                # M11 (experiment): a duplicate child wastes a population slot; mutate it
                                # again (a few tries) until it is new.
                                tries = 0
                                while _genome_key(child) in seen and tries < 5:
                                    child = self._force_mutate(child)
                                    tries += 1
                                seen.add(_genome_key(child))
                            next_gen.append(child)
                        
                    population = next_gen
                
            if not self._stop_event.is_set():
                log_and_print("❌ Max generations reached.")
            return best_genome_overall, self.GENERATIONS, cataclysm_count

    def _calculate_fitness(self, report, is_novel):
        score = 0.0
        
        is_timeout = report.get('cause_of_death') and "Exceeded" in report['cause_of_death']
        if not TIMEOUT_PENALTY:
            # M4: since M1 cuts a loop at its first repetition and event bonuses are capped, a loop can
            # no longer farm rewards; score a timeout like any other death.
            is_timeout = False

        # --- TIER 1: SUCCESS ---
        if report['success']:
            score = 100000 + (2000 - report['steps']) 
            if self.has_gem and report.get('gem_collected', False):
                score += 5000
            elif self.has_gem:
                return score 
            return score

        # --- TIER 2: CRITICAL MILESTONES ---
        if report.get('has_gate_key', False):
            score += 50000

        # --- TIER 3: PUZZLE INTERACTIONS (Fixed Logic) ---
        event_log = report.get('event_log', [])
        
        # FIX: If we timed out, ignore ALL event rewards. 
        # Infinite loops generate infinite events; we must not reward them.
        if is_timeout:
            score -= 10000 
        else:
            # Reward killing enemies (Capped to prevent farming)
            kill_count = sum(1 for e in event_log if "KILLED" in e or "DESTROYED" in e)
            score += (min(kill_count, 5) * 5000) 

            # Reward triggering plates (Capped to 3 per run)
            # This prevents the +300,000 points error you saw.
            plate_count = sum(1 for e in event_log if "TRIGGERED_PLATE" in e)
            score += (min(plate_count, 3) * 1000)

            # Reward Opening Doors (Capped)
            door_count = sum(1 for e in event_log if "OPEN_DOOR" in e)
            score += (min(door_count, 3) * 2000)

        # --- TIER 4: EXPLORATION & NOVELTY ---
        if is_novel:
            score += 2000

        score += report.get('unique_tiles_visited', 0) * 50
        
        used_items = report.get('items_triggered', 0)
        score -= (used_items * 50)

        if DISTANCE_MODE == 'bfs':
            # M2: closest corridor distance to the exit reached during the run (timeouts included).
            path = report.get('path_history') or []
            far = len(self.exit_distance) + 1
            dist = min((self.exit_distance.get(p, far) for p in path), default=far)
            score += (100 - dist) * self.DISTANCE_WEIGHT
        elif not is_timeout:
            dist = report.get('final_distance_to_exit', 100)
            score += (100 - dist) * 5
        
        if report.get('gem_collected', False):
            score += 2000
        
        return score

    def _init_population(self, count=None):
        pop_size = count if count is not None else self.POPULATION_SIZE
        pop = []
        if not self.walkable_tiles: return []
        for _ in range(pop_size):
            genome = []
            for item_type in self.inventory:
                r, c = random.choice(self.walkable_tiles)
                genome.append({'type': item_type, 'r': r, 'c': c})
            pop.append(genome)
        return pop

    def _tournament_select(self, ranked_population):
        winner = random.choices(ranked_population, k=self.TOURNAMENT_SIZE)
        winner.sort(key=lambda x: x[0], reverse=True) 
        genome_to_return = winner[0][1]
        return _copy_genome(genome_to_return) if genome_to_return is not None else []

    def _crossover(self, parent_a, parent_b):
        if not parent_a or not parent_b: return _copy_genome(parent_a)
        if CROSSOVER_MODE == 'onepoint' or (CROSSOVER_MODE == 'mixed' and random.random() < 0.5):
            # M8: keep the first k genes of one parent (the start of its path) and the rest of the other.
            k = random.randint(0, len(self.inventory))
            return [dict(g) for g in parent_a[:k]] + [dict(g) for g in parent_b[k:]]
        child = []
        for i in range(len(self.inventory)):
            if random.random() < 0.5:
                child.append(dict(parent_a[i]))
            else:
                child.append(dict(parent_b[i]))
        return child

    def _force_mutate(self, genome):
        """Mutation applied with probability 1 (used to make a duplicate child new)."""
        saved = self.current_mutation_rate
        self.current_mutation_rate = 1.0
        try:
            return self._mutate(genome)
        finally:
            self.current_mutation_rate = saved

    def _mutate(self, genome):
        new_genome = _copy_genome(genome)
        if MUTATION_MODE == 'pergene':
            # Experiment: every gene mutates independently with probability rate / 2.
            for gene in new_genome:
                if self.walkable_tiles and random.random() < self.current_mutation_rate / 2:
                    gene['r'], gene['c'] = random.choice(self.walkable_tiles)
            return new_genome
        if random.random() < self.current_mutation_rate:
            if not new_genome: return new_genome
            gene_idx = random.randrange(len(new_genome))
            if self.walkable_tiles:
                gene = new_genome[gene_idx]
                near = self._nearby_tiles.get((gene['r'], gene['c'])) if MUTATION_MODE == 'local' else None
                if near and random.random() < LOCAL_PROB:
                    # Experiment: half of the mutations move the item to a tile within 2 moves.
                    new_r, new_c = random.choice(near)
                else:
                    new_r, new_c = random.choice(self.walkable_tiles)
                new_genome[gene_idx]['r'] = new_r
                new_genome[gene_idx]['c'] = new_c
        return new_genome

    def _compute_exit_distances(self):
        """BFS distance (in moves) from every reachable tile to the exit tile."""
        from collections import deque
        exit_tile = self.level_data.next_map_tile
        if exit_tile is None:
            return {}
        dist = {exit_tile: 0}
        queue = deque([exit_tile])
        while queue:
            r, c = queue.popleft()
            for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nr, nc = r + dr, c + dc
                tile = self.level_data.get_tile(nr, nc)
                if tile is None or (nr, nc) in dist or tile.tile_type == 'unwalkable':
                    continue
                dist[(nr, nc)] = dist[(r, c)] + 1
                if tile.tile_type != 'pit':  # a pit gets a distance but leads nowhere
                    queue.append((nr, nc))
        return dist

    def _get_walkable_tiles(self):
        tiles = []
        for r in range(self.level_data.rows):
            for c in range(self.level_data.cols):
                tile = self.level_data.get_tile(r, c)
                if tile.tile_type in ('walkable', 'arrow'):
                    is_special = (r, c) == self.level_data.start_tile or \
                                 (r, c) == self.level_data.next_map_tile or \
                                 (r, c) == self.level_data.gate_tile or \
                                 (r, c) == self.level_data.key_tile or \
                                 any(t[:2] == (r, c) for t in self.level_data.thieves)
                    if not is_special:
                        tiles.append((r, c))
        return tiles

def main():
    """
    Main function to run the genetic solver on all original levels,
    log the results, and generate a summary report.
    """
    EXCLUDED_LEVELS = {19, 25, 30, 33}
    RUNS_DIR = Path(__file__).parent / "solver_runs"
    REPORT_FILE = Path(__file__).parent / "solver_overall_report.txt"

    RUNS_DIR.mkdir(exist_ok=True)

    all_run_details = []
    total_start_time = time.time()

    for i, level_string in enumerate(ORIGINAL_LEVELS):
        level_num = i + 1
        if level_num in EXCLUDED_LEVELS:
            print(f"--- Skipping Level {level_num} (Excluded) ---")
            continue

        # Extract level name and create a safe filename
        raw_name = level_string[0:40]
        map_name = raw_name.replace('~', '').replace('`', ' ').strip()
        safe_name = re.sub(r'[^\w\s-]', '', map_name).strip().replace(' ', '_')
        log_filename = f"{level_num:02d}_{safe_name}_solver.log"
        log_filepath = RUNS_DIR / log_filename

        print(f"\n--- Solving Level {level_num}: {map_name} ---")
        print(f"Log will be at: {log_filepath}")

        solution = None
        generations = 0
        cataclysms = 0

        try:
            level_data = load_as3_level(level_string)
            solver = GeneticSolver(
                engine_class=__import__('engine').GameEngine,
                level_data=level_data
            )
            
            solution, generations, cataclysms = solver.solve(log_file_path=log_filepath)

            if solution:
                print(f"✔ Success for level {level_num} in {generations} generations.")
            else:
                print(f"❌ Failure for level {level_num}.")

        except Exception as e:
            print(f"💥 CRITICAL ERROR on level {level_num}: {e}")
            with open(log_filepath, 'a', encoding='utf-8') as f:
                import traceback
                f.write("\n\n--- CRITICAL ERROR ---\n")
                traceback.print_exc(file=f)
        
        all_run_details.append({
            'num': level_num,
            'name': map_name,
            'success': bool(solution),
            'generations': generations,
            'cataclysms': cataclysms
        })

    total_end_time = time.time()
    total_duration = timedelta(seconds=total_end_time - total_start_time)

    # --- Generate Report ---
    solved_runs = [r for r in all_run_details if r['success']]
    failed_runs = [r for r in all_run_details if not r['success']]
    total_attempted = len(all_run_details)

    report_lines = []
    report_lines.append("--- Genetic Solver Overall Report ---")
    report_lines.append(f"Total Run Time: {str(total_duration)}")
    report_lines.append("-" * 35)
    report_lines.append(f"Successfully Solved: {len(solved_runs)} / {total_attempted}")
    report_lines.append(f"Failed (Max Gens/Error): {len(failed_runs)}")
    report_lines.append("-" * 35)

    if solved_runs:
        gens_for_solved = [r['generations'] for r in solved_runs]
        cataclysms_for_solved = [r['cataclysms'] for r in solved_runs]

        max_gen_run = max(solved_runs, key=lambda x: x['generations'])
        max_cat_run = max(solved_runs, key=lambda x: x['cataclysms'])

        g_min = min(gens_for_solved)
        g_max = max_gen_run['generations']
        g_avg = statistics.mean(gens_for_solved)
        g_med = statistics.median(gens_for_solved)
        g_stdev = statistics.stdev(gens_for_solved) if len(gens_for_solved) > 1 else 0

        c_min = min(cataclysms_for_solved)
        c_max = max_cat_run['cataclysms']
        c_avg = statistics.mean(cataclysms_for_solved)
        c_med = statistics.median(cataclysms_for_solved)
        c_stdev = statistics.stdev(cataclysms_for_solved) if len(cataclysms_for_solved) > 1 else 0

        report_lines.append("--- Stats for Solved Levels ---")
        report_lines.append("\n[Generations to Solve]")
        report_lines.append(f"  Min: {g_min}, Max: {g_max} (Level {max_gen_run['num']}: {max_gen_run['name']})")
        report_lines.append(f"  Average: {g_avg:.2f}, Median: {g_med}")
        report_lines.append(f"  Std Dev: {g_stdev:.2f}")
        report_lines.append("\n[Cataclysms Triggered]")
        report_lines.append(f"  Min: {c_min}, Max: {c_max} (Level {max_cat_run['num']}: {max_cat_run['name']})")
        report_lines.append(f"  Average: {c_avg:.2f}, Median: {c_med}")
        report_lines.append(f"  Std Dev: {c_stdev:.2f}")
    
    report_lines.append("\n" + "-" * 35)
    report_lines.append("--- Per-Level Breakdown ---")
    for run in all_run_details:
        status = "✔ Success" if run['success'] else "❌ Fail"
        report_lines.append(f"  Level {run['num']:<3} ({run['name']:<35}) | {status:<10} | Gens: {run['generations']:<5} | Cataclysms: {run['cataclysms']}")

    report_content = "\n".join(report_lines)
    print("\n" + report_content)
    REPORT_FILE.write_text(report_content, encoding='utf-8')
    print(f"\nReport saved to {REPORT_FILE}")

if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()