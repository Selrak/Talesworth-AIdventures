import copy
import re
import sys
import argparse
from original_levels import ORIGINAL_LEVELS

class GridTileData:
    def __init__(self, row, col, tile_type):
        """
        Represents a single tile in the 2D grid.
        """
        self.row = row
        self.col = col
        self.tile_type = tile_type 

        # State flags
        self.blocked = False 
        
        # Navigation
        # Updated to allow absolute directions ('up', 'down', etc) from AS3 levels
        self.arrow_tile = None 
        self.arrow_four_way = False  # 4-way arrow: turn right relative to the heading
        
        # Groupings (doors/levers, shooters/plates)
        self.group_id: int | None = None
        self.firing_side: str | None = None
        
        # State for doors
        self.is_open = False 

        # State for ogres
        self.is_alive = True

    def set_arrow_tile(self, direction: str):
        # Updated validation to include absolute directions used by AS3 levels
        valid_dirs = ('left', 'right', 'up', 'down')
        if direction in valid_dirs:
            self.arrow_tile = direction

class LevelStats:
    """A simple data class to hold computed level statistics."""
    def __init__(self):
        self.walkable_tiles = 0
        self.pits = 0
        self.arrow_tiles = 0
        self.gems = 0
        self.boulders = 0
        self.shooters = 0
        self.plates = 0
        self.doors = 0
        self.levers = 0
        self.green_ogres = 0
        self.green_axes = 0
        self.red_ogres = 0
        self.red_axes = 0
        self.placeable_tiles = 0

class MapData:
    def __init__(self, rows: int, cols: int):
        self.rows = rows
        self.cols = cols
        self.grid_data = [[GridTileData(r, c, 'unwalkable') for c in range(cols)] for r in range(rows)]

        self.start_tile = None
        self.start_direction = 'right' # Default direction
        self.next_map_tile = None
        self.next_map_side = None
        self.gate_tile = None
        
        # Boulders list: Stores tuples of (row, col, direction_string)
        # direction_string is 'up', 'down', 'left', 'right'
        self.boulders: list[tuple[int, int, str]] = []
        self.key_tile = None

        # Thieves (rogueMC): list of (row, col, direction). See engine._move_thieves.
        self.thieves: list[tuple[int, int, str]] = []
        self.thief_exit: tuple[int, int] | None = None  # side door a thief escapes through
        self.open_gates: set[tuple[int, int]] = set()   # one-way gates of the map that start open
        self.gem_unreachable = False  # the thief always takes it first (level 32)

        # Resource counts loaded from the level file
        self.initial_loot = 2
        self.initial_gates = 1

        # Dictionaries for O(1) access to special tiles
        self.lever_doors: dict[int, list[tuple[int, int]]] = {} 
        self.levers: dict[int, list[tuple[int, int]]] = {}
        self.ogres: dict[int, list[tuple[int, int]]] = {}
        self.axes: dict[int, list[tuple[int, int]]] = {}
        self.plates: dict[int, list[tuple[int, int]]] = {}      
        self.shooters: dict[int, list[tuple[int, int]]] = {}    

        # Gem locations
        self.gems: set[tuple[int, int]] = set()

        # Level statistics
        self.stats = LevelStats()

    def __deepcopy__(self, memo):
        """Fast deep copy (M3): only what a run can mutate gets new objects.

        Tiles are copied attribute by attribute (they hold the mutable state: tile_type, is_open,
        blocked, is_alive, group_id), containers get new lists/dicts/sets, and immutable values
        (tuples, ints, strings) are shared. Much faster than copy.deepcopy's generic recursion,
        which the engine pays twice per simulated genome.
        """
        new = MapData.__new__(MapData)
        new.__dict__.update(self.__dict__)
        memo[id(self)] = new

        def copy_tile(tile):
            t = GridTileData.__new__(GridTileData)
            t.__dict__ = tile.__dict__.copy()
            return t

        new.grid_data = [[copy_tile(t) for t in row] for row in self.grid_data]
        new.boulders = list(self.boulders)
        new.gems = set(self.gems)
        new.thieves = list(self.thieves)
        new.open_gates = set(self.open_gates)
        for name in ('lever_doors', 'levers', 'ogres', 'axes', 'plates', 'shooters'):
            setattr(new, name, {k: list(v) for k, v in getattr(self, name).items()})
        new.stats = copy.copy(self.stats)
        return new

    def get_tile(self, row: int, col: int) -> GridTileData | None:
        if 0 <= row < self.rows and 0 <= col < self.cols:
            return self.grid_data[row][col]
        return None

    def set_start_tile(self, row: int, col: int, direction: str = 'right'):
        self.start_tile = (row, col)
        self.start_direction = direction
        self.get_tile(row, col).tile_type = 'walkable' # Start tile is always walkable

    def set_next_map_tile(self, row: int, col: int, next_map_side: str):
        self.next_map_tile = (row, col)
        self.next_map_side = next_map_side
        self.get_tile(row, col).tile_type = 'walkable'

    def set_gate_tile(self, row: int, col: int):
        self.gate_tile = (row, col)
        self.get_tile(row, col).tile_type = 'gate'

    def set_key_tile(self, row: int, col: int):
        self.key_tile = (row, col)

    def get_stats(self) -> LevelStats:
        """Returns the raw LevelStats data object."""
        return self.stats

