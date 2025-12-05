class GridTileData:
    def __init__(self, row, col, tile_type):
        """
        Represents a single tile in the 2D grid.
        Renamed from 'Cell' to 'GridTileData' to match the ActionScript class structure.

        :param row: Row position.
        :param col: Column position.
        :param tile_type: String identifier for the tile type (e.g., 'walkable', 'unwalkable', 'pit', 'gate', 'lever_door').
                          Corresponds to the type derived from AS class names (e.g., tileFloor, pit, gate01MC).
        """
        self.row = row
        self.col = col
        self.tile_type = tile_type 

        # Sides: dict of directions to boolean (True if open/walkable, False if closed/unwalkable)
        # In AS, this is often deduced by checking neighbors or specific wall properties.
        self.sides = {
            'up': False,
            'down': False,
            'left': False,
            'right': False,
        }

        # For walkable tiles with exactly 3 open sides: 'left' or 'right' or None.
        # This corresponds to the 'arrowTile' layer in AS (classes dirArrow1MC, dirArrow2MC, etc.),
        # which dictates the turn direction ("priority") at a T-junction.
        self.arrow_tile = None 

        # Icon content in the tile: None or string (e.g., 'key').
        # Corresponds to the 'iconTile' layer in AS (static interactive items like keys, levers).
        self.icon_type = None 

        # For paired tiles (lever_doors, levers, ogres, axes, plates, shooters).
        # In AS, this is the 'parentID' property used to link objects (e.g., a lever to a door).
        self.pair_id: int | None = None

        # For shooter tiles (AS: arrowShooter).
        # Defines which side of the tile the arrow fires from.
        self.firing_side: str | None = None

        # For lever_door tiles (AS: leverDoorMC).
        # Tracks whether the door is currently open or closed.
        self.is_open = False # Doors start closed

    def set_side(self, direction, is_open: bool):
        """Set a side as open (walkable) or closed (blocked)."""
        if direction in self.sides:
            self.sides[direction] = is_open
        else:
            raise ValueError(f"Invalid direction: {direction}")

    def get_open_sides_count(self) -> int:
        """Return the number of open sides for this tile."""
        return sum(self.sides.values())

    def set_arrow_tile(self, direction: str):
        """
        Set the direction for 3-open-side walkable tiles.
        This represents the 'arrowTile' (painted arrow on floor) that Questy follows.
        """
        if direction in ('left', 'right'):
            self.arrow_tile = direction
        else:
            raise ValueError("Arrow tile direction must be 'left' or 'right'")


