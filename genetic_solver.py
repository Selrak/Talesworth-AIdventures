import random
import copy
import threading
import math
import multiprocessing
import json
from pathlib import Path


# ==========================================
# ENGINE INTERFACE REQUIREMENTS
# ==========================================
# This solver expects the engine_class.simulate_run() method to return a dict 
# with the following keys:
# - 'success': bool
# - 'steps': int
# - 'unique_tiles_visited': int
# - 'gem_collected': bool
# - 'final_distance_to_exit': int
# - 'cause_of_death': str
# - 'has_gate_key': bool          <-- NEW: Essential for multi-stage locking puzzles
# - 'items_triggered': int        <-- NEW: Count of loot bags/gates Questy actually interacted with
# - 'event_log': list of strings  <-- NEW: e.g. ['KEY_GATE', 'OPEN_DOOR_1', 'DIED_PIT']
# ==========================================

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
        except Exception:
            data = {}

    cfg = {**DEFAULT_GS_CFG, **{k: data[k] for k in DEFAULT_GS_CFG.keys() if k in data}}

    # Validate / clamp
    cfg["population_size"]    = _as_int("population_size", cfg["population_size"], lo=2)
    cfg["generations"]        = _as_int("generations", cfg["generations"], lo=1)
    cfg["tournament_size"]    = _as_int("tournament_size", cfg["tournament_size"], lo=2)
    cfg["elitism_count"]      = _as_int("elitism_count", cfg["elitism_count"], lo=0)
    cfg["base_mutation_rate"] = _as_float("base_mutation_rate", cfg["base_mutation_rate"], lo=0.0, hi=1.0)
    cfg["max_mutation_rate"]  = _as_float("max_mutation_rate", cfg["max_mutation_rate"], lo=0.0, hi=1.0)

    if cfg["max_mutation_rate"] < cfg["base_mutation_rate"]:
        cfg["max_mutation_rate"] = cfg["base_mutation_rate"]

    return cfg

# --- Helper function for multiprocessing ---
# This function must be defined at the top level of the module so it can be "pickled"
# and sent to other processes.
def evaluate_genome_worker(args):
    """A wrapper to call the simulation for a single genome."""
    engine_class, level_data, genome, verbose = args
    # Ensure verbose is off for speed unless debugging
    engine = engine_class(level_data, verbose=False)
    
    # Map genome to engine placement format
    placement_plan = []
    for g in genome:
        placement_plan.append({
            'type': 'loot' if g['type'] == 'LOOT' else 'one_way_gate',
            'r': g['r'],
            'c': g['c']
        })
        
    # Lower max_ticks for faster fail-fast on loops
    return engine.simulate_run(placement_plan, max_ticks=1000)

