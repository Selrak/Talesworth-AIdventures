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
        self.available_loot = 2
        self.available_gates = 1
        
        # Placed items tracker (for resetting logic)
        # Format: (r, c) -> {'type': 'loot'|'gate', 'obj': tile_ref}
        self.placed_items = {}

    def place_item(self, row, col, item_type):
        """
        Allows external input to place items on the map.
        """
        if self.state != GameState.EDITING:
            return False

        tile = self.map_data.get_tile(row, col)
        if not tile or tile.tile_type == 'unwalkable':
            return False

        # Logic for Loot
        if item_type == 'loot' and self.available_loot > 0:
            if tile.icon_type is None and tile.tile_type != 'one_way_gate':
                tile.icon_type = 'loot'
                self.available_loot -= 1
                self.placed_items[(row, col)] = 'loot'
                if self.verbose:
                    print(f"Placed loot at ({row}, {col}).")
                return True

        # Logic for One Way Gates
        elif item_type == 'one_way_gate' and self.available_gates > 0:
            if tile.icon_type is None and tile.tile_type != 'one_way_gate':
                tile.tile_type = 'one_way_gate' # Behaves as type override
                self.available_gates -= 1
                self.placed_items[(row, col)] = 'one_way_gate'
                if self.verbose:
                    print(f"Placed one-way gate at ({row}, {col}).")
                return True
        
        return False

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
            print("Cleared all user-placed items.")

    def start_simulation(self):
        if self.state == GameState.EDITING:
            self.state = GameState.RUNNING
            if self.verbose:
                loot_coords = [k for k, v in self.placed_items.items() if v == 'loot']
                gate_coords = [k for k, v in self.placed_items.items() if v == 'one_way_gate']
                print("GO! clicked.")
                if loot_coords:
                    print(f"  - Loot placements: {loot_coords}")
                if gate_coords:
                    print(f"  - One-way gate placements: {gate_coords}")
            self.status_message = "Running..."
            # Initial facing inference could happen here
            self.questy_pos = self.map_data.start_tile
            # Reset transient tile states (doors closed, gates open)
            self._reset_transient_mechanics()

    def stop_simulation(self):
        self.state = GameState.EDITING
        if self.verbose:
            print("RESET! clicked.")
        self.status_message = "Reset"
        self.questy_pos = self.map_data.start_tile
        self.questy_facing_direction = 'right'
        self.questy_entry_direction = None
        self.inventory.clear()
        self._reset_transient_mechanics()
        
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

    def is_tile_walkable(self, r, c) -> bool:
        tile = self.map_data.get_tile(r, c)
        if not tile: return False

        if tile.tile_type == 'unwalkable': return False
        if tile.blocked: return False # Closed one-way gate
        if tile.tile_type == 'lever_door' and not tile.is_open: return False
        if tile.tile_type == 'gate' and 'key' not in self.inventory: return False
        
        return True

    def tick(self):
        """
        Advances the simulation by one step.
        """
        if self.state != GameState.RUNNING:
            return

        r, c = self.questy_pos
        current_tile = self.map_data.get_tile(r, c)

        # 1. Identify valid neighbors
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

        # 2. Determine Move Logic
        exit_direction = None
        
        if len(valid_exits) == 0:
            self.status_message = "Stuck!"
            self.state = GameState.LOST
            if self.verbose:
                print("Questy died of being stuck!")
            return
        elif len(valid_exits) == 1:
            # Dead end or start
            exit_direction = valid_exits[0]
        else:
            opposite_map = {'up': 'down', 'down': 'up', 'left': 'right', 'right': 'left'}
            candidates = [d for d in valid_exits if d != self.questy_entry_direction] 

            if len(candidates) == 1:
                exit_direction = candidates[0]
            elif len(candidates) > 1:
                # Junction Logic
                all_dirs = ['up', 'right', 'down', 'left'] # Clockwise
                
                # Check for T-Junction (3 exits total) vs Crossroads (4 exits total)
                # Note: "valid_exits" includes the way we came.
                
                # Priority Arrow Logic requires exactly 3 open sides
                if len(valid_exits) == 3:
                    # Find closed side
                    closed_sides = [d for d in all_dirs if d not in valid_exits]
                    closed_side = closed_sides[0]
                    
                    # Logic: "if arriving from the side opposite of the only closed side"
                    if self.questy_entry_direction == opposite_map[closed_side]:
                        if current_tile.arrow_tile:
                            # Apply Arrow Logic
                            # Facing is opposite of entry
                            facing_idx = all_dirs.index(opposite_map[self.questy_entry_direction])
                            
                            search_order = []
                            if current_tile.arrow_tile == 'right':
                                # Check Right (CW), then Left (CCW), then Straight
                                search_order = [(facing_idx + 1)%4, (facing_idx - 1)%4, facing_idx]
                            elif current_tile.arrow_tile == 'left':
                                # Check Left (CCW), then Right (CW), then Straight
                                search_order = [(facing_idx - 1)%4, (facing_idx + 1)%4, facing_idx]
                            
                            for idx in search_order:
                                d = all_dirs[idx]
                                if d in candidates:
                                    exit_direction = d
                                    break
                        else:
                            # Default Straight
                            exit_direction = opposite_map[self.questy_entry_direction]
                            if exit_direction not in candidates: exit_direction = candidates[0]
                    else:
                        # Entering from side (T-Bone) -> Straight preferred
                        ideal = opposite_map[self.questy_entry_direction]
                        exit_direction = ideal if ideal in candidates else candidates[0]
                else:
                    # 4-way or other -> Straight preferred
                    ideal = opposite_map[self.questy_entry_direction]
                    exit_direction = ideal if ideal in candidates else candidates[0]

        if not exit_direction:
            # Should satisfy dead end logic above, but fallback
            self.state = GameState.LOST
            return

        self.questy_facing_direction = exit_direction
        
        # Check Win Condition
        if self.questy_pos == self.map_data.next_map_tile:
            # To strictly match AS, he walks INTO the void of the next map side
            # For now, reaching the tile is the win trigger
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
        
        # Interactions on new tile
        self._check_interactions()

    def _check_interactions(self):
        if not self.questy_pos: return
        r, c = self.questy_pos
        tile = self.map_data.get_tile(r, c)
        
        if tile.tile_type == 'pit':
            self.status_message = "Fell in a pit!"
            if self.verbose:
                print("Questy died of falling into a pit!")
            self.state = GameState.LOST
            return

        if tile.icon_type == 'key':
            tile.icon_type = None
            self.inventory.append('key')
            if self.verbose:
                print("Picked up main gate key!")
        
        if tile.icon_type == 'loot':
            tile.icon_type = None
            if self.verbose:
                print(f"Questy picked up loot at ({r}, {c}).")
            # AS Logic: Just pick it up. Logic for "lure" is handled in move determination 
            # (Questy sees loot -> overrides direction), but for this partial clone,
            # we are sticking to the basic wall-following/arrow logic provided in current implementation.
        
        if tile.tile_type == 'lever' and tile.pair_id is not None:
            if tile.pair_id in self.map_data.lever_doors:
                was_open = self.map_data.get_tile(*self.map_data.lever_doors[tile.pair_id]).is_open
                dr, dc = self.map_data.lever_doors[tile.pair_id]
                dt = self.map_data.get_tile(dr, dc)
                dt.is_open = not dt.is_open
                if self.verbose:
                    print(f"Lever {tile.pair_id} pressed, door at ({dr}, {dc}) {'closed' if was_open else 'opened'}.")

        if tile.tile_type == 'one_way_gate':
            # Closes behind him (prevents re-entry to this tile later)
            if not tile.blocked:
                tile.blocked = True