def load_level_from_file(filename: str, verbose: bool = False) -> MapData:
    with open(filename, 'r', encoding='utf-8') as f:
        all_lines = [line.rstrip('\n') for line in f.readlines()]

    if not any(line.strip() for line in all_lines):
        raise ValueError("Level file is empty or contains only whitespace.")

    # Parse resource header
    has_resource_header = False # Changed to False
    first_map_line_index = 0

    for i, line in enumerate(all_lines):
        if line.strip():
            match = re.match(r"^\$\s*(\d+)\s*→\s*(\d+)", line.strip())
            if match:
                has_resource_header = True
                first_map_line_index = i + 1
            break # Stop after finding the first non-empty line

    if not has_resource_header:
        message = "Missing max number of loot bags / one way gates in level file!"
        if verbose:
            print(f"Level Loading : {message}")
        raise ValueError(message)

    # Re-parse the header line to get the values now that we know it exists
    match = re.match(r"^\$\s*(\d+)\s*→\s*(\d+)", all_lines[first_map_line_index - 1].strip())
    initial_loot = int(match.group(1))
    initial_gates = int(match.group(2))

    # Collect map lines, stopping at the first comment or end of file.
    map_lines = []
    for line in all_lines[first_map_line_index:]:
        stripped_line = line.strip()
        if stripped_line.startswith('#'): # Stop if we hit the stats/comments section
            break
        # We only consider non-empty lines as part of the map grid
        if stripped_line:
            map_lines.append(line)

    # TYPE_CHARS_FOR_SLOTTING defines the characters that mark the beginning of a new tile slot. It must include 'Z' for the new arrow tile syntax.
    TYPE_CHARS_FOR_SLOTTING = {'X', 'O', '.', 'S', 'F', 'G', 'K', 'P', 'H', 'T', 'A', 'D', 'E', '*', 'B', '→', 'Z', 'Y', 'R', 'V'}
    parsed_slots = []
    for line in map_lines:
        slots = []
        cur = ""
        for char in line:
            if char in TYPE_CHARS_FOR_SLOTTING and cur:
                slots.append(cur)
                cur = ""
            cur += char
        if cur: slots.append(cur)
        parsed_slots.append(slots)

    # Validate that all rows have the same number of columns
    if parsed_slots and any(len(row) != len(parsed_slots[0]) for row in parsed_slots):
        first_row_len = len(parsed_slots[0])
        raise ValueError(f"Inconsistent row lengths in level file. First row has {first_row_len} tiles, but other rows have different counts.")

    rows = len(parsed_slots)
    cols = len(parsed_slots[0])
    map_data = MapData(rows, cols)

    # Set resource counts on the map_data object
    map_data.initial_loot = initial_loot
    map_data.initial_gates = initial_gates
    
    # --- Pre-computation for placeable tile check ---
    # Gather all special tile locations that block placement.
    boulder_starts = set()
    for r_b, c_b, _ in map_data.boulders:
        boulder_starts.add((r_b, c_b))

    restricted_types = {
        'start', 'finish', 'plate', 'gate', 'lever_door', 'lever', 'one_way_gate',
        'shooter', 'pit', 'ogre', 'axe', 'gem'
    }

    # ---

    start_pos: tuple[int, int] | None = None
    finish_pos: tuple[int, int] | None = None
    gate_pos: tuple[int, int] | None = None
    key_pos: tuple[int, int] | None = None
    for r, line in enumerate(parsed_slots): # Iterate through each row and column of the parsed map
        for c, raw_slot in enumerate(line):
            slot = (raw_slot + "   ")[:4]
            t_char, id_char, f_char = slot[0], slot[1], slot[2]
            
            tile = map_data.get_tile(r, c)
            tile_type = 'unwalkable'

            if t_char in ('.', 'O', 'S', 'F', 'K', 'B', 'R', 'V'): tile_type = 'walkable'
            elif t_char == 'G': tile_type = 'gate'
            elif t_char == 'D': tile_type = 'lever_door'
            elif t_char == 'T': tile_type = 'ogre'
            elif t_char == 'A': tile_type = 'axe'
            elif t_char == 'E': tile_type = 'lever'
            elif t_char == 'P': tile_type = 'plate'
            elif t_char == 'H': tile_type = 'shooter' # Shooter tile
            elif t_char == '*': tile_type = 'pit'
            elif t_char == 'Y': tile_type = 'gem'
            elif t_char == '→':
                tile_type = 'one_way_gate'
                tile.blocked = id_char != 'o' # OWGs loaded from map files start closed, except '→o'
                if id_char == 'o': map_data.open_gates.add((r, c))
            elif t_char == 'Z': # Arrow Tile
                tile_type = 'walkable' # Arrow tiles are always walkable
                map_data.stats.arrow_tiles += 1
                dir_map = {'n': 'up', 's': 'down', 'e': 'right', 'w': 'left'} # Map char to direction string
                direction = dir_map.get(id_char, None)
                if direction:
                    tile.set_arrow_tile(direction)

            tile.tile_type = tile_type

            if tile.tile_type == 'walkable':
                map_data.stats.walkable_tiles += 1
            if tile.tile_type == 'pit':
                map_data.stats.pits += 1

            if tile.tile_type == 'gem':
                map_data.gems.add((r, c))
                map_data.stats.gems += 1
            
            if t_char == 'S':
                if start_pos: raise ValueError(f"Multiple start tiles ('S') found. Only one is allowed. Found at {start_pos} and ({r},{c}).")
                start_pos = (r, c)
                # New: Parse start direction from 'Sn', 'Se', etc.
                dir_map = {'n': 'up', 'e': 'right', 's': 'down', 'w': 'left'}
                start_dir = dir_map.get(id_char, 'right') # Default to 'right' if no direction specified
                map_data.start_direction = start_dir
            elif t_char == 'F':
                if finish_pos: raise ValueError(f"Multiple finish tiles ('F') found. Only one is allowed. Found at {finish_pos} and ({r},{c}).")
                finish_pos = (r, c)
            elif t_char == 'R':
                direction = {'n': 'up', 'e': 'right', 's': 'down', 'w': 'left'}.get(id_char)
                if not direction:
                    raise ValueError(f"Invalid direction '{id_char}' for the thief at ({r},{c}). Expected 'n', 's', 'e', or 'w'.")
                map_data.thieves.append((r, c, direction))
            elif t_char == 'V':
                map_data.thief_exit = (r, c)
            elif t_char == 'B': 
                # Parse Boulder Direction from id_char (n, e, s, w)
                # Defaults to None if missing, but readme implies strict keys for directions
                dir_map = {'n': 'up', 'e': 'right', 's': 'down', 'w': 'left'} # Map char to direction string
                direction = dir_map.get(id_char, None)
                map_data.boulders.append((r, c, direction))
                
            elif t_char == 'G': 
                if gate_pos: raise ValueError(f"Multiple gates ('G') found. Only one is allowed. Found at {gate_pos} and ({r},{c}).")
                gate_pos = (r, c)
            elif t_char == 'K':
                if key_pos: raise ValueError(f"Multiple keys ('K') found. Only one is allowed. Found at {key_pos} and ({r},{c}).") # Key tile
                key_pos = (r, c)
            elif t_char == 'Z': # New: Arrow Tile
                dir_map = {'n': 'up', 's': 'down', 'e': 'right', 'w': 'left'}
                map_data.stats.arrow_tiles += 1
                direction = dir_map.get(id_char, None)
                if direction:
                    tile.set_arrow_tile(direction)
                    tile.arrow_four_way = f_char == 'r'
                else:
                    raise ValueError(f"Invalid direction '{id_char}' for arrow tile at ({r},{c}). Expected 'n', 's', 'e', or 'w'.")
            if id_char != ' ' and t_char != 'B': # Exclude boulder direction char
                # --- Placeable Tile Check ---
                is_placeable = True
                if tile.tile_type not in ('walkable', 'arrow'): is_placeable = False
                if (r, c) == start_pos: is_placeable = False
                if (r, c) == finish_pos: is_placeable = False
                if (r, c) == key_pos: is_placeable = False
                if (r, c) in boulder_starts: is_placeable = False
                if t_char in restricted_types: is_placeable = False
                if is_placeable: map_data.stats.placeable_tiles += 1
                # ---
                try:
                    gid = int(id_char)
                    tile.group_id = gid
                    if t_char == 'D': 
                        if gid not in map_data.lever_doors: map_data.lever_doors[gid] = []
                        map_data.lever_doors[gid].append((r, c))
                    elif t_char == 'E': 
                        if gid not in map_data.levers: map_data.levers[gid] = []
                        map_data.levers[gid].append((r, c))
                    elif t_char == 'T':
                        if gid not in map_data.ogres: map_data.ogres[gid] = []
                        map_data.ogres[gid].append((r, c))
                    elif t_char == 'A':
                        if gid not in map_data.axes: map_data.axes[gid] = []
                        map_data.axes[gid].append((r, c))
                    elif t_char == 'P': 
                        if gid not in map_data.plates: map_data.plates[gid] = []
                        map_data.plates[gid].append((r, c))
                    elif t_char == 'H': 
                        if gid not in map_data.shooters: map_data.shooters[gid] = []
                        map_data.shooters[gid].append((r, c))
                except ValueError: pass # Ignore if id_char is not an integer
            # This condition is for parsing firing_side for shooter tiles in custom levels
            if t_char == 'H' and f_char in {'n','e','s','w'}: # Check for direction chars
                side_map = {'n':'up', 'e':'right', 's':'down', 'w':'left'}
                tile.firing_side = side_map[f_char]

    # --- New Validation: Check for orphan ogres ---
    for ogre_id in map_data.ogres.keys():
        if ogre_id not in map_data.axes and map_data.ogres[ogre_id]:
            message = f"Ogre with ID {ogre_id} at {map_data.ogres[ogre_id]} has no corresponding axe."
            if verbose: print(f"Level Loading Error: {message}")
            raise ValueError(message)

    if not start_pos:
        message = "Level must have exactly one start tile ('S'). Found 0."
        if verbose: print(f"Level Loading Error: {message}")
        raise ValueError(message)

    if not finish_pos:
        message = "Level must have exactly one finish tile ('F'). Found 0."
        if verbose: print(f"Level Loading Error: {message}")
        raise ValueError(message)

    if not key_pos:
        message = "Level must have exactly one key ('K'). Found 0."
        if verbose: print(f"Level Loading Error: {message}")
        raise ValueError(message)

    if not gate_pos:
        message = "Level must have exactly one gate ('G'). Found 0."
        if verbose: print(f"Level Loading Error: {message}")
        raise ValueError(message)

    # Assign collected positions to map_data attributes using setter methods
    map_data.set_start_tile(start_pos[0], start_pos[1], map_data.start_direction)
    map_data.set_gate_tile(*gate_pos)
    map_data.set_key_tile(*key_pos)

    # Finalize stats that are counted via lists/dicts
    map_data.stats.boulders = len(map_data.boulders)
    map_data.stats.shooters = sum(len(v) for v in map_data.shooters.values())
    map_data.stats.plates = sum(len(v) for v in map_data.plates.values())
    map_data.stats.doors = sum(len(v) for v in map_data.lever_doors.values())
    map_data.stats.levers = sum(len(v) for v in map_data.levers.values())
    map_data.stats.green_ogres = len(map_data.ogres.get(0, []))
    map_data.stats.red_ogres = len(map_data.ogres.get(1, []))
    map_data.stats.green_axes = len(map_data.axes.get(0, []))
    map_data.stats.red_axes = len(map_data.axes.get(1, []))

    # Determine the side for the finish tile
    f_r, f_c = finish_pos
    side = 'up' if f_r == 0 else 'down' if f_r == rows-1 else 'left' if f_c == 0 else 'right'
    map_data.set_next_map_tile(f_r, f_c, side)

    return map_data

