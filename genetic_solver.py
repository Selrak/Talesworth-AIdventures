import random
import copy
import threading
import math

class GeneticSolver:
    def __init__(self, engine_class, level_data, progress_callback=None, verbose=False):
        """
        Args:
            engine_class: The GameEngine class (passed as type, not instance) to spawn headless runners.
            level_data: The MapData object loaded from level.py.
            progress_callback: An optional function to call with progress updates.
            verbose: If True, the headless engines will print debug info.
        """
        self.engine_class = engine_class
        self.level_data = level_data
        self.verbose = verbose

        # Threading control
        self._stop_event = threading.Event()
        
        # Solver Configuration
        self.POPULATION_SIZE = 50
        self.GENERATIONS = 100
        self.MUTATION_RATE = 0.2
        self.TOURNAMENT_SIZE = 3
        self.ELITISM_COUNT = 10
        
        # Build Inventory List from Level Data
        # Format: ['LOOT', 'LOOT', 'GATE']
        self.inventory = []
        for _ in range(level_data.initial_loot):
            self.inventory.append('LOOT')
        for _ in range(level_data.initial_gates): # Corrected from 'GATE' to 'one_way_gate'
            self.inventory.append('GATE')
            
        # Cache walkable tiles for valid mutations
        self.walkable_tiles = self._get_walkable_tiles()
        
        # Exit location for distance calculation
        self.exit_tile = self.level_data.next_map_tile # (row, col)

        self.progress_callback = progress_callback

    def stop(self):
        """Signals the solver to stop gracefully."""
        self._stop_event.set()

    def solve(self):
        """Main loop to find the solution."""
        print(f"--- Starting Genetic Solver ---")
        print(f"Inventory: {self.inventory}")
        
        self._stop_event.clear()
        population = self._init_population()
        best_genome_overall = None
        best_fitness_overall = -float('inf')

        for generation in range(self.GENERATIONS):
            # 1. Evaluate Fitness
            results = []
            for genome in population:
                fitness = self._evaluate(genome)
                results.append((fitness, genome))
            
            # Sort by fitness (descending)
            results.sort(key=lambda x: x[0], reverse=True)
            
            current_best_fitness, current_best_genome = results[0]
            
            is_new_best = False
            # Update global best
            if current_best_fitness > best_fitness_overall:
                best_fitness_overall = current_best_fitness
                best_genome_overall = current_best_genome
                is_new_best = True

            # Logging & Progress Reporting
            if self.progress_callback:
                # Pass the overall best genome and a flag if it's a new one
                self.progress_callback(generation, best_fitness_overall, best_genome_overall, is_new_best)
            if generation % 10 == 0 or generation == self.GENERATIONS - 1:
                print(f"Gen {generation}: Best Fitness {current_best_fitness:.0f}")

            # Check for Perfect Win (Arbitrary high number indicating success)
            if current_best_fitness >= 100000:
                print(f"✅ SOLUTION FOUND in Gen {generation}!")
                return current_best_genome

            # Check for stop signal
            if self._stop_event.is_set():
                print(f"🛑 Solver stopped by user at Gen {generation}.")
                return best_genome_overall
            
            # 2. Selection (Elitism)
            next_gen = [g for f, g in results[:self.ELITISM_COUNT]]
            
            # 3. Reproduction
            while len(next_gen) < self.POPULATION_SIZE:
                # Tournament Selection
                parent_a = self._tournament_select(results)
                parent_b = self._tournament_select(results)
                
                child = self._crossover(parent_a, parent_b)
                child = self._mutate(child)
                next_gen.append(child)
                
            population = next_gen
            
        if self._stop_event.is_set():
            print(f"🛑 Solver stopped by user at Gen {self.GENERATIONS}.")
        else:
            print("❌ Max generations reached.")
        return best_genome_overall

    def get_best_placement(self):
        """Wrapper to solve and return the placement list for the GUI."""
        result_genome = self.solve()
        return result_genome

    def _evaluate(self, genome):
        # Create a fresh engine instance for this run
        # The solver should not depend on a running GUI instance.
        # It creates its own headless engine.
        engine = self.engine_class(self.level_data, verbose=self.verbose)
        
        # Convert the genome to the format expected by simulate_run
        placement_plan = []
        for gene in genome:
            # --- DEBUGGING CHECK ---
            # This check will catch the error and provide a more useful message.
            if 'type' not in gene or 'r' not in gene or 'c' not in gene:
                error_msg = (
                    f"Corrupted gene found in genome!\n"
                    f"Genome: {genome}\n"
                    f"Problematic Gene: {gene}"
                )
                raise ValueError(error_msg)
            # The solver uses 'LOOT'/'GATE', but the engine expects 'loot'/'one_way_gate'
            item_type = 'loot' if gene['type'] == 'LOOT' else 'one_way_gate'
            placement_plan.append({'type': item_type, 'r': gene['r'], 'c': gene['c']})

        # Run simulation
        # Note: report keys match the headless_simulation return dict
        report = engine.simulate_run(placement_plan, max_ticks=1500)
        
        score = 0.0
        
        # --- TIER 1: SUCCESS ---
        if report['success']:
            # Base Win Score + Speed Bonus (fewer steps is better)
            score = 100000 + (1500 - report['steps'])
            # Bonus for collecting the gem on a winning run
            if report['gem_collected']:
                score += 5000
            return score
            
        # --- TIER 2: SURVIVAL / EXPLORATION ---
        # Heavily reward visiting new tiles.
        # This is the primary driver for solving mazes without items.
        score += report['unique_tiles_visited'] * 50
        
        # --- TIER 3: PROXIMITY ---
        # Manhattan distance to exit.
        # Only acts as a "magnet" if exploration is equal.
        # Max map dimension is approx 12+16=28.
        dist = report['final_distance_to_exit']
        score += (100 - dist) * 2
        
        # --- TIER 4: LOOT (Tie Breaker) ---
        if report['gem_collected']:
            score += 500 # Reward collecting the gem even on a losing run
        
        # Penalty for dying (optional, but implicitly handled by lack of success)
        if report['cause_of_death']:
            score -= 10 

        return score

    def _init_population(self):
        pop = []
        if not self.walkable_tiles: # Handle levels with no placeable tiles
            return []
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
        winner.sort(key=lambda x: x[0], reverse=True)
        return copy.deepcopy(winner[0][1])

    def _crossover(self, parent_a, parent_b):
        """
        Performs a uniform crossover. For each item in the inventory, the child
        inherits the placement from either parent_a or parent_b with equal probability.
        This correctly preserves the inventory structure of the genome.
        """
        if not parent_a or not parent_b:
            return copy.deepcopy(parent_a)

        child_genome = []
        for i in range(len(self.inventory)):
            if random.random() < 0.5:
                child_genome.append(copy.deepcopy(parent_a[i]))
            else:
                child_genome.append(copy.deepcopy(parent_b[i]))
        return child_genome

    def _mutate(self, genome):
        # Always work on a new copy to prevent modifying the original genome in place.
        new_genome = copy.deepcopy(genome)

        if random.random() < self.MUTATION_RATE:
            if not new_genome: return new_genome # Nothing to mutate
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
                # Items can be placed on 'walkable' or 'arrow' tiles
                # A simple check for 'walkable' is a good start.
                # The original game had more complex rules, but this is a robust heuristic.
                if tile.tile_type == 'walkable':
                    # Exclude special tiles that should not have items placed on them.
                    is_special = (r, c) == self.level_data.start_tile or \
                                 (r, c) == self.level_data.next_map_tile or \
                                 (r, c) == self.level_data.gate_tile or \
                                 (r, c) == self.level_data.key_tile
                    
                    if not is_special:
                        tiles.append((r, c))
        return tiles