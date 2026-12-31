from level import MapData
import copy

DIRECTIONS = ('up', 'right', 'down', 'left')  # clockwise, same order as the original (N, E, S, W)
DELTAS = {'up': (-1, 0), 'right': (0, 1), 'down': (1, 0), 'left': (0, -1)}


def turn(direction, quarters):
    """Direction after this many clockwise quarter turns."""
    return DIRECTIONS[(DIRECTIONS.index(direction) + quarters) % 4]


class GameState:
    EDITING = 0
    RUNNING = 1
    WON = 2
    LOST = 3

class Arrow:
    def __init__(self, r, c, direction):
        self.pos = (r, c)
        self.direction = direction
        self.is_destroyed = False

class Thief:
    """The rogue of levels 22 and 32: moves like Questy, with his own interactions."""
    def __init__(self, r, c, direction):
        self.pos = (r, c)
        self.direction = direction
        self.arrived = False  # has just reached his tile (False: at the start, or waiting)
        self.mover = None

class Mover:
    """Bookkeeping of one walker (Questy, a boulder or a thief): see GameEngine._settle."""
    def __init__(self, ident, thief=None):
        self.ident = ident      # 0 = Questy, then the boulders and thieves
        self.thief = thief      # his Thief object, None for Questy and the boulders
        self.boulder = None     # its current (position, direction), None for Questy and the thieves
        self.gone = False       # fell in a pit, was killed, escaped
        self.moved = False      # has reached a new tile on this tick
        self.plan = None        # direction of the next step (None: cannot move)
        self.remaining = 0      # tiles left in the straight stretch planned at its first tile
        self.late = False       # was walled in once: no longer in step, always handled last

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
        self.questy_facing_direction = self.map_data.start_direction # Set from level data
        self.inventory = []
        self.held_axe: int | None = None # group_id of the held axe
        
        # Resources (Simulation Limits)
        self.available_loot = self.map_data.initial_loot
        self.available_gates = self.map_data.initial_gates
        
        # Boulders: list of tuples: ( (r, c), 'direction' | None )
        self.boulders = []
        
        # Arrows: list of Arrow objects
        self.arrows: list[Arrow] = []

        # Thieves still in play, and whether they were all dead when Questy unlocked the gate
        self.thieves: list[Thief] = []
        self.thief_dead_at_gate: bool | None = None
        self.questy_waiting = False  # walled in, waiting for a door to open

        # Placed items tracker (must be initialized before _reset_transient_mechanics)
        self.placed_items = {}

        # Set initial state for doors, gates, etc.
        self._reset_transient_mechanics()

        # Initialize boulders AFTER doors are set to their correct initial state.
        self._initialize_boulders()

        # --- Headless State Tracking ---
        self.active_loot = set() # Positions of loot currently on the map
        self.gem_collected = False # Whether the gem has been picked up

        # --- AI/Solver State Tracking (Initialize for consistency) ---
        self.items_triggered_count = 0
        self.event_log = []

    def _initialize_boulders(self):
        """Sets up the initial state and direction of boulders and thieves."""
        self.thieves = [Thief(*t) for t in self._original_map_data.thieves]
        self.thief_dead_at_gate = None
        self.questy_waiting = False
        self._order: list[Mover] = []  # walkers in the order the original handles them
        self._questy_mover: Mover | None = None
        self._boulder_movers: list[Mover] = []  # same indices as self.boulders
        self.boulders.clear()
        # Iterate over the original boulder positions from the source map data
        for r, c, direction in self._original_map_data.boulders:
            # Direction is now explicit from MapData (loaded from AS3 or Level File)
            self.boulders.append(((r, c), direction))
            if self.verbose:
                print(f"  [Boulder Init]: Boulder at ({r},{c}) starting with direction '{direction}'.")

    # --- Loot Placement Methods ---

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

        # New: Cannot place on a boulder's starting tile
        boulder_start_positions = { (r, c) for r, c, _ in self.map_data.boulders + self.map_data.thieves }
        if (row, col) in boulder_start_positions:
            return False

        # 3. Specific Restrictions based on Tile Type
        # Cannot place on Plates ('plate'), Start ('S'), NextMap ('F'), Gates ('G'), 
        # Lever Doors ('D'), Levers ('E'), Shooters ('H'), etc.
        # Basically, usually only allowed on '.' or 'O' (Basic Walkable)
        restricted_types = { # Added 'gem' to restricted types
            'start', 'finish', 'plate', 'gate', 'lever_door', 'lever', 'one_way_gate',
            'shooter', 'pit', 'ogre', 'axe', 'gem'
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

    def set_placements_from_list(self, placements: list[dict]) -> bool:
        """
        Clears existing placements and applies a new set from a list of dicts.
        Used for loading a saved state.
        Returns False if any placement is invalid.
        """
        if self.state != GameState.EDITING:
            return False

        self.clear_placements(silent=True)
        all_successful = True

        for item in placements:
            r, c, item_type = item.get('r'), item.get('c'), item.get('type')
            if r is None or c is None or not item_type:
                all_successful = False
                continue
            
            if item_type == 'loot':
                if not self.request_loot_placement(r, c):
                    all_successful = False
            elif item_type == 'one_way_gate':
                if not self.place_gate(r, c):
                    all_successful = False
        
        return all_successful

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
        if getattr(self, '_touched_tiles', None) is not None:
            self._touched_tiles.add((row, col))  # M10: restored by the next fast reset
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
    def clear_placements(self, silent: bool = False):
        """Removes user-placed items."""
        for (r, c), item_type in self.placed_items.items():
            tile = self.map_data.get_tile(r, c)
            if item_type == 'loot': self.available_loot += 1
            elif item_type == 'one_way_gate':
                tile.tile_type = 'walkable' # Revert to walkable
                self.available_gates += 1
        self.placed_items.clear()
        if self.verbose and not silent:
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
            self.gem_collected = False # Reset gem status on simulation start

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
        self.arrows.clear()
        self.gem_collected = False

    def _mutable_tile_positions(self):
        """Tiles a run can modify: doors, ogres, axes, one-way gates from the map (M10).

        Tiles where the user places a one-way gate are tracked separately in _touched_tiles.
        """
        if getattr(self, '_base_mutable', None) is None:
            src = self._original_map_data
            positions = set()
            groups = [src.lever_doors, src.ogres, src.axes]
            if src.thieves:  # a thief removes plates and gems
                groups.append(src.plates)
                positions.update(src.gems)
            for group in groups:
                for tiles in group.values():
                    positions.update(tiles)
            for r in range(src.rows):
                for c in range(src.cols):
                    if src.get_tile(r, c).tile_type == 'one_way_gate':
                        positions.add((r, c))
            self._base_mutable = frozenset(positions)
        return self._base_mutable

    def reset_level(self, fast=False):
        """
        Resets the entire level to its initial state, reapplying any user placements.
        This is the correct method for a headless agent to call for a full reset.

        fast=True (used by simulate_run, M10): instead of a full deep copy of the map, restore only
        the tiles a run can modify (see _mutable_tile_positions) from the original map.
        """
        if self.verbose:
            print("Game engine: Full level reset.")

        # Preserve user placements before resetting everything else
        saved_placements = list(self.placed_items.items())

        if fast and getattr(self, '_fast_map', False):
            orig = self._original_map_data
            for r, c in self._mutable_tile_positions() | self._touched_tiles:
                self.map_data.grid_data[r][c].__dict__ = orig.grid_data[r][c].__dict__.copy()
            self._touched_tiles = set()
        else:
            # Create a fresh, modifiable map from the original
            self.map_data = copy.deepcopy(self._original_map_data)
            self._touched_tiles = set()
            self._fast_map = fast
        
        # Reset all engine state
        self.state = GameState.EDITING
        self.status_message = "Reset"
        self.questy_pos = self.map_data.start_tile
        self.questy_facing_direction = self.map_data.start_direction
        self.questy_entry_direction = None
        self.inventory.clear()
        self.held_axe = None
        self.active_loot.clear()
        self.arrows.clear()
        self.gem_collected = False
        
        # For a hard reset, clear all placements and restore resource counts.
        self.placed_items.clear()
        self.available_loot = self.map_data.initial_loot
        self.available_gates = self.map_data.initial_gates

        # Re-apply user placements onto the fresh map data object.
        # This is crucial so that subsequent initializations see the correct state.
        for (r, c), item_type in saved_placements:
            if item_type == 'loot':
                self.request_loot_placement(r, c)
            elif item_type == 'one_way_gate':
                self.place_gate(r, c)

        self.items_triggered_count = 0
        self.event_log = [] # Stores sequence: ['KEY', 'OPEN_DOOR_1', 'LOOT_3_4']

        # This resets doors, ogres, etc., to their starting state on the fresh map.
        self._reset_transient_mechanics()
        self._initialize_boulders()

    def _reset_transient_mechanics(self):
        # Close all lever doors
        for door_list in self.map_data.lever_doors.values():
            for pos in door_list:
                self.map_data.get_tile(*pos).is_open = False

        # Reset one-way gates: map-loaded start closed, user-placed start open
        if getattr(self, '_fast_map', False):  # M10: only map gates and placed tiles can be gates
            candidates = self._mutable_tile_positions() | {p for p, t in self.placed_items.items() if t == 'one_way_gate'}
        else:
            candidates = ((r, c) for r in range(self.map_data.rows) for c in range(self.map_data.cols))
        for r, c in candidates:
                tile = self.map_data.get_tile(r, c)
                if tile.tile_type == 'one_way_gate':
                    # If it's a user-placed OWG, it starts open. Otherwise, it starts closed.
                    tile.blocked = not (self.placed_items.get((r, c)) == 'one_way_gate' or (r, c) in self.map_data.open_gates)

        # Revive all ogres (Now handles lists of positions for each ID)
        for ogre_list in self.map_data.ogres.values():
            for pos in ogre_list:
                self.map_data.get_tile(*pos).is_alive = True

        # Axes are now static tiles until picked up, reset handled by map deepcopy

    def _fire_arrow(self, shooter_pos: tuple[int, int]):
        """Creates and fires an arrow from a shooter tile."""
        shooter_tile = self.map_data.get_tile(*shooter_pos)
        if not shooter_tile or shooter_tile.tile_type != 'shooter' or not shooter_tile.firing_side:
            return

        # --- Corrected Arrow Firing Logic ---
        # The shooter's `firing_side` is the direction it FACES.
        # The arrow TRAVELS in this same direction.
        arrow_travel_direction = shooter_tile.firing_side
        
        # The arrow SPAWNS on the tile BEHIND the shooter.
        # This is the opposite of its facing/travel direction.
        spawn_direction_map = {'up': 'down', 'down': 'up', 'left': 'right', 'right': 'left'}
        spawn_direction = spawn_direction_map.get(arrow_travel_direction)
        
        r, c = shooter_pos
        deltas = {'up': (-1, 0), 'down': (1, 0), 'left': (0, -1), 'right': (0, 1)} # Standard deltas
        dr, dc = deltas.get(spawn_direction, (0, 0))
        start_r, start_c = r + dr, c + dc

        self.arrows.append(Arrow(start_r, start_c, arrow_travel_direction))
        if self.verbose:
            print(f"  [Arrow]: Fired from shooter at ({r},{c}), arrow starts at ({start_r},{start_c}) traveling '{arrow_travel_direction}'.")

    def is_tile_walkable_for_vision(self, r, c, has_key=None) -> bool:
        """
        Used for raycasting (Loot Distraction).
        Matches ActionScript 'LookForUnblockedFloor'.
        """
        md = self.map_data  # M10: inline get_tile (hot path)
        if not (0 <= r < md.rows and 0 <= c < md.cols): return False
        tile = md.grid_data[r][c]

        # AS Logic: Walls block vision
        if tile.tile_type == 'unwalkable': return False
        
        # Closed Lever Doors block vision
        if tile.tile_type == 'lever_door' and not tile.is_open: return False
        
        # Gates block vision UNLESS we have the key
        if tile.tile_type == 'gate' and not ('key' in self.inventory if has_key is None else has_key): return False
        
        # One-way gates block vision if they are already shut (blocked)
        # Note: AS oneWayGateMC sets "blocked=true" when shut.
        if tile.blocked: return False 
        
        return True

    def _is_walled_in(self, r, c, has_key):
        return not any(self.is_tile_walkable(r + dr, c + dc, has_key) for dr, dc in DELTAS.values())

    def _arrows_met_by_boulders(self):
        """A boulder rolling onto an arrow's tile stops it (otherwise they would cross unharmed)."""
        if self.arrows and self.boulders:
            boulders = {pos for pos, _ in self.boulders}
            self.arrows = [a for a in self.arrows if a.pos not in boulders]

    def _walked_into_arrow(self, pos):
        """True, and the arrow is spent, if someone just stepped onto an arrow's tile."""
        for arrow in self.arrows:
            if arrow.pos == pos:
                self.arrows.remove(arrow)
                return True
        return False

    def _thief_moves(self):
        """Directions the thieves will take this tick (None: he waits), from the current state."""
        return [self._thief_direction(thief) for thief in self.thieves]

    def _thief_direction(self, thief):
        r, c = thief.pos
        if thief.arrived:
            direction = self._check_loot_distraction(r, c, thief.direction, has_key=False)
            if direction is not None:
                return direction
        return self._choose_direction(r, c, thief.direction, self.map_data.get_tile(r, c), has_key=False)

    def _move_thieves(self, moves, settle_later=False):
        """
        Moves the thieves and applies their interactions (AnimatedTileData.as, tileID 243). They take
        loot bags and gems, flip levers, shut one-way gates and remove plates without firing. No key,
        no weapon. They die from ogres and pits here, from boulders and arrows in the collision checks.
        settle_later: leave the effects on the tiles they reach to _settle.
        """
        remaining = []
        for thief, direction in zip(self.thieves, moves):
            thief.arrived = direction is not None
            if direction is None:
                remaining.append(thief)
                continue
            thief.direction = direction
            r, c = thief.pos[0] + DELTAS[direction][0], thief.pos[1] + DELTAS[direction][1]
            tile = self.map_data.get_tile(r, c)
            if tile.tile_type == 'ogre' and tile.is_alive:
                self.event_log.append("THIEF_DIED_OGRE")
                continue
            thief.pos = (r, c)
            if self._walked_into_arrow(thief.pos):
                self.event_log.append("THIEF_DIED_ARROW")
                continue
            if tile.tile_type == 'pit':
                self.event_log.append("THIEF_DIED_PIT")
                continue
            if thief.pos == self.map_data.thief_exit:
                self.event_log.append("THIEF_ESCAPED")
                continue
            if not settle_later:
                self._thief_interactions(thief)
            remaining.append(thief)
        self.thieves = remaining
        self._crush_thieves()

    def _thief_interactions(self, thief):
        r, c = thief.pos
        tile = self.map_data.get_tile(r, c)
        if thief.pos in self.active_loot:
            self.active_loot.remove(thief.pos)
            self.event_log.append(f"THIEF_LOOT_{r}_{c}")
        elif tile.tile_type == 'gem' and not self.gem_collected:
            tile.tile_type = 'walkable'
            self.event_log.append("THIEF_GEM")
        elif tile.tile_type == 'plate':
            tile.tile_type, tile.group_id = 'walkable', None
            self.event_log.append(f"THIEF_PLATE_{r}_{c}")
        elif tile.tile_type == 'one_way_gate':
            tile.blocked = True
            self.event_log.append(f"THIEF_GATE_{r}_{c}")
        elif tile.tile_type == 'lever':
            for door in self.map_data.lever_doors.get(tile.group_id, []):
                door_tile = self.map_data.get_tile(*door)
                door_tile.is_open = not door_tile.is_open
            self.event_log.append(f"THIEF_LEVER_{tile.group_id}")

    def _crush_thieves(self):
        """Removes the thieves standing where a boulder is."""
        if not self.thieves: return
        boulders = {pos for pos, _ in self.boulders}
        alive = [t for t in self.thieves if t.pos not in boulders]
        if len(alive) < len(self.thieves):
            self.event_log.append("THIEF_DIED_BOULDER")
            self.thieves = alive

    def _choose_direction(self, r, c, heading, tile, has_key=None):
        """
        Questy's movement when no loot attracts him (AnimatedTileData.as, GoForward):
        straight ahead; if blocked with both sides open, the tile's arrow (a 4-way arrow turns right
        relative to the heading); otherwise right, left, then back. None if he cannot move on.
        What is behind him (e.g. a one-way gate that just shut) does not change the arrow rule.
        """
        def is_open(d):
            dr, dc = DELTAS[d]
            return self.is_tile_walkable(r + dr, c + dc, has_key)

        if is_open(heading):
            return heading
        right, back, left = (turn(heading, quarter) for quarter in (1, 2, 3))
        right_open, left_open = is_open(right), is_open(left)
        if right_open and left_open:
            if tile.arrow_four_way:
                return right
            if tile.arrow_tile and is_open(tile.arrow_tile):
                return tile.arrow_tile
            return None  # no usable arrow: Questy freezes there in the original game
        if right_open:
            return right
        if left_open:
            return left
        return back if is_open(back) else None

    def _check_loot_distraction(self, r, c, facing=None, has_key=None):
        """
        Replicates AnimatedTileData.as logic.
        Checks 4 directions (N, E, S, W) for visible loot.
        Returns direction string ('up', 'right', 'down', 'left') if distracted, else None.

        Ties (several closest bags at the same distance), as in UpdateLocation:
        - one of them is straight ahead: keep going forward;
        - otherwise follow the tile's directional arrow;
        - no arrow: the original hits a null reference and Questy keeps his normal movement.
        """
        if not self.active_loot:  # M9: nothing to see, skip the four raycasts
            return None
        if facing is None: facing = self.questy_facing_direction
        directions = ['up', 'right', 'down', 'left'] # 0, 1, 2, 3 in AS
        deltas = {
            'up': (-1, 0),
            'right': (0, 1),
            'down': (1, 0),
            'left': (0, -1)
        }

        min_dist = 9999
        closest = []  # directions of the bags at the minimum distance

        for d_idx, d_name in enumerate(directions):
            dr, dc = deltas[d_name]
            curr_r, curr_c = r + dr, c + dc
            dist = 1
            
            # Raycast
            while self.is_tile_walkable_for_vision(curr_r, curr_c, has_key):
                tile = self.map_data.get_tile(curr_r, curr_c)
                
                # Check for loot
                if (curr_r, curr_c) in self.active_loot:
                    if dist < min_dist:
                        min_dist = dist
                        closest = [d_name]
                    elif dist == min_dist:
                        closest.append(d_name)
                    break # Found loot in this direction, stop raycasting this line
                
                # Move next
                curr_r += dr
                curr_c += dc
                dist += 1
                
        if not closest:
            return None
        if facing in closest:
            return facing
        if len(closest) == 1:
            return closest[0]
        arrow = self.map_data.get_tile(r, c).arrow_tile
        if arrow and self.is_tile_walkable(r + deltas[arrow][0], c + deltas[arrow][1], has_key):
            return arrow
        return None

    def is_tile_walkable_for_boulder(self, r, c) -> bool:
        """
        Special walkability check for boulders.
        Boulders treat closed doors, closed gates, and walls as blocked.
        Boulders treat PITS as walkable (they fall in).
        """
        md = self.map_data  # M10: inline get_tile (hot path)
        if not (0 <= r < md.rows and 0 <= c < md.cols): return False
        tile = md.grid_data[r][c]
        
        # Walls
        if tile.tile_type == 'unwalkable': return False
        
        # Handle Lever Doors: For boulders, walkability is solely based on 'is_open'.
        # Their 'blocked' property is not considered here, as 'is_open' is the definitive state.
        if tile.tile_type == 'lever_door':
            return tile.is_open
        
        # For other tile types, check the general 'blocked' property (e.g., closed one-way gates).
        if tile.blocked: return False
        
        # Locked Gate (Boulders cannot open gates, so always blocked if it's a gate tile)
        # Assuming Boulders can't pass locked main gates unless opened?
        # AS3 Logic: Only checks blocked floors. 
        # But gate tile is 'gate'. If locked, it acts as a wall for entities usually.
        if tile.tile_type == 'gate': return False 
        
        return True

    def is_tile_walkable(self, r, c, has_key=None) -> bool:
        # Standard movement walkability check (has_key: None = Questy, False for a thief)
        md = self.map_data  # M10: inline get_tile (hot path)
        if not (0 <= r < md.rows and 0 <= c < md.cols): return False
        tile = md.grid_data[r][c]
        if tile.tile_type == 'unwalkable': return False
        if tile.blocked: return False # Closed one-way gate
        if tile.tile_type == 'lever_door' and not tile.is_open: return False
        if tile.tile_type == 'gate' and not ('key' in self.inventory if has_key is None else has_key): return False
        # Pits are considered "walkable" so Questy can enter them. The interaction check handles the death.
        return True

    def is_tile_walkable_for_arrow(self, r, c) -> bool:
        """Walkability check specifically for arrows."""
        md = self.map_data  # M10: inline get_tile (hot path)
        if not (0 <= r < md.rows and 0 <= c < md.cols): return False
        tile = md.grid_data[r][c] # Off map

        # Walls, closed doors, and shut gates block arrows
        if tile.tile_type == 'unwalkable': return False
        if tile.tile_type == 'lever_door' and not tile.is_open: return False
        if tile.tile_type == 'gate': return False # Only Questy can use the key (LookForUnblockedFloor)
        if tile.blocked: return False # Closed one-way gate

        # Arrows can pass through other things like pits, ogres, Questy, etc.
        return True

    def _move_boulders(self):
        """
        Moves all boulders one step if possible using correct priority logic.
        Refined Guide:
        1. Check Arrow on current tile (if valid exit).
        2. Check Forward.
        3. Check Right.
        4. Check Left.
        5. Check Back.
        6. Stay (Trapped).
        """
        if not self.boulders: return

        # Store positions of boulders at the start of the tick to prevent overlap logic issues
        # (Though boulders generally shouldn't pass through each other, simplistic collision
        # is often just "don't enter occupied tile")
        # For simplicity: Boulders can't enter a tile occupied by another boulder at START of tick.
        occupied_by_boulders = {pos for pos, _ in self.boulders}
        
        new_boulder_states = []
        
        deltas = {'up': (-1, 0), 'down': (1, 0), 'left': (0, -1), 'right': (0, 1)}
        planned = len(self._boulder_movers) == len(self.boulders)
        movers = []
        for mover in self._boulder_movers:  # those still rolling after this move are reset below
            mover.gone, mover.moved = True, False

        for i, (pos, direction) in enumerate(self.boulders):
            if not direction:
                # Should not happen with new init logic, but safe fallback
                new_boulder_states.append((pos, direction))
                movers.append(self._boulder_movers[i] if planned else None)
                continue

            r, c = pos
            mover = self._boulder_movers[i] if planned else None
            move_dir = mover.plan if planned else self._boulder_direction(r, c, direction)

            # 5. If still no move_dir, the boulder is trapped.
            if not move_dir:
                new_boulder_states.append((pos, direction))
                movers.append(mover)
                continue

            # Calculate target position
            dr, dc = deltas[move_dir]
            target_pos = (r + dr, c + dc)

            # --- Collision Check: Other Boulders ---
            # Primitive conflict resolution: If target is occupied by another boulder's OLD position, don't move.
            # (Refined logic would require resolving dependency chains, but simple blocking is safer for now)
            if target_pos in occupied_by_boulders:
                # Treat as a "Wall" -> Re-evaluate? 
                # For now, just stay put but update facing direction to where we WANTED to go?
                # Or just treat as transient block.
                # AS3 logic usually processes entities sequentially or concurrently.
                # Let's simple stay put if blocked by peer.
                new_boulder_states.append((pos, move_dir)) # Turn to face the way we wanted
                movers.append(mover)
                continue

            # --- Commit Move ---
            # Determine Interaction with Target Tile
            target_tile = self.map_data.get_tile(*target_pos)

            # If boulder moves off-map, it's destroyed.
            if not target_tile:
                if self.verbose: print(f"  [Boulder]: Fell off the map at {target_pos}.")
                continue

            # A. Pit Interaction
            if target_tile.tile_type == 'pit':
                if self.verbose: print(f"  [Boulder]: Fell into pit at {target_pos}.")
                # Boulder destroyed. Do not add to new_boulder_states.
                continue 
            
            # B. Mechanics Interaction (Plate, Lever, Gate, Ogre)
            # An ogre dies as soon as the boulder rolls towards it; the rest happens on arrival (_settle).
            if not planned or target_tile.tile_type == 'ogre':
                self._trigger_boulder_interactions(target_pos, target_tile)
            
            # Add to new state
            new_boulder_states.append((target_pos, move_dir))
            movers.append(mover)

        if planned:
            for mover, after in zip(movers, new_boulder_states):
                mover.gone = False
                mover.moved = mover.boulder[0] != after[0]
                mover.boulder = after
        self.boulders = new_boulder_states
        self._boulder_movers = movers if planned else []

    def _boulder_direction(self, r, c, heading):
        """Direction a boulder takes from this tile (GoForward: same rules as Questy), None if it cannot move."""
        def is_open(d):
            return self.is_tile_walkable_for_boulder(r + DELTAS[d][0], c + DELTAS[d][1])

        if not heading:
            return None
        if is_open(heading):
            return heading
        right, back, left = (turn(heading, quarter) for quarter in (1, 2, 3))
        right_open, left_open = is_open(right), is_open(left)
        if right_open and left_open:
            tile = self.map_data.get_tile(r, c)
            if tile.arrow_four_way:
                return right
            return tile.arrow_tile if tile.arrow_tile and is_open(tile.arrow_tile) else None
        if right_open:
            return right
        if left_open:
            return left
        return back if is_open(back) else None

    # --- Order of simultaneous arrivals ---

    def _sync_movers(self):
        """Creates the bookkeeping of the walkers at the start of a run (or if a caller changed them)."""
        if (self._questy_mover and len(self._boulder_movers) == len(self.boulders)
                and all(t.mover for t in self.thieves)):
            return
        self._questy_mover = Mover(0)
        others = sorted([(pos, i, None) for i, (pos, _) in enumerate(self.boulders)]
                        + [(t.pos, len(self.boulders) + i, t) for i, t in enumerate(self.thieves)],
                        key=lambda other: other[:2])
        self._boulder_movers = [None] * len(self.boulders)
        self._order = [self._questy_mover]
        for _, i, thief in others:
            mover = Mover(i + 1, thief)
            self._order.insert(1, mover)
            if thief: thief.mover = mover
            else:
                self._boulder_movers[i] = mover
                mover.boulder = self.boulders[i]
        self._settle(start=True)

    def _settle_tick(self, questy_moved):
        self._questy_mover.moved = questy_moved
        if self._original_map_data.thieves:
            alive = {id(t) for t in self.thieves}
            for mover in self._order:
                if mover.thief:
                    mover.gone, mover.moved = id(mover.thief) not in alive, mover.thief.arrived
        self._settle()

    def _settle(self, start=False):
        """
        End of a tick with several walkers: each one, in turn, acts on the tile it has just reached
        (lever, plate, gate...), then chooses its next step. So a lever flipped by a boulder counts
        for Questy's choice at that moment, neither before the boulder is there nor, if Questy is
        handled first, before his next tile.

        Order, as in the original (GreenSock's SimpleTimeline.addChild puts new animations first):
        the walker that most recently began a straight stretch comes first. One that had to wait
        walled in restarts on a 50 ms timer, hence just after the others, from then on.

        start: first choice of the run (nobody has moved yet).
        """
        order = self._order = [m for m in self._order if not m.gone]
        # In step first, then the late ones, then those still waiting.
        todo = order[:]
        if start:  # ToolboxPlayGo starts them in map order, Questy last, so that he ends up first
            todo.reverse()
        elif any(m.late or not m.moved for m in order):
            todo.sort(key=lambda m: int(m.late) if m.moved else 2)
        for mover in todo:
            arrived = mover.moved
            if arrived:
                mover.remaining -= 1
            has_key = None
            if mover.boulder:
                pos, heading = mover.boulder
                walkable = self.is_tile_walkable_for_boulder
                if arrived:
                    self._trigger_boulder_interactions(pos, self.map_data.get_tile(*pos))
                plan = heading if walkable(pos[0] + DELTAS[heading][0], pos[1] + DELTAS[heading][1]) \
                    else self._boulder_direction(*pos, heading)
            elif mover.thief:
                thief = mover.thief
                if arrived:
                    self._thief_interactions(thief)
                pos, heading = thief.pos, thief.direction
                walkable, has_key = self.is_tile_walkable, False
                plan = self._thief_direction(thief)
            else:
                if arrived:
                    self._check_interactions()
                    if self.state != GameState.RUNNING:
                        return
                pos, heading = self.questy_pos, self.questy_facing_direction
                walkable = self.is_tile_walkable
                if self.questy_entry_direction is None:
                    plan = heading  # first step
                else:
                    plan = self._check_loot_distraction(*pos) if arrived else None
                    if plan is None:
                        plan = self._choose_direction(*pos, heading, self.map_data.get_tile(*pos))

            if plan is None:
                mover.late, mover.remaining = True, 0
            elif plan != heading or mover.remaining <= 0:
                mover.remaining = 0
                dr, dc = DELTAS[plan]
                r, c = pos[0] + dr, pos[1] + dc
                while walkable(r, c) if has_key is None else walkable(r, c, has_key):
                    mover.remaining += 1
                    r, c = r + dr, c + dc
                if order[0] is not mover:
                    order.remove(mover)
                    order.insert(0, mover)
            mover.plan = plan

    def _trigger_boulder_interactions(self, pos, tile):
        """Handle side effects of a boulder entering a tile."""
        r, c = pos
        
        # 1. Kill Ogre
        if tile.tile_type == 'ogre' and tile.is_alive:
            tile.is_alive = False
            # Axe persistence is now implicit (tile-based), no need to update a list.
            if self.verbose: print(f"  [Boulder]: Crushed ogre at {pos}.")
            
        # 2. Trigger Plate
        if tile.tile_type == 'plate':
            # Simplified: Need mechanism to fire arrow.
            # Engine currently doesn't simulate arrow projectiles dynamically?
            # Assuming 'plate' logic needs to be robust. 
            if tile.group_id is not None and tile.group_id in self.map_data.shooters:
                for shooter_pos in self.map_data.shooters[tile.group_id]:
                    self._fire_arrow(shooter_pos)
            self.event_log.append(f"TRIGGERED_PLATE_{tile.group_id}")

        # 3. Trigger Lever
        if tile.tile_type == 'lever' and tile.group_id is not None:
            if tile.group_id in self.map_data.lever_doors:
                for door_pos in self.map_data.lever_doors[tile.group_id]:
                    door_tile = self.map_data.get_tile(*door_pos)
                    door_tile.is_open = not door_tile.is_open
                if self.verbose: print(f"  [Boulder]: Flipped lever group {tile.group_id}.")

        # 4. Close One-Way Gate
        if tile.tile_type == 'one_way_gate':
            if not tile.blocked:
                tile.blocked = True
                if self.verbose: print(f"  [Boulder]: Closed one-way gate at {pos}.")

    def _check_boulder_collisions(self):
        """Checks if Questy has been hit by a boulder after movement."""
        # This needs to handle the case where self.questy_pos is None during reset
        if self.questy_pos is None: return False
        boulder_positions = {pos for pos, _ in self.boulders}
        if self.questy_pos in boulder_positions:
            self.state = GameState.LOST
            self.status_message = "Crushed by a boulder!"
            if self.verbose:
                print(f"Game engine: Questy was crushed by a boulder at {self.questy_pos}!")
            return True
        return False

    def _move_arrows(self):
        """Moves all active arrows and handles their collisions."""
        if not self.arrows:
            return

        # In the original ActionScript, an arrow's speed is baseTime / 3, while
        # Questy's is baseTime. This means an arrow is 3x faster. To simulate this,
        # we will move the arrow 3 times within a single engine tick.
        deltas = {'up': (-1, 0), 'down': (1, 0), 'left': (0, -1), 'right': (0, 1)}
        
        for arrow in self.arrows:
            if arrow.is_destroyed:
                continue

            # Arrow moves three times per tick to match original game's 3x speed.
            for _ in range(3):
                if arrow.is_destroyed: break

                dr, dc = deltas[arrow.direction]
                next_r, next_c = arrow.pos[0] + dr, arrow.pos[1] + dc

                # 1. Check if next tile is walkable for an arrow
                if not self.is_tile_walkable_for_arrow(next_r, next_c):
                    arrow.is_destroyed = True
                    if self.verbose: print(f"  [Arrow]: Destroyed by wall/door at ({next_r},{next_c}).")
                    break

                # 2. Move arrow
                arrow.pos = (next_r, next_c)

                # 3. Check for collisions on the new tile
                # Questy collision
                if arrow.pos == self.questy_pos:
                    self.state = GameState.LOST
                    self.status_message = "Shot by an arrow!"
                    arrow.is_destroyed = True
                    if self.verbose: print(f"  [Arrow]: Hit Questy at {arrow.pos}!")
                    break

                # Thief collision
                if any(t.pos == arrow.pos for t in self.thieves):
                    self.thieves = [t for t in self.thieves if t.pos != arrow.pos]
                    arrow.is_destroyed = True
                    self.event_log.append("THIEF_DIED_ARROW")
                    break

                # Ogre collision
                target_tile = self.map_data.get_tile(*arrow.pos)
                if target_tile and target_tile.tile_type == 'ogre' and target_tile.is_alive:
                    target_tile.is_alive = False
                    # Axe persistence is now implicit.
                    arrow.is_destroyed = True
                    if self.verbose: print(f"  [Arrow]: Killed ogre at {arrow.pos}.")
                    break

                # Boulder collision
                boulder_positions = {pos for pos, _ in self.boulders}
                if arrow.pos in boulder_positions:
                    # As in CheckForCollision: the arrow bounces off, the boulder keeps rolling.
                    arrow.is_destroyed = True
                    if self.verbose: print(f"  [Arrow]: Bounced off a boulder at {arrow.pos}.")
                    break

        # Cleanup destroyed arrows
        self.arrows = [a for a in self.arrows if not a.is_destroyed]

        # Final check if Questy was hit during the arrow movement phase
        if self.state == GameState.LOST and "arrow" in self.status_message:
            return True # Indicates a game-ending event occurred
        
        return False


    def tick(self):
        """
        Advances the simulation by one step.
        """
        if self.state != GameState.RUNNING:
            return

        # Without boulders or thieves, Questy is alone: he decides below, at the start of his step.
        several = bool(self.boulders or self.thieves)
        if several:
            self._sync_movers()

        # --- 0. Move Boulders & Check for Immediate Collision ---
        self._move_boulders()
        self._arrows_met_by_boulders()
        self._crush_thieves()
        if self._check_boulder_collisions():
            return # Questy was crushed, stop the tick

        # --- 0.5. Move Arrows & Check for Immediate Collision ---
        questy_was_shot = self._move_arrows()
        if questy_was_shot:
            return # Questy was crushed, stop the tick

        r, c = self.questy_pos
        current_tile = self.map_data.get_tile(r, c)
        thief_moves = [t.mover.plan for t in self.thieves]

        # --- 1. Handle the very first move ---
        # On the first tick, Questy has no entry_direction. His move is determined
        # solely by his initial facing direction, set from the level data.
        if self.questy_entry_direction is None:
            exit_direction = self.questy_facing_direction
            if self.verbose:
                print(f"Game engine: First move. Using initial direction: '{exit_direction}'")
        else:
            # --- Pre-Move Interaction Check (AS3 "UpdateLocation" logic) ---
            # The original game checks for plate triggers on the tile Questy is *leaving*.
            if current_tile.tile_type == 'plate' and current_tile.group_id is not None and not self.questy_waiting:
                if current_tile.group_id in self.map_data.shooters:
                    for shooter_pos in self.map_data.shooters[current_tile.group_id]:
                        self._fire_arrow(shooter_pos)
                    self.event_log.append(f"TRIGGERED_PLATE_{current_tile.group_id}")

            # --- 2. Loot Distraction Check (Priority Over Normal AI) ---
            distraction_dir = None if self.questy_waiting or several else self._check_loot_distraction(r, c)
            
            exit_direction = None
            
            if distraction_dir:
                if self.verbose: print(f"Game engine : Questy sees loot to the {distraction_dir}!")
                exit_direction = distraction_dir
            else:
                # --- 3. Standard movement ---
                exit_direction = (self._questy_mover.plan if several else
                                  self._choose_direction(r, c, self.questy_facing_direction, current_tile))
                if exit_direction is None:
                    # Walled in: like the original, wait for a door to open, as long as something
                    # else is moving. A junction without an arrow freezes him for good.
                    if self._is_walled_in(r, c, None) and (self.thieves or self.boulders or self.arrows):
                        self.questy_waiting = True
                        self._move_thieves(thief_moves, settle_later=True)
                        if several: self._settle_tick(questy_moved=False)
                        return
                    self.status_message = "Stuck!"
                    self.state = GameState.LOST
                    return

        if not exit_direction:
            self.state = GameState.LOST
            return

        self.questy_waiting = False
        self.questy_facing_direction = exit_direction
        
        # Check Win Condition
        if self.questy_pos == self.map_data.next_map_tile:
            if self.verbose:
                # Check if a gem exists in the level at all.
                if self.map_data.gems:
                    if self.gem_collected:
                        print("Questy reached the end of the level and collected the gem!")
                    else:
                        print("Questy reached the end of the level but missed the gem!")
                else: # No gem in this level
                    print("Questy reached the end of the level!")
            self.status_message = "Level Complete!"
            self.state = GameState.WON
            return

        if self.thieves:
            self._move_thieves(thief_moves, settle_later=True)

        # Execute Move
        nr, nc = self.questy_pos
        if exit_direction == 'up': nr -= 1; self.questy_entry_direction = 'down'
        elif exit_direction == 'down': nr += 1; self.questy_entry_direction = 'up'
        elif exit_direction == 'left': nc -= 1; self.questy_entry_direction = 'right'
        elif exit_direction == 'right': nc += 1; self.questy_entry_direction = 'left'
        
        self.questy_pos = (nr, nc)
        if self._walked_into_arrow(self.questy_pos):
            self.state = GameState.LOST
            self.status_message = "Shot by an arrow!"
            return
        
        # Interactions
        if several:
            self._settle_tick(questy_moved=True)
        else:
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
            self.event_log.append("DIED_PIT")
            return

        if (r, c) == self.map_data.gate_tile and self._original_map_data.thieves:
            self.thief_dead_at_gate = not self.thieves

        if (r, c) == self.map_data.key_tile and 'key' not in self.inventory:
            self.inventory.append('key')
            self.event_log.append("KEY_GATE")
            if self.verbose:
                print("Game engine : Picked up main gate key!")

        if tile.tile_type == 'axe':
            axe_id = tile.group_id
            current_pos = (r, c)

            # Remove the visual of the picked-up axe from the map
            tile.tile_type = 'walkable'
            tile.group_id = None

            if self.held_axe is None:
                # Pick up new axe
                self.held_axe = axe_id
                self.event_log.append(f"GOT_AXE_{axe_id}")
                if self.verbose: print(f"Game engine : Picked up axe {axe_id}.")
            else:  # Swapping axes
                # Place the OLD axe on the current tile
                old_axe_id = self.held_axe
                tile.tile_type = 'axe' # This tile becomes an axe again
                tile.group_id = old_axe_id

                if self.verbose: print(f"Game engine : Dropped axe {self.held_axe} and picked up axe {axe_id}.")

                # Hold the new axe
                self.held_axe = axe_id
                self.event_log.append(f"GOT_AXE_{axe_id}")
        
        if tile.tile_type == 'ogre' and tile.is_alive:
            if self.held_axe == tile.group_id:
                tile.is_alive = False
                if self.verbose: print(f"Game engine : Defeated ogre {tile.group_id}!")
                self.event_log.append(f"KILLED_OGRE_{tile.group_id}")
            else:
                self.state = GameState.LOST
                self.status_message = "Killed by an ogre!"
                if self.verbose: print(f"Game engine : Questy killed by ogre {tile.group_id}!")
                self.event_log.append(f"DIED_OGRE_{tile.group_id}")

        if (r, c) in self.active_loot:
            self.active_loot.remove((r, c))
            self.items_triggered_count += 1
            self.event_log.append(f"USED_LOOT_{r}_{c}")
            if self.verbose:
                print(f"Game engine : Questy picked up loot at ({r}, {c}).")
        
        if tile.tile_type == 'gem' and not self.gem_collected:
            self.gem_collected = True
            self.event_log.append("GOT_GEM")
            if self.verbose:
                print(f"Game engine : Questy picked up the gem at ({r}, {c})!")

        if tile.tile_type == 'one_way_gate':
            if not tile.blocked:
                tile.blocked = True
                self.event_log.append(f"CLOSED_GATE_{r}_{c}")
                # Check if this was a user-placed gate
                if (r, c) in self.placed_items and self.placed_items[(r, c)] == 'one_way_gate':
                    self.items_triggered_count += 1
                if self.verbose: print(f"  [Questy]: Closed one-way gate at {self.questy_pos}.")

        if tile.tile_type == 'lever' and tile.group_id is not None:
            group_id = tile.group_id
            if group_id in self.map_data.lever_doors:
                self.event_log.append(f"OPEN_DOOR_{group_id}")
                for door_pos in self.map_data.lever_doors[group_id]:
                    door_tile = self.map_data.get_tile(*door_pos)
                    if door_tile:
                        door_tile.is_open = not door_tile.is_open
                if self.verbose:
                    state = "opened" if self.map_data.get_tile(*self.map_data.lever_doors[group_id][0]).is_open else "closed"
                    print(f"Game engine : Questy flipped lever for door group {group_id}, which are now {state}.")

    def _check_boulder_collisions(self):
        """Checks if Questy has been hit by a boulder after movement."""
        # This needs to handle the case where self.questy_pos is None during reset
        if self.questy_pos is None: return False
        boulder_positions = {pos for pos, _ in self.boulders}
        if self.questy_pos in boulder_positions:
            self.state = GameState.LOST
            self.status_message = "Crushed by a boulder!"
            if self.verbose:
                print(f"Game engine: Questy was crushed by a boulder at {self.questy_pos}!")
            return True
        return False
    
    def _dynamic_tile_positions(self):
        """Tiles whose state can change during a run (doors, one-way gates, ogres, axes)."""
        if getattr(self, '_fast_map', False):  # M10: same set, without scanning the whole grid
            return sorted(self._mutable_tile_positions() | {p for p, t in self.placed_items.items() if t == 'one_way_gate'})
        positions = set()
        for group in (self.map_data.lever_doors, self.map_data.ogres, self.map_data.axes):
            for tiles in group.values():
                positions.update(tiles)
        for r in range(self.map_data.rows):
            for c in range(self.map_data.cols):
                if self.map_data.get_tile(r, c).tile_type == 'one_way_gate':
                    positions.add((r, c))
        return sorted(positions)

    def _state_signature(self, dynamic_tiles):
        """Hashable snapshot of everything that determines the rest of the run."""
        tiles = tuple((t.tile_type, t.group_id, t.is_open, t.blocked, t.is_alive) for t in dynamic_tiles)
        return (
            self.questy_pos, self.questy_entry_direction, self.questy_facing_direction,
            tuple(self.inventory), self.held_axe, frozenset(self.active_loot), self.gem_collected,
            tuple(self.boulders),
            tuple((a.pos, a.direction) for a in self.arrows if not a.is_destroyed),
            tiles, self.questy_waiting,
            tuple((t.pos, t.direction, t.arrived) for t in self.thieves),
            tuple((m.ident, m.plan, m.remaining, m.late) for m in self._order),
        )

    def simulate_run(self, placement_plan: list[dict], max_ticks: int = 2000):
        """
        Runs a full, headless simulation for AI training or analysis.
        It resets the engine, applies a placement plan, runs the simulation,
        and returns a detailed report.
        
        Args:
            placement_plan: A list of dictionaries, where each dictionary
                            represents an item to place.
                            Example: [{'type': 'loot', 'r': 5, 'c': 3}, ...]
            max_ticks: The maximum number of steps before the simulation is
                       terminated to prevent infinite loops.
            
        Returns:
            A dictionary containing a detailed report of the simulation run.
        """
        # 1. Reset the engine to a clean, original state
        self.reset_level(fast=True)

        # 2. Apply the AI's placement plan
        for item in placement_plan:
            item_type = item.get('type', '').lower()
            r, c = item.get('r'), item.get('c')
            if item_type == 'loot':
                self.request_loot_placement(r, c)
            elif item_type == 'one_way_gate':
                self.place_gate(r, c)

        # 3. Start the simulation and run the loop
        self.start_simulation()
        
        ticks = 0
        path_history = [self.questy_pos]
        unique_tiles = {self.questy_pos}

        # Loop detection: the engine is deterministic, so if the complete game state repeats,
        # the run is an infinite loop. Stop right away instead of simulating up to max_ticks.
        # The outcome is reported exactly like a max_ticks timeout (same cause prefix).
        # M9: resolve the dynamic tiles once (map_data is fixed for the whole run after start).
        dynamic_tiles = [self.map_data.get_tile(r, c) for r, c in self._dynamic_tile_positions()]
        seen_states = set()
        loop_detected = False

        while self.state == GameState.RUNNING and ticks < max_ticks:
            state = self._state_signature(dynamic_tiles)
            if state in seen_states:
                loop_detected = True
                break
            seen_states.add(state)
            self.tick()
            ticks += 1
            if self.questy_pos:
                path_history.append(self.questy_pos)
                unique_tiles.add(self.questy_pos)

        if self.state == GameState.RUNNING and (loop_detected or ticks >= max_ticks):
            self.state = GameState.LOST
            self.status_message = ("Exceeded max ticks (infinite loop detected)" if loop_detected
                                   else "Exceeded max ticks (infinite loop?)")

        # 4. Generate Report
        exit_pos = self.map_data.next_map_tile
        final_pos = self.questy_pos if self.questy_pos else path_history[-1]
        final_dist = abs(final_pos[0] - exit_pos[0]) + abs(final_pos[1] - exit_pos[1])

        # RETURN UPDATED REPORT
        return {
            'success': self.state == GameState.WON,
            'steps': ticks,
            'cause_of_death': self.status_message if self.state == GameState.LOST else None,
            'gem_collected': self.gem_collected,
            'unique_tiles_visited': len(unique_tiles),
            'final_distance_to_exit': final_dist,
            'path_history': path_history,
            'has_gate_key': 'key' in self.inventory,
            'items_triggered': self.items_triggered_count,
            'event_log': self.event_log,
            'thief_dead': self.thief_dead_at_gate,
        }