def load_default_level() -> MapData:
    """Creates a simple default 1x2 map for testing or fallback."""
    map_data = MapData(1, 2)
    map_data.set_start_tile(0, 0)
    map_data.set_next_map_tile(0, 1, 'right')
    return map_data

# ==========================================
# ACTION SCRIPT LEVEL PARSER & RAW DATA
# ==========================================

def hex_to_int(hex_str: str) -> int:
    try:
        return int(hex_str, 16)
    except ValueError:
        return 0

# "Can't Get Blood From A Stone": special-cased by the original code (mapIndex 31).
THIEF_RETURNS_LEVEL = "Can't Get Blood From A Stone"
THIEF_RETURNS_GATE = (7, 14)
THIEF_RETURNS_EXIT = (7, 15)

def load_as3_level(level_string: str, thief_dead: bool = False) -> MapData:
    """
    Parses a raw level string extracted from the original ActionScript source.

    thief_dead: whether the thief died in level 22 ("A Stranger Among Us"). It only matters in
    level 32: alive, he is there and the gate to his side door is open; dead, he is gone and that
    gate is shut.
    """
    # 1. Parse Header
    # Name is first 40 chars
    raw_name = level_string[0:40]
    map_name = raw_name.replace('~', '').replace('`', ' ').strip()
    
    # Resources
    loot_hex = level_string[40:42]
    gates_hex = level_string[42:44]
    initial_loot = hex_to_int(loot_hex)
    initial_gates = hex_to_int(gates_hex)

    # 2. Setup Map Data (Original game is 12 rows, 16 columns)
    rows = 12
    cols = 16
    map_data = MapData(rows, cols)
    map_data.initial_loot = initial_loot
    map_data.initial_gates = initial_gates
    
    print(f"Loading Level: {map_name} (Loot: {initial_loot}, Gates: {initial_gates})")

    # 3. Parse Body (Chunks of 18 characters)
    body = level_string[44:]
    chunk_size = 18
    
    # Mappings from AS IDs to Engine Types
    # 0 = North, 1 = East, 2 = South, 3 = West
    
    for i in range(0, len(body), chunk_size):
        chunk = body[i : i + chunk_size]
        if len(chunk) < chunk_size:
            break

        # Extract fields
        c_x = hex_to_int(chunk[0:2])
        c_y = hex_to_int(chunk[2:4])
        
        floor_id = hex_to_int(chunk[4:6])
        floor_dir = hex_to_int(chunk[6:7])
        
        arrow_id = hex_to_int(chunk[7:9])
        arrow_dir = hex_to_int(chunk[9:10])
        
        icon_id = hex_to_int(chunk[10:12])
        icon_dir = hex_to_int(chunk[12:13])
        parent_id = hex_to_int(chunk[13:15])
        
        anim_id = hex_to_int(chunk[15:17])
        anim_dir = hex_to_int(chunk[17:18])

        tile = map_data.get_tile(c_y, c_x)
        if not tile:
            continue

        # --- Floor Parsing ---
        # FIX 1: Correctly distinguish between Walls and Walkable Floors
        # In AS3 (GameContainer.as), ID < 20 is a wall/blocked. ID >= 20 is walkable floor.
        if floor_id > 0:
            if floor_id < 20:
                tile.tile_type = 'unwalkable' # Walls, Bars, etc.
            else:
                tile.tile_type = 'walkable'   # Standard floors
                map_data.stats.walkable_tiles += 1

        # --- Arrow Parsing ---
        # FIX 2: Capture Arrow Priorities
        # AS3 uses absolute directions (0:N, 1:E, 2:S, 3:W)
        if arrow_id > 0: # 50, 51, 52
            as3_dir_map = {0: 'up', 1: 'right', 2: 'down', 3: 'left'}
            tile.set_arrow_tile(as3_dir_map.get(arrow_dir, 'up'))
            tile.arrow_four_way = arrow_id == 52  # dirArrow4WayMC
            map_data.stats.arrow_tiles += 1

        # --- Icon Parsing ---
        if icon_id > 0:
            # For levers/doors, the group_id is based on the parentID from the editor.
            group_idx = parent_id - 1 if parent_id > 0 else 0
            # START
            if icon_id == 165:
                as3_dir_map = {0: 'up', 1: 'right', 2: 'down', 3: 'left'}
                start_dir = as3_dir_map.get(icon_dir, 'right') # Default to right
                map_data.set_start_tile(c_y, c_x, start_dir)
            
            # FINISH (NextMap)
            elif icon_id == 146:
                # AS direction: 0:N, 1:E, 2:S, 3:W
                side_map = {0: 'up', 1: 'right', 2: 'down', 3: 'left'}
                map_data.set_next_map_tile(c_y, c_x, side_map.get(icon_dir, 'right'))
            
            # KEY
            elif icon_id == 140:
                map_data.set_key_tile(c_y, c_x)
            
            # GATE
            elif icon_id == 145:
                map_data.set_gate_tile(c_y, c_x)
            
            # PIT
            elif icon_id == 164:
                tile.tile_type = 'pit'
                map_data.stats.pits += 1
            
            # LEVER (E)
            elif icon_id == 162:
                tile.tile_type = 'lever'
                tile.group_id = group_idx
                if group_idx not in map_data.levers: map_data.levers[group_idx] = []
                map_data.levers[group_idx].append((c_y, c_x))
                
            # LEVER DOOR (D)
            elif icon_id == 163:
                tile.tile_type = 'lever_door'
                tile.group_id = group_idx
                if group_idx not in map_data.lever_doors: map_data.lever_doors[group_idx] = []
                map_data.lever_doors[group_idx].append((c_y, c_x))
                
            # OGRE (T) - 190 (Green), 191 (Red/Hobgoblin)
            elif icon_id == 190 or icon_id == 191:
                tile.tile_type = 'ogre'
                # Ogres/Axes use a fixed group ID based on color, not parentID.
                ogre_group_id = 1 if icon_id == 191 else 0 # 0 for Green, 1 for Red
                tile.group_id = ogre_group_id
                # Append to list to support multiple ogres of the same ID
                if ogre_group_id not in map_data.ogres: map_data.ogres[ogre_group_id] = []
                map_data.ogres[ogre_group_id].append((c_y, c_x))
                
            # AXE (A) - 172 (Green), 173 (Red)
            elif icon_id == 172 or icon_id == 173: # Green Axe, Red Axe
                tile.tile_type = 'axe'
                # Assign a fixed group ID based on color.
                axe_group_id = 1 if icon_id == 173 else 0 # 0 for Green, 1 for Red
                tile.group_id = axe_group_id
                if axe_group_id not in map_data.axes: 
                    map_data.axes[axe_group_id] = []
                map_data.axes[axe_group_id].append((c_y, c_x))
            
            # ONE WAY GATE
            elif icon_id == 231:
                tile.tile_type = 'one_way_gate'
                tile.blocked = True 

            #STEP PLATE that triggers an arrow to be shot
            elif icon_id == 160: # Plate
                tile.tile_type = 'plate'
                tile.group_id = group_idx
                if group_idx not in map_data.plates: map_data.plates[group_idx] = []
                map_data.plates[group_idx].append((c_y, c_x))
            elif icon_id == 161: # Shooter
                tile.tile_type = 'shooter'
                tile.group_id = group_idx
                # AS3 shooter direction is where it *faces*, Python engine needs firing side
                side_map = {0: 'up', 1: 'right', 2: 'down', 3: 'left'} 
                # Note: This might need inversion depending on engine logic (firing side vs firing dir)
                tile.firing_side = side_map.get(icon_dir, 'left')
                if group_idx not in map_data.shooters: map_data.shooters[group_idx] = []
                map_data.shooters[group_idx].append((c_y, c_x))
            elif 130 <= icon_id <= 139: # Gems
                tile.tile_type = 'gem'
                map_data.stats.gems += 1
                map_data.gems.add((c_y, c_x))
            elif icon_id == 147: # Treasure Chest
                pass 
            elif icon_id == 242: # Boulder (Icon representation - ignore, usually animated)
                pass 
            elif icon_id in [170, 171, 174]: # Swords
                pass 
            elif icon_id in [148, 149]: # Signs
                pass 

        # --- Animated Parsing ---
        if anim_id > 0:
            if anim_id == 242: # Boulder (Animated)
                # Boulders in AS3 are animated tiles. Parse Direction.
                as3_dir_map = {0: 'up', 1: 'right', 2: 'down', 3: 'left'}
                initial_direction = as3_dir_map.get(anim_dir, 'right')
                map_data.boulders.append((c_y, c_x, initial_direction))
            elif anim_id == 243: # Thief (rogueMC)
                if not (thief_dead and map_name == THIEF_RETURNS_LEVEL):
                    as3_dir_map = {0: 'up', 1: 'right', 2: 'down', 3: 'left'}
                    map_data.thieves.append((c_y, c_x, as3_dir_map.get(anim_dir, 'right')))

    if map_name == THIEF_RETURNS_LEVEL and not thief_dead:
        map_data.thief_exit = THIEF_RETURNS_EXIT
        map_data.open_gates.add(THIEF_RETURNS_GATE)
        map_data.gem_unreachable = True  # he starts two steps from it, with nowhere else to go
        map_data.get_tile(*THIEF_RETURNS_GATE).blocked = False

    # --- Post-loop calculation for placeable tiles in AS3 levels ---
    boulder_starts = {(r, c) for r, c, _ in map_data.boulders + map_data.thieves}
    for r in range(rows):
        for c in range(cols):
            tile = map_data.get_tile(r, c)
            # A tile is placeable if it's a simple walkable floor or an arrow tile,
            # and not occupied by any special game element.
            if tile.tile_type in ('walkable', 'arrow'):
                is_special_tile = (r, c) == map_data.start_tile or \
                                  (r, c) == map_data.next_map_tile or \
                                  (r, c) == map_data.key_tile or \
                                  (r, c) == map_data.gate_tile or \
                                  (r, c) in boulder_starts
                if not is_special_tile:
                    map_data.stats.placeable_tiles += 1

    # Finalize stats that are counted via lists/dicts
    map_data.stats.boulders = len(map_data.boulders)
    map_data.stats.shooters = sum(len(v) for v in map_data.shooters.values())
    map_data.stats.plates = sum(len(v) for v in map_data.plates.values())
    map_data.stats.doors = sum(len(v) for v in map_data.lever_doors.values())
    map_data.stats.levers = sum(len(v) for v in map_data.levers.values())
    map_data.stats.green_ogres = len(map_data.ogres.get(0, []))
    map_data.stats.red_ogres = len(map_data.ogres.get(1, []))
    map_data.stats.green_axes = len(map_data.axes.get(0, []))
    map_data.stats.red_axes = len(map_data.axes.get(1, []))
    return map_data

