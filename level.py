class GridTileData:
    def __init__(self, row, col, tile_type):
        """
        Represents a single tile in the 2D grid.
        Renamed from 'Cell' to 'GridTileData' to match the ActionScript class structure.

        :param row: Row position.
        :param col: Column position.
        :param tile_type: String identifier for the tile type (e.g., 'walkable', 'unwalkable', 'pit', 'gate', 'lever_door').
        """
        self.row = row
        self.col = col
        self.tile_type = tile_type 

        # In AS, 'blocked' is used for One-Way gates after they shut, or temporary obstacles.
        # Walls are determined by checking if a floorTile exists, not by a boolean flag, 
        # but here we use tile_type='unwalkable' to mimic the absence of a floorTile.
        self.blocked = False 

        # For walkable tiles with exactly 3 open neighbors: 'left' or 'right' or None.
        # This corresponds to the 'arrowTile' layer in AS.
        self.arrow_tile = None 

        # Icon content in the tile: None or string (e.g., 'key').
        self.icon_type = None 

        # For paired items (lever_doors, levers, ogres, axes, plates, shooters).
        self.pair_id: int | None = None

        # For shooter tiles.
        self.firing_side: str | None = None

        # For lever_door tiles. Tracks whether the door is currently open or closed.
        self.is_open = False # Doors start closed

    def set_arrow_tile(self, direction: str):
        """
        Set the direction for 3-way junction tiles.
        """
        if direction in ('left', 'right'):
            self.arrow_tile = direction
        else:
            raise ValueError("Arrow tile direction must be 'left' or 'right'")


class MapData:
    def __init__(self, rows: int, cols: int):
        """
        Represents the entire map as a 2D grid.
        """
        self.rows = rows
        self.cols = cols

        # 2D list of GridTileData objects
        self.grid_data = [[GridTileData(r, c, 'unwalkable') for c in range(cols)] for r in range(rows)]

        self.start_tile = None
        self.next_map_tile = None
        self.next_map_side = None # Direction with no neighbor at the finish line
        self.gate_tile = None
        self.key_tile = None

        # Dictionaries to store positions of paired items
        self.lever_doors: dict[int, tuple[int, int]] = {} 
        self.levers: dict[int, tuple[int, int]] = {}
        self.ogres: dict[int, tuple[int, int]] = {}       
        self.axes: dict[int, tuple[int, int]] = {}
        self.plates: dict[int, tuple[int, int]] = {}      
        self.shooters: dict[int, tuple[int, int]] = {}    

    def get_tile(self, row: int, col: int):
        """Get the GridTileData at a specific position, or None if out of bounds."""
        if 0 <= row < self.rows and 0 <= col < self.cols:
            return self.grid_data[row][col]
        return None

    def set_tile_type(self, row: int, col: int, tile_type: str):
        tile = self.get_tile(row, col)
        if tile is None:
            raise IndexError("Tile position out of bounds")
        tile.tile_type = tile_type

    def set_start_tile(self, row: int, col: int):
        tile = self.get_tile(row, col)
        if tile and tile.tile_type == 'walkable':
            self.start_tile = (row, col)
        else:
            raise ValueError("Start must be on a walkable tile")

    def set_next_map_tile(self, row: int, col: int, next_map_side: str):
        tile = self.get_tile(row, col)
        if tile and tile.tile_type == 'walkable':
            self.next_map_tile = (row, col)
            self.next_map_side = next_map_side
        else:
            raise ValueError("NextMap must be on a walkable tile")

    def set_gate_tile(self, row: int, col: int):
        tile = self.get_tile(row, col)
        if tile:
            self.gate_tile = (row, col)
            tile.tile_type = 'gate'
        else:
            raise ValueError("Gate must be on a valid tile")

    def set_key_tile(self, row: int, col: int):
        tile = self.get_tile(row, col)
        if tile and tile.tile_type == 'walkable':
            self.key_tile = (row, col)
            tile.icon_type = 'key'

    def get_neighbor(self, row: int, col: int, direction: str):
        """Get the neighboring tile in a specific direction, or None if no neighbor exists."""
        deltas = {
            'up': (-1, 0),
            'down': (1, 0),
            'left': (0, -1),
            'right': (0, 1),
        }
        dr, dc = deltas.get(direction, (0, 0))
        return self.get_tile(row + dr, col + dc)