class MapData:
    def __init__(self, rows: int, cols: int):
        """
        Represents the entire map as a 2D grid.
        Renamed from 'Level' to 'MapData'.

        :param rows: Integer number of rows in the grid.
        :param cols: Integer number of columns in the grid.
        """
        self.rows = rows
        self.cols = cols

        # 2D list of GridTileData objects (defaulting to 'unwalkable' walls)
        self.grid_data = [[GridTileData(r, c, 'unwalkable') for c in range(cols)] for r in range(rows)]

        # Start position: tuple (row, col) or None.
        # Corresponds to the 'start' tile (AS ID 165).
        self.start_tile = None

        # Next Map position (Finish): tuple (row, col) or None.
        # Corresponds to the 'nextMap' tile (AS ID 146).
        self.next_map_tile = None

        # Next Map side: direction ('up', 'down', 'left', 'right') with no neighbor.
        # Used to validate the exit condition.
        self.next_map_side = None

        # Gate position: tuple (row, col) or None.
        # Corresponds to the 'gate' tile (AS ID 145), which requires a key.
        self.gate_tile = None

        # Key position: tuple (row, col) or None.
        # Corresponds to the 'key' tile (AS ID 140).
        self.key_tile = None

        # Dictionaries to store positions of paired items, indexed by their pair_id (parentID).
        # These allow us to quickly find the partner of an object (e.g., find the door for a lever).
        self.lever_doors: dict[int, tuple[int, int]] = {} # Was 'doors'
        self.levers: dict[int, tuple[int, int]] = {}
        self.ogres: dict[int, tuple[int, int]] = {}       # Was 'trolls' (AS: ogreMC)
        self.axes: dict[int, tuple[int, int]] = {}
        self.plates: dict[int, tuple[int, int]] = {}      # Was 'step_plates' (AS: plate)
        self.shooters: dict[int, tuple[int, int]] = {}    # Was 'firing_holes' (AS: arrowShooter)

    def get_tile(self, row: int, col: int):
        """Get the GridTileData at a specific position, or None if out of bounds."""
        if 0 <= row < self.rows and 0 <= col < self.cols:
            return self.grid_data[row][col]
        return None

    def set_tile_type(self, row: int, col: int, tile_type: str):
        """Set the type of a specific tile."""
        tile = self.get_tile(row, col)
        if tile is None:
            raise IndexError("Tile position out of bounds")
        tile.tile_type = tile_type

    def set_start_tile(self, row: int, col: int):
        """Set the start position. Must be on a walkable tile."""
        tile = self.get_tile(row, col)
        if tile and tile.tile_type == 'walkable':
            self.start_tile = (row, col)
        else:
            raise ValueError("Start must be on a walkable tile")

    def set_next_map_tile(self, row: int, col: int, next_map_side: str):
        """
        Set the Next Map (finish) position and exit side.
        The tile must be walkable and on the map border.
        """
        tile = self.get_tile(row, col)
        if tile and tile.tile_type == 'walkable':
            self.next_map_tile = (row, col)
            self.next_map_side = next_map_side
        else:
            raise ValueError("NextMap must be on a walkable tile")

    def set_gate_tile(self, row: int, col: int):
        """Set the position of the locked gate."""
        tile = self.get_tile(row, col)
        if tile:
            self.gate_tile = (row, col)
            tile.tile_type = 'gate'
        else:
            raise ValueError("Gate must be on a valid tile")

    def set_key_tile(self, row: int, col: int):
        """Set the position of the key."""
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
    Each tile is represented by a 4-character slot: [type][id][firing_side][space]
    Example: 'O   ' (walkable), 'E1  ' (Lever #1), 'H12 ' (Shooter #1 facing Left).
    """
    with open(filename, 'r') as f:
        raw_lines = [line.rstrip('\n') for line in f.readlines() if line.strip()]

    if not raw_lines:
        raise ValueError("Level file is empty.")

    # List of valid character keys representing tile types
    TYPE_CHARS = {'X', 'O', '.', 'S', 'F', 'G', 'K', 'R', 'L', 'P', 'H', 'T', 'A', 'D', 'E'}
    
    # Flexible parsing logic to handle variable spacing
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
    priority_cells = []  # List of (r, c, priority_char) for R/L arrow tiles

    # --- First pass: Create tiles and set types/IDs ---
    for r, line in enumerate(lines):
        for c, raw_slot in enumerate(line):
            # Pad the raw slot to 4 characters for consistent parsing
            slot = (raw_slot + "   ")[:4]
            type_char = slot[0]
            id_char = slot[1]
            firing_char = slot[2]

            tile = map_data.get_tile(r, c)
            tile_type = 'unwalkable'  # Default type

            # Determine specific tile type based on the character key
            if type_char in ('.', 'O', 'S', 'F', 'R', 'L', 'K'):
                tile_type = 'walkable'
            elif type_char == 'G':
                tile_type = 'gate'
            elif type_char == 'D':
                tile_type = 'lever_door' # AS: leverDoorMC
            elif type_char == 'T':
                tile_type = 'ogre'       # AS: ogreMC
            elif type_char == 'A':
                tile_type = 'axe'
            elif type_char == 'E':
                tile_type = 'lever'
            elif type_char == 'P':
                tile_type = 'plate'      # AS: plate
            elif type_char == 'H':
                tile_type = 'shooter'    # AS: arrowShooter

            tile.tile_type = tile_type

            # Handle special locations
            if type_char == 'S':
                if start_pos:
                    raise ValueError("Multiple start points ('S') defined.")
                start_pos = (r, c)
            elif type_char == 'F':
                if finish_pos:
                    raise ValueError("Multiple finish points ('F') defined.")
                finish_pos = (r, c)
            elif type_char == 'G':
                if map_data.gate_tile:
                    raise ValueError("Multiple gate points ('G') defined.")
                map_data.gate_tile = (r, c)
            elif type_char == 'K':
                if map_data.key_tile:
                    raise ValueError("Multiple gate key points ('K') defined.")
                map_data.key_tile = (r, c)
            elif type_char in ('R', 'L'):
                priority_cells.append((r, c, type_char))
            
            # Handle paired items (ID logic)
            if id_char != ' ':
                try:
                    pair_id = int(id_char)
                    tile.pair_id = pair_id
                    # Register location in the appropriate dictionary in MapData
                    if type_char == 'D': map_data.lever_doors[pair_id] = (r, c)
                    elif type_char == 'E': map_data.levers[pair_id] = (r, c)
                    elif type_char == 'T': map_data.ogres[pair_id] = (r, c)
                    elif type_char == 'A': map_data.axes[pair_id] = (r, c)
                    elif type_char == 'P': map_data.plates[pair_id] = (r, c)
                    elif type_char == 'H': map_data.shooters[pair_id] = (r, c)
                except (ValueError, TypeError):
                    raise ValueError(f"Invalid pair ID '{id_char}' at ({r},{c}). Must be a digit or space.")

            # Handle shooter firing side (H cells only)
            if type_char == 'H' and firing_char != ' ':
                side_map = {'1': 'down', '2': 'left', '3': 'up', '4': 'right'}
                if firing_char not in side_map:
                    raise ValueError(f"Invalid firing side '{firing_char}' for H tile at ({r},{c}). Must be 1-4.")
                tile.firing_side = side_map[firing_char]

    # --- Validation: Ensure essential tiles exist ---
    if not start_pos:
        raise ValueError("No start point ('S') defined in level file.")
    if not finish_pos:
        raise ValueError("No finish point ('F') defined in level file.")
    if not map_data.gate_tile:
        raise ValueError("No gate point ('G') defined in level file.")
    if not map_data.key_tile:
        raise ValueError("No gate key point ('K') defined in level file.")

    map_data.set_start_tile(*start_pos)
    map_data.set_gate_tile(*map_data.gate_tile)
    map_data.set_key_tile(*map_data.key_tile)

    # --- Validation for paired items ---
    # Check that every door has a matching lever and vice versa
    door_ids = set(map_data.lever_doors.keys())
    lever_ids = set(map_data.levers.keys())
    if door_ids != lever_ids:
        missing_levers = door_ids - lever_ids
        missing_doors = lever_ids - door_ids
        raise ValueError(f"Mismatched door-lever pairs. Missing levers: {missing_levers}. Missing doors: {missing_doors}.")

    # --- Second pass: Determine open sides and next_map_side ---
    next_map_side = None
    for r in range(rows):
        for c in range(cols):
            tile = map_data.get_tile(r, c)
            # Unwalkable tiles have no open sides.
            # Lever doors start closed, so they act as walls initially.
            if tile.tile_type == 'unwalkable' or (tile.tile_type == 'lever_door' and not tile.is_open):
                continue

            for direction in ['up', 'down', 'left', 'right']:
                neighbor = map_data.get_neighbor(r, c, direction)
                
                # A side is open if there is a neighbor and that neighbor is traversable
                # (i.e., not unwalkable and not a closed door).
                is_open = (
                    neighbor is not None and
                    not (neighbor.tile_type == 'unwalkable' or (neighbor.tile_type == 'lever_door' and not neighbor.is_open))
                )
                tile.set_side(direction, is_open)

                # If this is the finish tile, find its exit side (the side with no neighbor).
                if (r, c) == finish_pos and neighbor is None:
                    if next_map_side:
                        pass # Spec ambiguous on corners, ignore for now
                    else:
                        next_map_side = direction

    if not next_map_side:
        raise ValueError("Finish tile ('F') must be on an edge of the map.")

    map_data.set_next_map_tile(*finish_pos, next_map_side)

    # --- Validation pass: Check for T-junctions without arrowTile (priority) ---
    priority_cell_coords = {(r, c) for r, c, char in priority_cells}
    for r in range(rows):
        for c in range(cols):
            tile = map_data.get_tile(r, c)
            # Walkable types include standard floor, monsters, axes, plates, levers, shooters
            if tile.tile_type in ('walkable', 'ogre', 'axe', 'plate', 'lever', 'shooter'):
                # According to rules, any 3-way intersection MUST have a priority indicator.
                if tile.get_open_sides_count() == 3:
                    if (r, c) not in priority_cell_coords:
                        raise ValueError(f"Tile at ({r},{c}) is a T-junction (3 open sides) but is not marked as 'R' or 'L'.")

    # --- Third pass: Set arrow_tile property for R and L tiles ---
    for r, c, char in priority_cells:
        tile = map_data.get_tile(r, c)
        if tile.get_open_sides_count() == 3:
            arrow_dir = 'right' if char == 'R' else 'left'
            tile.set_arrow_tile(arrow_dir)
        else:
            print(f"Warning: Tile at ({r},{c}) is marked '{char}' but does not have 3 open sides. Arrow tile not set.")

    return map_data


def load_default_level() -> MapData:
    """
    Load a minimal default map with start and finish tiles connected.

    1 row, 2 columns:
    [Start] -- [NextMap]
    """
    map_data = MapData(1, 2)  # 1 row, 2 columns

    # Set both tiles to walkable
    map_data.set_tile_type(0, 0, 'walkable')  # Start tile
    map_data.set_tile_type(0, 1, 'walkable')  # NextMap tile

    # Set sides for start tile: only right open
    start_tile = map_data.get_tile(0, 0)
    start_tile.set_side('up', False)
    start_tile.set_side('down', False)
    start_tile.set_side('left', False)
    start_tile.set_side('right', True)

    # Set sides for NextMap tile: left open (to start), right open (finish side, no neighbor)
    next_map_tile = map_data.get_tile(0, 1)
    next_map_tile.set_side('up', False)
    next_map_tile.set_side('down', False)
    next_map_tile.set_side('left', True)
    next_map_tile.set_side('right', True)

    # Set start and next_map positions
    map_data.set_start_tile(0, 0)
    map_data.set_next_map_tile(0, 1, 'right')

    return map_data


if __name__ == "__main__":
    # Simple sanity test
    lvl = load_default_level()
    print(f"Map: {lvl.rows} x {lvl.cols}")
    print(f"Start: {lvl.start_tile}, NextMap: {lvl.next_map_tile} (side={lvl.next_map_side})")
    for r in range(lvl.rows):
        row_types = [lvl.grid_data[r][c].tile_type[0].upper() for c in range(lvl.cols)]
        print("".join(row_types))