def save_level_to_file(map_data: MapData, filename: str):
    """Saves a MapData object to a text file in the custom level format."""
    
    def convert_tile_to_text(tile: GridTileData, r: int, c: int) -> str:
        """Converts a single tile's data to its 4-character string representation."""
        t_char = ' '
        id_char = ' '
        f_char = ' '

        # Handle special tiles first (these override the base tile type)
        if (r, c) == map_data.start_tile:
            t_char = 'S'
            dir_map_rev = {'up': 'n', 'right': 'e', 'down': 's', 'left': 'w'}
            id_char = dir_map_rev.get(map_data.start_direction, 'e')
        elif (r, c) == map_data.next_map_tile:
            t_char = 'F'
        elif (r, c) == map_data.gate_tile:
            t_char = 'G'
        elif (r, c) == map_data.key_tile:
            t_char = 'K'
        elif any(b[0] == r and b[1] == c for b in map_data.boulders):
            t_char = 'B'
            boulder_info = next(b for b in map_data.boulders if b[0] == r and b[1] == c)
            dir_map_rev = {'up': 'n', 'right': 'e', 'down': 's', 'left': 'w'}
            id_char = dir_map_rev.get(boulder_info[2], 'e')
        elif any(t[:2] == (r, c) for t in map_data.thieves):
            t_char = 'R'
            direction = next(t[2] for t in map_data.thieves if t[:2] == (r, c))
            id_char = {'up': 'n', 'right': 'e', 'down': 's', 'left': 'w'}[direction]
        elif (r, c) == map_data.thief_exit:
            t_char = 'V'
        else:
            # Handle regular tiles
            tile_type = tile.tile_type
            if tile.arrow_tile:
                t_char = 'Z'
                dir_map_rev = {'up': 'n', 'right': 'e', 'down': 's', 'left': 'w'}
                id_char = dir_map_rev.get(tile.arrow_tile, 'n')
                if tile.arrow_four_way:
                    f_char = 'r'
            elif tile_type == 'unwalkable': t_char = 'X'
            elif tile_type == 'walkable': t_char = '.'
            elif tile_type == 'gate': t_char = 'G'
            elif tile_type == 'lever_door': t_char = 'D'
            elif tile_type == 'ogre': t_char = 'T'
            elif tile_type == 'axe': t_char = 'A'
            elif tile_type == 'lever': t_char = 'E'
            elif tile_type == 'plate': t_char = 'P'
            elif tile_type == 'shooter': t_char = 'H'
            elif tile_type == 'pit': t_char = '*'
            elif tile_type == 'gem': t_char = 'Y'
            elif tile_type == 'one_way_gate':
                t_char = '→'
                if (r, c) in map_data.open_gates: id_char = 'o'

        # Add Group ID if applicable
        if tile.group_id is not None and t_char not in ('S', 'B', 'Z'):
            id_char = str(tile.group_id)

        # Add Firing Side for Shooters
        if t_char == 'H' and tile.firing_side:
            side_map_rev = {'up': 'n', 'right': 'e', 'down': 's', 'left': 'w'}
            f_char = side_map_rev.get(tile.firing_side, ' ')

        # Combine and pad to 4 characters
        return (t_char + id_char + f_char + "   ")[:4]

    with open(filename, 'w', encoding='utf-8') as f:
        # Write header
        f.write(f"$ {map_data.initial_loot} → {map_data.initial_gates}\n")
        f.write("\n")

        # Write grid
        for r in range(map_data.rows):
            line_parts = []
            for c in range(map_data.cols):
                tile = map_data.get_tile(r, c)
                line_parts.append(convert_tile_to_text(tile, r, c))
            # Write the line, removing trailing whitespace for cleaner files
            f.write("".join(line_parts).rstrip() + "\n")

        # --- Add Formatted Level Stats as Comments ---
        f.write("\n")
        s = map_data.stats

        def p(count, singular, plural=None):
            if plural is None: plural = singular + 's'
            return f"{count} {singular if count == 1 else plural}"

        lines = [
            "# --- Level Stats ---",
            f"# Walkable: {s.walkable_tiles}",
            f"# Placeable: {s.placeable_tiles}",
            f"# Ambiguous Turns: {p(s.arrow_tiles, 'turn')}",
            f"# Pits: {p(s.pits, 'pit')}",
            f"# Boulders: {p(s.boulders, 'boulder')}",
            f"# Gem: {'Yes' if s.gems > 0 else 'No'}",
            f"# Traps: {p(s.shooters, 'shooter')}, {p(s.plates, 'plate')}",
            f"# Mechanisms: {p(s.doors, 'door')}, {p(s.levers, 'lever')}",
            f"# Green Ogres: {s.green_ogres}, Axes: {s.green_axes}",
            f"# Red Ogres: {s.red_ogres}, Axes: {s.red_axes}",
            "# --- Starting Resources ---",
            f"# Loot: {p(map_data.initial_loot, 'bag', 'bags')}",
            f"# Gates: {p(map_data.initial_gates, 'gate')}",
        ]
        f.write("\n".join(lines) + "\n")