def load_level_from_file(filename: str) -> MapData:
    """
    Load a map from a text file.
    """
    with open(filename, 'r') as f:
        raw_lines = [line.rstrip('\n') for line in f.readlines() if line.strip()]

    if not raw_lines:
        raise ValueError("Level file is empty.")

    TYPE_CHARS = {'X', 'O', '.', 'S', 'F', 'G', 'K', 'R', 'L', 'P', 'H', 'T', 'A', 'D', 'E'}
    
    parsed_slots_by_line = []
    for line in raw_lines:
        slots = []
        current_slot = ""
        for char in line:
            if char in TYPE_CHARS and current_slot:
                slots.append(current_slot)
                current_slot = ""
            current_slot += char
        if current_slot:
            slots.append(current_slot)
        parsed_slots_by_line.append(slots)
    
    lines = parsed_slots_by_line

    if not lines:
        raise ValueError("Level file is empty.")
    
    rows = len(lines)
    cols = len(lines[0])
    if any(len(line) != cols for line in lines):
        raise ValueError("All lines in level file must have the same length.")

    map_data = MapData(rows, cols)
    start_pos = None
    finish_pos = None
    priority_cells = [] 

    # --- First pass: Create tiles and set types/IDs ---
    for r, line in enumerate(lines):
        for c, raw_slot in enumerate(line):
            slot = (raw_slot + "   ")[:4]
            type_char = slot[0]
            id_char = slot[1]
            firing_char = slot[2]

            tile = map_data.get_tile(r, c)
            tile_type = 'unwalkable' 

            if type_char in ('.', 'O', 'S', 'F', 'R', 'L', 'K'):
                tile_type = 'walkable'
            elif type_char == 'G':
                tile_type = 'gate'
            elif type_char == 'D':
                tile_type = 'lever_door' 
            elif type_char == 'T':
                tile_type = 'ogre'       
            elif type_char == 'A':
                tile_type = 'axe'
            elif type_char == 'E':
                tile_type = 'lever'
            elif type_char == 'P':
                tile_type = 'plate'      
            elif type_char == 'H':
                tile_type = 'shooter'    

            tile.tile_type = tile_type

            if type_char == 'S':
                if start_pos: raise ValueError("Multiple start points defined.")
                start_pos = (r, c)
            elif type_char == 'F':
                if finish_pos: raise ValueError("Multiple finish points defined.")
                finish_pos = (r, c)
            elif type_char == 'G':
                map_data.gate_tile = (r, c)
            elif type_char == 'K':
                map_data.key_tile = (r, c)
            elif type_char in ('R', 'L'):
                priority_cells.append((r, c, type_char))
            
            if id_char != ' ':
                try:
                    pair_id = int(id_char)
                    tile.pair_id = pair_id
                    if type_char == 'D': map_data.lever_doors[pair_id] = (r, c)
                    elif type_char == 'E': map_data.levers[pair_id] = (r, c)
                    elif type_char == 'T': map_data.ogres[pair_id] = (r, c)
                    elif type_char == 'A': map_data.axes[pair_id] = (r, c)
                    elif type_char == 'P': map_data.plates[pair_id] = (r, c)
                    elif type_char == 'H': map_data.shooters[pair_id] = (r, c)
                except (ValueError, TypeError):
                    raise ValueError(f"Invalid pair ID '{id_char}' at ({r},{c}).")

            if type_char == 'H' and firing_char != ' ':
                side_map = {'1': 'down', '2': 'left', '3': 'up', '4': 'right'}
                if firing_char in side_map:
                    tile.firing_side = side_map[firing_char]

    if not start_pos or not finish_pos or not map_data.gate_tile or not map_data.key_tile:
        raise ValueError("Missing essential tiles (S, F, G, or K).")

    map_data.set_start_tile(*start_pos)
    map_data.set_gate_tile(*map_data.gate_tile)
    map_data.set_key_tile(*map_data.key_tile)

    # Determine Finish side (must be on border)
    finish_r, finish_c = finish_pos
    next_map_side = None
    if finish_r == 0: next_map_side = 'up'
    elif finish_r == rows - 1: next_map_side = 'down'
    elif finish_c == 0: next_map_side = 'left'
    elif finish_c == cols - 1: next_map_side = 'right'
    
    if not next_map_side:
        raise ValueError("Finish tile ('F') must be on an edge of the map.")

    map_data.set_next_map_tile(*finish_pos, next_map_side)

    # Note: Validation of T-junctions logic is moved to runtime or requires a helper function
    # that mimics 'is_tile_walkable' to count open neighbors correctly. 
    # For now, we simply apply the priority if the character was present.
    for r, c, char in priority_cells:
        tile = map_data.get_tile(r, c)
        arrow_dir = 'right' if char == 'R' else 'left'
        tile.set_arrow_tile(arrow_dir)

    return map_data


def load_default_level() -> MapData:
    """
    Load a minimal default map.
    """
    map_data = MapData(1, 2) 
    map_data.set_tile_type(0, 0, 'walkable')  # Start
    map_data.set_tile_type(0, 1, 'walkable')  # Finish
    map_data.set_start_tile(0, 0)
    map_data.set_next_map_tile(0, 1, 'right')
    return map_data