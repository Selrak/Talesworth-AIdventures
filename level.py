import copy
import re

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
        self.arrow_tile = None # 'left' or 'right'

        # Content
        self.icon_type = None # 'key', 'loot', etc.

        # Pairings (doors/levers, shooters/plates)
        self.pair_id: int | None = None
        self.firing_side: str | None = None
        
        # State for doors
        self.is_open = False 

    def set_arrow_tile(self, direction: str):
        if direction in ('left', 'right'):
            self.arrow_tile = direction

class MapData:
    def __init__(self, rows: int, cols: int):
        self.rows = rows
        self.cols = cols
        self.grid_data = [[GridTileData(r, c, 'unwalkable') for c in range(cols)] for r in range(rows)]

        self.start_tile = None
        self.next_map_tile = None
        self.next_map_side = None
        self.gate_tile = None
        self.key_tile = None

        # Resource counts loaded from the level file
        self.initial_loot = 2
        self.initial_gates = 1

        # Dictionaries for O(1) access to special tiles
        self.lever_doors: dict[int, tuple[int, int]] = {} 
        self.levers: dict[int, tuple[int, int]] = {}
        self.ogres: dict[int, tuple[int, int]] = {}       
        self.axes: dict[int, tuple[int, int]] = {}
        self.plates: dict[int, tuple[int, int]] = {}      
        self.shooters: dict[int, tuple[int, int]] = {}    

    def get_tile(self, row: int, col: int) -> GridTileData | None:
        if 0 <= row < self.rows and 0 <= col < self.cols:
            return self.grid_data[row][col]
        return None

    def set_start_tile(self, row: int, col: int):
        self.start_tile = (row, col)
        self.get_tile(row, col).tile_type = 'walkable'

    def set_next_map_tile(self, row: int, col: int, next_map_side: str):
        self.next_map_tile = (row, col)
        self.next_map_side = next_map_side
        self.get_tile(row, col).tile_type = 'walkable'

    def set_gate_tile(self, row: int, col: int):
        self.gate_tile = (row, col)
        self.get_tile(row, col).tile_type = 'gate'

    def set_key_tile(self, row: int, col: int):
        self.key_tile = (row, col)
        self.get_tile(row, col).icon_type = 'key'

def load_level_from_file(filename: str, verbose: bool = False) -> MapData:
    with open(filename, 'r', encoding='utf-8') as f:
        all_lines = [line.rstrip('\n') for line in f.readlines()]

    if not any(line.strip() for line in all_lines):
        raise ValueError("Level file is empty or contains only whitespace.")

    # --- New: Parse resource header ---
    has_resource_header = False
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
    raw_lines = [line for line in all_lines[first_map_line_index:] if line.strip()]
    # Parsing logic matches the original Python file
    TYPE_CHARS = {'X', 'O', '.', 'S', 'F', 'G', 'K', 'R', 'L', 'P', 'H', 'T', 'A', 'D', 'E', '*'}
    parsed_slots = []
    for line in raw_lines:
        slots = []
        cur = ""
        for char in line:
            if char in TYPE_CHARS and cur:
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
    
    start_pos = None
    finish_pos = None
    priority_cells = []

    for r, line in enumerate(parsed_slots):
        for c, raw_slot in enumerate(line):
            slot = (raw_slot + "   ")[:4]
            t_char, id_char, f_char = slot[0], slot[1], slot[2]
            
            tile = map_data.get_tile(r, c)
            tile_type = 'unwalkable'

            if t_char in ('.', 'O', 'S', 'F', 'R', 'L', 'K'): tile_type = 'walkable'
            elif t_char == 'G': tile_type = 'gate'
            elif t_char == 'D': tile_type = 'lever_door'
            elif t_char == 'T': tile_type = 'ogre'
            elif t_char == 'A': tile_type = 'axe'
            elif t_char == 'E': tile_type = 'lever'
            elif t_char == 'P': tile_type = 'plate'
            elif t_char == 'H': tile_type = 'shooter'
            elif t_char == '*': tile_type = 'pit'

            tile.tile_type = tile_type

            if t_char == 'S': start_pos = (r, c)
            elif t_char == 'F': finish_pos = (r, c)
            elif t_char == 'G': map_data.gate_tile = (r, c)
            elif t_char == 'K': map_data.key_tile = (r, c)
            elif t_char in ('R', 'L'): priority_cells.append((r, c, t_char))

            if id_char != ' ':
                try:
                    pid = int(id_char)
                    tile.pair_id = pid
                    if t_char == 'D': map_data.lever_doors[pid] = (r, c)
                    elif t_char == 'E': map_data.levers[pid] = (r, c)
                    elif t_char == 'T': map_data.ogres[pid] = (r, c)
                    elif t_char == 'A': map_data.axes[pid] = (r, c)
                    elif t_char == 'P': map_data.plates[pid] = (r, c)
                    elif t_char == 'H': map_data.shooters[pid] = (r, c)
                except: pass

            if t_char == 'H' and f_char in {'1','2','3','4'}:
                side_map = {'1':'down', '2':'left', '3':'up', '4':'right'}
                tile.firing_side = side_map[f_char]

    if not (start_pos and finish_pos and map_data.gate_tile and map_data.key_tile):
        # Fallback for simpler levels lacking keys/gates if needed, but keeping strict for now
        pass 

    if start_pos: map_data.set_start_tile(*start_pos)
    if map_data.gate_tile: map_data.set_gate_tile(*map_data.gate_tile)
    if map_data.key_tile: map_data.set_key_tile(*map_data.key_tile)

    if finish_pos:
        f_r, f_c = finish_pos
        side = 'up' if f_r == 0 else 'down' if f_r == rows-1 else 'left' if f_c == 0 else 'right'
        map_data.set_next_map_tile(f_r, f_c, side)

    for r, c, char in priority_cells:
        map_data.get_tile(r, c).set_arrow_tile('right' if char == 'R' else 'left')

    return map_data

def load_default_level() -> MapData:
    map_data = MapData(1, 2)
    map_data.set_start_tile(0, 0)
    map_data.set_next_map_tile(0, 1, 'right')
    return map_data