def main():
    """Main function to handle command-line arguments for level conversion."""
    parser = argparse.ArgumentParser(
        description="A utility to convert original Talesworth levels to the text file format."
    )
    parser.add_argument(
        "--convert",
        metavar="N",
        type=int,
        help="The original level number (1-based) to convert and save as a file."
    )
    args = parser.parse_args()

    if args.convert:
        level_num = args.convert
        if not (1 <= level_num <= len(ORIGINAL_LEVELS)):
            print(f"Error: Level number {level_num} is out of range. Please choose a number between 1 and {len(ORIGINAL_LEVELS)}.")
            sys.exit(1)

        try:
            # Load the level
            level_string = ORIGINAL_LEVELS[level_num - 1]
            map_data = load_as3_level(level_string)

            # Create a safe filename from the level title
            raw_name = level_string[0:40]
            map_name = raw_name.replace('~', '').replace('`', ' ').strip()
            
            # Sanitize filename
            safe_name = re.sub(r'[^\w\s-]', '', map_name).strip().replace(' ', '_')
            filename = f"{level_num}_{safe_name}"

            # Save the level
            save_level_to_file(map_data, filename)
            print(f"Successfully converted level {level_num} ('{map_name}') to '{filename}'.")

        except Exception as e:
            print(f"An error occurred during conversion of level {level_num}: {e}")
            sys.exit(1)
    else:
        parser.print_help()

if __name__ == "__main__":
    main()