class GeneticSolver:
    def __init__(self, engine_class, level_data, progress_callback=None, verbose=False):
        """
        Args:
            engine_class: The GameEngine class (passed as type).
            level_data: The MapData object.
            progress_callback: Function(gen, best_fitness, best_genome, is_new).
        """
        self.engine_class = engine_class
        self.level_data = level_data
        self.verbose = verbose

        # Threading control
        self._stop_event = threading.Event()
        
        # --- Load Configuration from JSON ---
        cfg = load_ga_config()
        self.POPULATION_SIZE = cfg["population_size"]
        self.GENERATIONS = cfg["generations"]
        self.BASE_MUTATION_RATE = cfg["base_mutation_rate"]
        self.MAX_MUTATION_RATE = cfg["max_mutation_rate"]
        self.TOURNAMENT_SIZE = cfg["tournament_size"]
        self.ELITISM_COUNT = cfg["elitism_count"]
        self.current_mutation_rate = self.BASE_MUTATION_RATE

        
        # Build Inventory List from Level Data
        # Format: ['LOOT', 'LOOT', 'GATE']
        self.inventory = []
        for _ in range(level_data.initial_loot):
            self.inventory.append('LOOT')
        for _ in range(level_data.initial_gates):
            self.inventory.append('GATE')
            
        # Cache walkable tiles
        self.walkable_tiles = self._get_walkable_tiles()
        self.exit_tile = self.level_data.next_map_tile
        self.has_gem = bool(self.level_data.gems)
        self.progress_callback = progress_callback
        
        # NOVELTY ARCHIVE
        # Stores unique behavioral signatures (tuples of event strings)
        self.behavior_archive = set()

    def stop(self):
        """Signals the solver to stop gracefully."""
        self._stop_event.set()

    def solve(self):
        """Main loop."""
        print(f"--- Starting Genetic Solver ---")
        print(f"Inventory: {self.inventory}")
        
        self._stop_event.clear()
        self.behavior_archive.clear() # Reset novelty per run
        
        population = self._init_population()
        best_genome_overall = None
        best_fitness_overall = -float('inf')
        
        # Stagnation tracking
        stagnation_counter = 0
        last_best_fitness = -float('inf')

        # Ensure worker processes (daemons) don't try to create their own pools.
        # This is a defensive check; the main fix is in gui.py's __main__ block.
        if multiprocessing.current_process().daemon:
            print("Error: A worker process tried to create a sub-pool. Aborting.")
            return None
        
        # Create the pool once, outside the generation loop, for better performance.
        with multiprocessing.Pool() as pool:
            for generation in range(self.GENERATIONS):
                # 1. Evaluate Fitness using the persistent pool
                # Prepare arguments for each worker process
                work_args = [(self.engine_class, self.level_data, genome, self.verbose) for genome in population]
                reports = pool.map(evaluate_genome_worker, work_args)

                # 2. Calculate Advanced Fitness (Main Thread)
                # We do this here because 'behavior_archive' lives in the main process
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
                    # Store the full report alongside fitness and genome
                    results.append((fitness, genome, report))
    
                # Sort by fitness (descending)
                results.sort(key=lambda x: x[0], reverse=True)
                current_best_fitness, current_best_genome, current_best_report = results[0]
                
                # --- Adaptive Mutation Logic ---
                if current_best_fitness > last_best_fitness:
                    stagnation_counter = 0
                    last_best_fitness = current_best_fitness
                    self.current_mutation_rate = self.BASE_MUTATION_RATE # Reset
                else:
                    stagnation_counter += 1
                
                # If stagnant for 15 generations, boost mutation
                if stagnation_counter > 15:
                    self.current_mutation_rate = min(self.MAX_MUTATION_RATE, self.current_mutation_rate + 0.05)
                    if generation % 10 == 0:
                        print(f"  [Stagnation detected] Mutation boosted to {self.current_mutation_rate:.2f}")
                
                # Update Global Best
                is_new_best = False
                if current_best_fitness > best_fitness_overall:
                    best_fitness_overall = current_best_fitness
                    best_genome_overall = current_best_genome
                    is_new_best = True
    
                # Reporting
                if self.progress_callback:
                    # Pass the overall best genome, mutation rate, and a flag if it's a new best
                    self.progress_callback(
                        generation, best_fitness_overall, 
                        best_genome_overall, is_new_best,
                        self.current_mutation_rate 
                    )
                if generation % 10 == 0 or generation == self.GENERATIONS - 1:
                    # Enhanced logging
                    event_log = current_best_report.get('event_log', [])
                    cause_of_death = current_best_report.get('cause_of_death')
                    info_str = f"Gen {generation}: Best Fitness {current_best_fitness:.0f}"
                    info_str += f" | Events: {event_log}"
                    if cause_of_death:
                        info_str += f" | Result: {cause_of_death}"
                    info_str += f" | Mut Rate: {self.current_mutation_rate:.2f}"
                    print(info_str)
                
                # Win Condition
                # >100k implies success. >105k implies success with Gem (if present).
                if current_best_fitness >= 100000:
                    if self.has_gem and current_best_fitness < 105000:
                        pass # Found exit, but missed gem. Keep looking.
                    else:
                        print(f"? SOLUTION FOUND in Gen {generation}!")
                        print(f"  Winning Genome: {current_best_genome}")
                        return current_best_genome
    
                # Check for stop signal
                if self._stop_event.is_set():
                    print(f"🛑 Solver stopped by user at Gen {generation}.")
                    # Break out of the loop to allow the 'with' block to close the pool
                    break
                
                # 3. Selection (Elitism)
                next_gen = [g for f, g, r in results[:self.ELITISM_COUNT]]
                
                # 4. Reproduction
                while len(next_gen) < self.POPULATION_SIZE:
                    # Tournament Selection
                    parent_a = self._tournament_select(results)
                    parent_b = self._tournament_select(results)
                    child = self._mutate(self._crossover(parent_a, parent_b))
                    next_gen.append(child)
                    
                population = next_gen
            
        if self._stop_event.is_set():
            print(f"🛑 Solver stopped by user at Gen {generation}.")
        else:
            print("❌ Max generations reached.")
        return best_genome_overall

    def _calculate_fitness(self, report, is_novel):
        """
        Advanced Fitness Function: Success > Key > Novelty > Exploration > Efficiency > Distance
        """
        score = 0.0
        
        # Check for Timeout (Infinite Loop)
        # engine.py returns cause_of_death="Exceeded max ticks..."
        is_timeout = report.get('cause_of_death') and "Exceeded" in report['cause_of_death']

        # --- TIER 1: SUCCESS ---
        if report['success']:
            score = 100000 + (2000 - report['steps']) 
            # If map has gem, winning without it is good, but winning WITH it is better.
            if self.has_gem and report.get('gem_collected', False):
                score += 5000
            elif self.has_gem:
                # We won, but missed the gem. Cap score so a gem-run can beat it.
                return score 
            return score

        # --- TIER 2: CRITICAL MILESTONES ---
        # Getting the key is usually the bottleneck. Reward it heavily.
        if report.get('has_gate_key', False):
            score += 50000

        # --- TIER 3: STABILITY PENALTY (Fix for Loops) ---
        # If we timed out, the run is unstable. We punish this to prefer
        # runs that actually end (even by death), as those give reliable distance metrics.
        # However, we don't punish so hard we lose the Key.
        if is_timeout:
            score -= 5000 

        # --- TIER 4: NOVELTY ---
        if is_novel:
            score += 5000

        # --- TIER 5: EXPLORATION ---
        score += report.get('unique_tiles_visited', 0) * 50
        
        # --- TIER 6: EFFICIENCY ---
        used_items = report.get('items_triggered', 0)
        score -= (used_items * 100)

        # --- TIER 7: PROXIMITY ---
        # IMPORTANT: If timed out, distance is garbage. Ignore it.
        if not is_timeout:
            dist = report.get('final_distance_to_exit', 100)
            score += (100 - dist) * 2
        
        # --- TIER 8: GEM ---
        if report.get('gem_collected', False):
            score += 500
        
        return score

    def _init_population(self):
        pop = []
        if not self.walkable_tiles: return []
        for _ in range(self.POPULATION_SIZE):
            genome = []
            for item_type in self.inventory:
                r, c = random.choice(self.walkable_tiles)
                genome.append({'type': item_type, 'r': r, 'c': c})
            pop.append(genome)
        return pop

    def _tournament_select(self, ranked_population):
        # Pick 3 random candidates and return the best one
        # Return a deepcopy to prevent modification of the elite population
        winner = random.choices(ranked_population, k=self.TOURNAMENT_SIZE)
        winner.sort(key=lambda x: x[0], reverse=True) # x is (fitness, genome, report)
        # Ensure we return a list (the genome), not the type if the genome is empty.
        genome_to_return = winner[0][1]
        return copy.deepcopy(genome_to_return) if genome_to_return is not None else []

    def _crossover(self, parent_a, parent_b):
        """
        Performs a uniform crossover. For each item in the inventory, the child
        inherits the placement from either parent_a or parent_b with equal probability.
        This correctly preserves the inventory structure of the genome.
        """
        if not parent_a or not parent_b:
            return copy.deepcopy(parent_a)

        child = []
        for i in range(len(self.inventory)):
            if random.random() < 0.5:
                child.append(copy.deepcopy(parent_a[i]))
                
            else:
                child.append(copy.deepcopy(parent_b[i]))
        return child

    def _mutate(self, genome):
        # Always work on a new copy to prevent modifying the original genome in place.
        new_genome = copy.deepcopy(genome)
        # Use adaptive mutation rate
        if random.random() < self.current_mutation_rate:
            if not new_genome: return new_genome
            gene_idx = random.randrange(len(new_genome))
            
            # Move to a new valid location
            if self.walkable_tiles:
                new_r, new_c = random.choice(self.walkable_tiles)
                new_genome[gene_idx]['r'] = new_r
                new_genome[gene_idx]['c'] = new_c
        return new_genome

    def _get_walkable_tiles(self):
        """Scans the map_data to find valid floor tiles for item placement."""
        tiles = []
        # grid_data is [row][col]
        for r in range(self.level_data.rows):
            for c in range(self.level_data.cols):
                tile = self.level_data.get_tile(r, c)
                
                # Check tile type
                if tile.tile_type in ('walkable', 'arrow'):
                    # Exclude protected tiles
                    is_special = (r, c) == self.level_data.start_tile or \
                                 (r, c) == self.level_data.next_map_tile or \
                                 (r, c) == self.level_data.gate_tile or \
                                 (r, c) == self.level_data.key_tile
                    
                    if not is_special:
                        tiles.append((r, c))
        return tiles