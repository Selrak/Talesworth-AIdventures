from level import MapData
import copy

class GameState:
    EDITING = 0
    RUNNING = 1
    WON = 2
    LOST = 3

class GameEngine:
    def __init__(self, map_data: MapData, verbose: bool = False):
        # Store the original map data to allow for proper resets.
        self._original_map_data = map_data 
        # The active map_data is a deepcopy that can be modified during play.
        self.map_data = copy.deepcopy(self._original_map_data)
        self.verbose = verbose
        
        # Game State
        self.state = GameState.EDITING
        self.status_message = "Editing Mode"
        
        # Entities
        self.questy_pos = self.map_data.start_tile
        self.questy_entry_direction = None # Where we entered the current tile FROM
        self.questy_facing_direction = 'right' # Default facing
        self.inventory = []
        
        # Boulders: list of tuples: ( (r, c), 'direction' | None )
        self.boulders = []
        self._initialize_boulders()

        self.held_axe: int | None = None # pair_id of the held axe
        
        # Resources (Simulation Limits)
        self.available_loot = self.map_data.initial_loot
        self.available_gates = self.map_data.initial_gates
        
        # Placed items tracker (must be initialized before _reset_transient_mechanics)
        self.placed_items = {}

        # Set initial state for doors, gates, etc.
        self._reset_transient_mechanics()

        # --- Headless State Tracking ---
        self.active_loot = set() # Positions of loot currently on the map
        self.uncollected_axes = set() # pair_ids of axes on the map

    def _initialize_boulders(self):
        """Sets up the initial state and direction of boulders."""
        self.boulders = []
        for r, c in self.map_data.boulders:
            self.boulders.append(((r, c), self._get_boulder_initial_direction(r, c)))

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
        
        # 2. Cannot place on occupied tiles (key, etc.)
        if (row, col) == self.map_data.key_tile:
            return False

        # New: Cannot place on a tile that already has a user-placed item
        if (row, col) in self.placed_items:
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
        if self.state != GameState.EDITING:
            return False
        if self.available_gates <= 0:
            if self.verbose: print("Game engine : No one-way gates remaining.")
            return False

        if not self.check_loot_validity(row, col):
            if self.verbose: print(f"Game engine : Invalid gate placement at ({row}, {col})")
            return False

        tile = self.map_data.get_tile(row, col)
        tile.tile_type = 'one_way_gate'
        # Ensure the gate is open when placed. This is crucial for the reset logic.
        tile.blocked = False

        # If a loot bag was previously here, we are converting it to a gate.
        # Otherwise, it's a new placement. In both cases, update the dictionary.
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
            self.available_loot += 1
        elif item_type == 'one_way_gate':
            tile.tile_type = 'walkable'
            self.available_gates += 1
        return True

    def clear_placements(self):
        """Removes user-placed items."""
        for (r, c), item_type in self.placed_items.items():
            tile = self.map_data.get_tile(r, c)
            if item_type == 'loot': self.available_loot += 1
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
            
            # Reset transient tile states (doors closed, gates open) BEFORE initializing simulation state
            self._reset_transient_mechanics()

            self.questy_pos = self.map_data.start_tile
            self.active_loot = {pos for pos, type in self.placed_items.items() if type == 'loot'}
            self.uncollected_axes = set(self.map_data.axes.keys())

    def stop_simulation(self):
        """
        Stops the simulation and resets the game to the editing state.
        This now re-initializes the map to its fresh state and then
        re-applies any items the user had placed.
        """
        self.state = GameState.EDITING
        self.status_message = "Resetting..."
        
        # Clear dynamic state. The GUI will now handle reloading the map
        # and reapplying placements for a full, clean reset.
        self.inventory.clear()
        self.held_axe = None
        self.active_loot.clear()
        self.uncollected_axes.clear()

    def reset_level(self):
        """
        Resets the entire level to its initial state, reapplying any user placements.
        This is the correct method for a headless agent to call for a full reset.
        """
        if self.verbose:
            print("Game engine: Full level reset.")

        # Preserve user placements before resetting everything else
        saved_placements = list(self.placed_items.items())

        # Create a fresh, modifiable map from the original
        self.map_data = copy.deepcopy(self._original_map_data)
        
        # Reset all engine state
        self.state = GameState.EDITING
        self.status_message = "Reset"
        self.questy_pos = self.map_data.start_tile
        self.questy_facing_direction = 'right'
        self.questy_entry_direction = None
        self.inventory.clear()
        self.held_axe = None
        self.active_loot.clear()
        self.uncollected_axes.clear()
        self._initialize_boulders()
        
        # For a hard reset, clear all placements and restore resource counts.
        self.placed_items.clear()
        self.available_loot = self.map_data.initial_loot
        self.available_gates = self.map_data.initial_gates

        # This was missing: ensure doors, map gates, etc., are in their initial state.
        self._reset_transient_mechanics()

    def _reset_transient_mechanics(self):
        # Close all lever doors
        for pos in self.map_data.lever_doors.values():
            self.map_data.get_tile(*pos).is_open = False
        
        # Reset all one-way gates to their initial state
        for r in range(self.map_data.rows):
            for c in range(self.map_data.cols):
                t = self.map_data.get_tile(r, c)
                if t.tile_type == 'one_way_gate': # Open all one-way gates
                    if (r, c) in self.placed_items:
                        # User-placed gates should always be open at the start of a run/reset.
                        t.blocked = False
                    else:
                        # Original map gates should be closed.
                        t.blocked = True

        # Revive all ogres
        for pos in self.map_data.ogres.values():
            self.map_data.get_tile(*pos).is_alive = True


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
        
        # Ogres block vision if alive
        if tile.tile_type == 'ogre' and tile.is_alive: return False

        return True

    def _is_tile_statically_walkable(self, r: int, c: int) -> bool:
        """
        A simplified walkability check for determining initial paths, ignoring dynamic state.
        Boulders should determine their path based on static walls only.
        """
        tile = self.map_data.get_tile(r, c)
        if not tile or tile.tile_type == 'unwalkable':
            return False
        return True

    def _get_boulder_initial_direction(self, r: int, c: int) -> str | None:
        """Determines the starting direction for a boulder based on its tile."""
        neighbors = {
            'up': (r - 1, c), 'down': (r + 1, c),
            'left': (r, c - 1), 'right': (r, c + 1)
        }
        # Use a static walkability check that ignores gates/doors for initial pathfinding
        walkable_neighbors = [d for d, (nr, nc) in neighbors.items() if self._is_tile_statically_walkable(nr, nc)]

        # Boulders only move if they start in a straight corridor
        if len(walkable_neighbors) == 2:
            d1, d2 = walkable_neighbors
            opposite_map = {'up': 'down', 'down': 'up', 'left': 'right', 'right': 'left'}
            if opposite_map.get(d1) == d2:
                return d1 # Start by moving in the first found direction
        return None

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
                if (curr_r, curr_c) in self.active_loot:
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

    def _move_boulders(self):
        """Moves all boulders one step if possible."""
        if not self.boulders:
            return

        current_boulder_positions = {b[0] for b in self.boulders}
        new_boulder_states = []
        
        # --- Phase 1: Calculate next moves for all boulders ---
        for i, (boulder_pos, direction) in enumerate(self.boulders):
            if not direction: # This boulder is stationary
                new_boulder_states.append((boulder_pos, direction))
                continue

            r, c = boulder_pos
            
            # --- Attempt to move in the current direction ---
            dr, dc = {'up': (-1, 0), 'down': (1, 0), 'left': (0, -1), 'right': (0, 1)}.get(direction, (0,0))
            next_pos = (r + dr, c + dc)

            # Collision check for the forward direction
            is_forward_blocked = (
                not self.is_tile_walkable(next_pos[0], next_pos[1]) or
                next_pos in (current_boulder_positions - {boulder_pos})
            )

            if not is_forward_blocked:
                # Move is valid, update state
                new_boulder_states.append((next_pos, direction))
                if next_pos in self.active_loot:
                    self.active_loot.remove(next_pos)
                    if self.verbose: print(f"Game engine: Boulder destroyed loot at {next_pos}")
            else:
                # --- Blocked, so reverse direction and try again in the same tick ---
                opposite_map = {'up': 'down', 'down': 'up', 'left': 'right', 'right': 'left'}
                new_direction = opposite_map.get(direction)

                # Recalculate next_pos based on the new direction
                dr, dc = {'up': (-1, 0), 'down': (1, 0), 'left': (0, -1), 'right': (0, 1)}.get(new_direction, (0,0))
                next_pos_reversed = (r + dr, c + dc)

                # Collision check for the reversed direction
                is_reverse_blocked = (
                    not self.is_tile_walkable(next_pos_reversed[0], next_pos_reversed[1]) or
                    next_pos_reversed in (current_boulder_positions - {boulder_pos})
                )

                if not is_reverse_blocked:
                    new_boulder_states.append((next_pos_reversed, new_direction))
                else: # Blocked in both directions, so it stays put but faces the new way
                    new_boulder_states.append((boulder_pos, new_direction))
        
        # --- Phase 2: Commit the new states ---
        # A simple assignment is fine here, but for more complex interactions (like
        # two boulders trying to enter the same empty tile), a resolution step would be needed.
        # For now, this is sufficient as the primary check is against current positions.
        self.boulders = new_boulder_states

    def _check_boulder_collisions(self):
        """Checks if Questy has been hit by a boulder after movement."""
        boulder_positions = {tuple(b[0]) for b in self.boulders}
        if self.questy_pos in boulder_positions:
            self.state = GameState.LOST
            self.status_message = "Crushed by a boulder!"
            if self.verbose:
                print(f"Game engine: Questy was crushed by a boulder at {self.questy_pos}!")
            return True
        return False


    def tick(self):
        """
        Advances the simulation by one step.
        """
        if self.state != GameState.RUNNING:
            return

        # --- 0. Move Boulders First ---
        self._move_boulders()
        if self._check_boulder_collisions():
            return # Questy was crushed, stop the tick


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
                    
                    if len(valid_exits) == 3:
                        all_dirs = ['up', 'right', 'down', 'left']
                        closed_sides = [d for d in all_dirs if d not in valid_exits]
                        closed_side = closed_sides[0]
                        
                        # Check if Questy is entering the T-junction from the stem (heading towards the wall)
                        if self.questy_entry_direction == opposite_map[closed_side]:
                            # --- ABSOLUTE DIRECTION ARROW LOGIC ---
                            # If the tile has an absolute arrow direction (e.g., 'up', 'left') 
                            # AND that direction is a valid candidate to exit, take it.
                            if current_tile.arrow_tile and current_tile.arrow_tile in candidates:
                                exit_direction = current_tile.arrow_tile
                            else:
                                # Default logic if no arrow or arrow points to wall:
                                # Try going straight (opposite of entry), if not valid, pick first candidate.
                                exit_direction = opposite_map[self.questy_entry_direction]
                                if exit_direction not in candidates: 
                                    exit_direction = candidates[0]
                        else:
                            # Not hitting the wall head-on, so standard flow applies 
                            # (usually straight through the top of the T)
                            ideal = opposite_map[self.questy_entry_direction]
                            exit_direction = ideal if ideal in candidates else candidates[0]
                    else:
                        # Crossroads or open area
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
        
        # Check for boulder collision again after Questy moves
        if self._check_boulder_collisions():
            return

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

        if (r, c) == self.map_data.key_tile and 'key' not in self.inventory:
            self.inventory.append('key')
            if self.verbose:
                print("Game engine : Picked up main gate key!")
        
        if tile.tile_type == 'axe' and tile.pair_id is not None and tile.pair_id in self.uncollected_axes:
            axe_id = tile.pair_id
            if self.held_axe is None:
                # Pick up new axe
                self.held_axe = axe_id
                self.uncollected_axes.remove(axe_id)
                if self.verbose: print(f"Game engine : Picked up axe {axe_id}.")
            else: # Swapping axes
                # Drop old axe
                self.uncollected_axes.add(self.held_axe)
                if self.verbose: print(f"Game engine : Dropped axe {self.held_axe}.")
                # Pick up new axe
                self.held_axe = axe_id
                self.uncollected_axes.remove(axe_id)
                if self.verbose: print(f"Game engine : Picked up axe {axe_id}.")
        
        if tile.tile_type == 'ogre' and tile.is_alive:
            if self.held_axe == tile.pair_id:
                tile.is_alive = False
                if self.verbose: print(f"Game engine : Defeated ogre {tile.pair_id}!")
            else:
                self.state = GameState.LOST
                self.status_message = "Killed by an ogre!"
                if self.verbose: print(f"Game engine : Questy killed by ogre {tile.pair_id}!")

        if (r, c) in self.active_loot:
            self.active_loot.remove((r, c))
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