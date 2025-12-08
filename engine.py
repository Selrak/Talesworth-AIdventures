from level import MapData

class GameState:
    EDITING = 0
    RUNNING = 1
    WON = 2
    LOST = 3

class GameEngine:
    def __init__(self, map_data: MapData, verbose: bool = False):
        self.map_data = map_data
        self.verbose = verbose
        
        # Game State
        self.state = GameState.EDITING
        self.status_message = "Editing Mode"
        
        # Entities
        self.questy_pos = self.map_data.start_tile
        self.questy_entry_direction = None # Where we entered the current tile FROM
        self.questy_facing_direction = 'right' # Default facing
        self.inventory = []
        
        # Resources (Simulation Limits)
        self.available_loot = self.map_data.initial_loot
        self.available_gates = self.map_data.initial_gates
        
        # Placed items tracker (for resetting logic)
        # Format: (r, c) -> {'type': 'loot'|'gate'}
        self.placed_items = {}

    # --- Loot Placement Methods (Requested) ---

    def check_loot_validity(self, row: int, col: int) -> bool:
        """
        Checks if a loot bag can be placed at the specified coordinates.
        Returns False if the engine is not ready, tile is unwalkable, 
        occupied, or is a restricted type (Plate, Start, Finish).
        """
        if not self.map_data:
            if self.verbose: print("Game engine : No level loaded.")
            return False

        tile = self.map_data.get_tile(row, col)
        if not tile:
            return False

        # 1. Must be a basic walkable floor
        # In AS, logic typically checks if it's a floor tile (ID 20-40) and not blocked.
        if tile.tile_type == 'unwalkable':
            return False
        
        # 2. Cannot place on occupied tiles (already has an item)
        if tile.icon_type is not None:
            return False

        # 3. Specific Restrictions based on Tile Type
        # Cannot place on Plates ('plate'), Start ('S'), NextMap ('F'), Gates ('G'), 
        # Lever Doors ('D'), Levers ('E'), Shooters ('H'), etc.
        # Basically, usually only allowed on '.' or 'O' (Basic Walkable)
        restricted_types = {
            'start', 'finish', 'plate', 'gate', 'lever_door', 'lever', 'one_way_gate',
            'shooter', 'pit', 'ogre', 'axe'
        }
        
        # Note: If start_tile coordinates match, reject (Start tile logic)
        if (row, col) == self.map_data.start_tile:
            return False
        
        # If it matches restricted types
        if tile.tile_type in restricted_types:
            return False
            
        # 4. Check resource availability (logic handled in request, but validity implies possibility)
        # We generally return True here if the TILE is valid, caller checks count.
        return True

    def request_loot_placement(self, row: int, col: int) -> bool:
        """
        Attempts to place a single loot bag. Checks validity and count.
        """
        if self.state != GameState.EDITING:
            return False

        if self.available_loot <= 0:
            if self.verbose: print("Game engine : No loot bags remaining.")
            return False

        if not self.check_loot_validity(row, col):
            if self.verbose: print(f"Game engine : Invalid placement at ({row}, {col})")
            return False

        # Apply Placement
        tile = self.map_data.get_tile(row, col)
        tile.icon_type = 'loot'
        self.placed_items[(row, col)] = 'loot'
        self.available_loot -= 1
        
        if self.verbose:
            print(f"Game engine : Loot placed at ({row}, {col}). Remaining: {self.available_loot}")
        return True

    def set_loot_vector(self, placements: list[tuple[int, int]]) -> bool:
        """
        Receives a vector (list) of (row, col) tuples for loot placement.
        Validates ALL before applying ANY. Returns False if any are invalid.
        Used for AI/Batch operations.
        """
        if self.state != GameState.EDITING:
            return False

        if len(placements) > self.available_loot:
            if self.verbose: print("Game engine : Not enough loot bags for vector.")
            return False

        # 1. Validate all
        for r, c in placements:
            if not self.check_loot_validity(r, c):
                # Ensure we aren't placing on top of another pending placement in the same vector
                if placements.count((r,c)) > 1: return False
                if self.verbose: print(f"Game engine : Vector validation failed at ({r}, {c})")
                return False

        # 2. Apply all
        for r, c in placements:
            self.request_loot_placement(r, c)
        
        return True

    # --- Other Placement Tools ---

    def place_gate(self, row, col):
        # Similar logic for gates, simplified for this context
        if self.state != GameState.EDITING: return False
        if self.available_gates <= 0: return False
        
        tile = self.map_data.get_tile(row, col)
        # One-way gates can usually only be placed on simple floor
        if not tile or tile.tile_type != 'walkable' or tile.icon_type is not None:
            return False
        
        if (row, col) == self.map_data.start_tile: return False

        tile.tile_type = 'one_way_gate'
        self.placed_items[(row, col)] = 'one_way_gate'
        self.available_gates -= 1
        return True

    def remove_placed_item(self, row: int, col: int) -> bool:
        """Removes a single user-placed item from the specified coordinates."""
        if self.state != GameState.EDITING:
            return False

        item_key = (row, col)
        if item_key not in self.placed_items:
            return False

        item_type = self.placed_items.pop(item_key)
        tile = self.map_data.get_tile(row, col)

        if item_type == 'loot':
            tile.icon_type = None
            self.available_loot += 1
        elif item_type == 'one_way_gate':
            tile.tile_type = 'walkable'
            self.available_gates += 1
        return True

    def clear_placements(self):
        """Removes user-placed items."""
        for (r, c), item_type in self.placed_items.items():
            tile = self.map_data.get_tile(r, c)
            if item_type == 'loot':
                tile.icon_type = None
                self.available_loot += 1
            elif item_type == 'one_way_gate':
                tile.tile_type = 'walkable' # Revert to walkable
                self.available_gates += 1
        self.placed_items.clear()
        if self.verbose:
            print("Game engine : Cleared all user-placed items.")

    # --- Simulation Logic ---

    def start_simulation(self):
        if self.state == GameState.EDITING:
            self.state = GameState.RUNNING
            if self.verbose:
                print("Game engine : GO! Simulation started.")
            self.status_message = "Running..."
            self.questy_pos = self.map_data.start_tile
            # Reset transient tile states (doors closed, gates open)
            self._reset_transient_mechanics()

    def stop_simulation(self):
        self.state = GameState.EDITING
        if self.verbose:
            print("Game engine : RESET")
        self.status_message = "Reset"
        self.questy_pos = self.map_data.start_tile
        self.questy_facing_direction = 'right'
        self.questy_entry_direction = None
        self.inventory.clear()
        self._reset_transient_mechanics()
        
        # Restore user-placed items that might have been consumed during simulation
        for (r, c), item_type in self.placed_items.items():
            tile = self.map_data.get_tile(r, c)
            if not tile: continue
            
            if item_type == 'loot':
                tile.icon_type = 'loot'
        # One-way gates are handled in _reset_transient_mechanics

        # If Key was picked up, put it back
        if self.map_data.key_tile:
            self.map_data.get_tile(*self.map_data.key_tile).icon_type = 'key'

    def _reset_transient_mechanics(self):
        # Close all lever doors
        for pos in self.map_data.lever_doors.values():
            self.map_data.get_tile(*pos).is_open = False
        
        # Open all one-way gates
        for r in range(self.map_data.rows):
            for c in range(self.map_data.cols):
                t = self.map_data.get_tile(r, c)
                if t.tile_type == 'one_way_gate':
                    t.blocked = False

    def is_tile_walkable_for_vision(self, r, c) -> bool:
        """
        Used for raycasting (Loot Distraction).
        Matches ActionScript 'LookForUnblockedFloor'.
        """
        tile = self.map_data.get_tile(r, c)
        if not tile: return False

        # AS Logic: Walls block vision
        if tile.tile_type == 'unwalkable': return False
        
        # Closed Lever Doors block vision
        if tile.tile_type == 'lever_door' and not tile.is_open: return False
        
        # Gates block vision UNLESS we have the key
        if tile.tile_type == 'gate' and 'key' not in self.inventory: return False
        
        # One-way gates block vision if they are already shut (blocked)
        # Note: AS oneWayGateMC sets "blocked=true" when shut.
        if tile.blocked: return False 
        
        return True

    def _check_loot_distraction(self, r, c):
        """
        Replicates AnimatedTileData.as logic.
        Checks 4 directions (N, E, S, W) for visible loot.
        Returns direction string ('up', 'right', 'down', 'left') if distracted, else None.
        """
        directions = ['up', 'right', 'down', 'left'] # 0, 1, 2, 3 in AS
        deltas = {
            'up': (-1, 0),
            'right': (0, 1),
            'down': (1, 0),
            'left': (0, -1)
        }

        min_dist = 9999
        best_dir = None

        for d_idx, d_name in enumerate(directions):
            dr, dc = deltas[d_name]
            curr_r, curr_c = r + dr, c + dc
            dist = 1
            
            # Raycast
            while self.is_tile_walkable_for_vision(curr_r, curr_c):
                tile = self.map_data.get_tile(curr_r, curr_c)
                
                # Check for loot
                if tile.icon_type == 'loot':
                    # AS Logic: if(_loc20_ > 0 && _loc20_ < _loc15_)
                    # Finds strictly closest. If tie, keeps existing (Order N, E, S, W)
                    if dist < min_dist:
                        min_dist = dist
                        best_dir = d_name
                    break # Found loot in this direction, stop raycasting this line
                
                # Move next
                curr_r += dr
                curr_c += dc
                dist += 1
                
        return best_dir

    def is_tile_walkable(self, r, c) -> bool:
        # Standard movement walkability check
        tile = self.map_data.get_tile(r, c)
        if not tile: return False
        if tile.tile_type == 'unwalkable': return False
        if tile.blocked: return False # Closed one-way gate
        if tile.tile_type == 'lever_door' and not tile.is_open: return False
        if tile.tile_type == 'gate' and 'key' not in self.inventory: return False
        # Pits are considered "walkable" so Questy can enter them. The interaction check handles the death.
        return True

    def tick(self):
        """
        Advances the simulation by one step.
        """
        if self.state != GameState.RUNNING:
            return

        r, c = self.questy_pos
        current_tile = self.map_data.get_tile(r, c)

        # --- 1. Loot Distraction Check (Priority Over Normal AI) ---
        distraction_dir = self._check_loot_distraction(r, c)
        
        exit_direction = None
        
        if distraction_dir:
            if self.verbose: print(f"Game engine : Questy sees loot to the {distraction_dir}!")
            exit_direction = distraction_dir
        else:
            # --- 2. Standard Wall Following / Arrow Logic ---
            neighbors = {
                'up': (r - 1, c),
                'down': (r + 1, c),
                'left': (r, c - 1),
                'right': (r, c + 1)
            }
            
            valid_exits = []
            for d, (nr, nc) in neighbors.items():
                if self.is_tile_walkable(nr, nc):
                    valid_exits.append(d)

            if len(valid_exits) == 0:
                self.status_message = "Stuck!"
                self.state = GameState.LOST
                return
            elif len(valid_exits) == 1:
                exit_direction = valid_exits[0]
            else:
                opposite_map = {'up': 'down', 'down': 'up', 'left': 'right', 'right': 'left'}
                candidates = [d for d in valid_exits if d != self.questy_entry_direction] 

                if len(candidates) == 1:
                    exit_direction = candidates[0]
                elif len(candidates) > 1:
                    all_dirs = ['up', 'right', 'down', 'left'] 
                    
                    if len(valid_exits) == 3:
                        closed_sides = [d for d in all_dirs if d not in valid_exits]
                        closed_side = closed_sides[0]
                        
                        if self.questy_entry_direction == opposite_map[closed_side]:
                            if current_tile.arrow_tile:
                                facing_idx = all_dirs.index(opposite_map[self.questy_entry_direction])
                                search_order = []
                                if current_tile.arrow_tile == 'right':
                                    search_order = [(facing_idx + 1)%4, (facing_idx - 1)%4, facing_idx]
                                elif current_tile.arrow_tile == 'left':
                                    search_order = [(facing_idx - 1)%4, (facing_idx + 1)%4, facing_idx]
                                
                                for idx in search_order:
                                    d = all_dirs[idx]
                                    if d in candidates:
                                        exit_direction = d
                                        break
                            else:
                                exit_direction = opposite_map[self.questy_entry_direction]
                                if exit_direction not in candidates: exit_direction = candidates[0]
                        else:
                            ideal = opposite_map[self.questy_entry_direction]
                            exit_direction = ideal if ideal in candidates else candidates[0]
                    else:
                        ideal = opposite_map[self.questy_entry_direction]
                        exit_direction = ideal if ideal in candidates else candidates[0]

        if not exit_direction:
            self.state = GameState.LOST
            return

        self.questy_facing_direction = exit_direction
        
        # Check Win Condition
        if self.questy_pos == self.map_data.next_map_tile:
            if self.verbose:
                print("Questy reached the end of the level!")
            self.status_message = "Level Complete!"
            self.state = GameState.WON
            return

        # Execute Move
        nr, nc = self.questy_pos
        if exit_direction == 'up': nr -= 1; self.questy_entry_direction = 'down'
        elif exit_direction == 'down': nr += 1; self.questy_entry_direction = 'up'
        elif exit_direction == 'left': nc -= 1; self.questy_entry_direction = 'right'
        elif exit_direction == 'right': nc += 1; self.questy_entry_direction = 'left'
        
        self.questy_pos = (nr, nc)
        
        # Interactions
        self._check_interactions()

    def _check_interactions(self):
        if not self.questy_pos: return
        r, c = self.questy_pos
        tile = self.map_data.get_tile(r, c)
        
        if tile.tile_type == 'pit':
            self.status_message = "Fell in a pit!"
            if self.verbose:
                print("Game engine : Questy died of falling into a pit!")
            self.state = GameState.LOST
            return

        if tile.icon_type == 'key':
            tile.icon_type = None
            self.inventory.append('key')
            if self.verbose:
                print("Game engine : Picked up main gate key!")
        
        if tile.icon_type == 'loot':
            tile.icon_type = None
            if self.verbose:
                print(f"Game engine : Questy picked up loot at ({r}, {c}).")
        
        if tile.tile_type == 'lever' and tile.pair_id is not None:
            if tile.pair_id in self.map_data.lever_doors:
                was_open = self.map_data.get_tile(*self.map_data.lever_doors[tile.pair_id]).is_open
                dr, dc = self.map_data.lever_doors[tile.pair_id]
                dt = self.map_data.get_tile(dr, dc)
                dt.is_open = not dt.is_open
                if self.verbose:
                    print(f"Game engine : Lever {tile.pair_id} pressed.")

        if tile.tile_type == 'one_way_gate':
            if not tile.blocked:
                tile.blocked = True