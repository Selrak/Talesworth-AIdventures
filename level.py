class Cell:
    def __init__(self, row, col, cell_type):
        """
        Represents a single cell in the 2D grid.

        :param row: Row position.
        :param col: Column position.
        :param cell_type: Type like 'walkable', 'unwalkable', 'pit', 'gate', 'door', etc.
        """
        self.row = row
        self.col = col
        self.type = cell_type

        # Sides: dict of directions to boolean (True if open/walkable, False if closed/unwalkable)
        self.sides = {
            'up': False,
            'down': False,
            'left': False,
            'right': False,
        }

        # For walkable cells with exactly 3 open sides: 'left' or 'right' or None
        self.priority = None

        # Item or stuff in the cell: None or a dict/string representing the item (e.g., {'type': 'gem'})
        self.item = None

        # For paired cells (doors, levers, trolls, axes, traps)
        self.pair_id: int | None = None

        # For firing hole cells
        self.firing_side: str | None = None

        # For door cells
        self.is_open = False # Doors start closed

    def set_side(self, direction, is_open: bool):
        """Set a side as open or closed."""
        if direction in self.sides:
            self.sides[direction] = is_open
        else:
            raise ValueError(f"Invalid direction: {direction}")

    def get_open_sides_count(self) -> int:
        """Return the number of open sides."""
        return sum(self.sides.values())

    def set_priority(self, priority: str):
        """Set priority for 3-open-side walkable cells."""
        if priority in ('left', 'right'):
            self.priority = priority
        else:
            raise ValueError("Priority must be 'left' or 'right'")


class Level:
    def __init__(self, rows: int, cols: int):
        """
        Represents the entire level as a 2D grid.

        :param rows: Integer number of rows in the grid.
        :param cols: Integer number of columns in the grid.
        """
        self.rows = rows
        self.cols = cols

        # 2D list of Cell objects (default to unwalkable)
        self.grid = [[Cell(r, c, 'unwalkable') for c in range(cols)] for r in range(rows)]

        # Start position: tuple (row, col) or None
        self.start_pos = None

        # Finish position: tuple (row, col) or None
        self.finish_pos = None

        # Finish side: direction ('up', 'down', 'left', 'right') with no neighbor
        self.finish_side = None

        # Gate position: tuple (row, col) or None
        self.gate_pos = None

        # Gate key position: tuple (row, col) or None
        self.gate_key_pos = None

        # Dictionaries to store positions of paired items, indexed by their ID
        self.doors: dict[int, tuple[int, int]] = {}
        self.levers: dict[int, tuple[int, int]] = {}
        self.trolls: dict[int, tuple[int, int]] = {}
        self.axes: dict[int, tuple[int, int]] = {}
        self.step_plates: dict[int, tuple[int, int]] = {}
        self.firing_holes: dict[int, tuple[int, int]] = {}



    def get_cell(self, row: int, col: int):
        """Get cell at position, or None if out of bounds."""
        if 0 <= row < self.rows and 0 <= col < self.cols:
            return self.grid[row][col]
        return None

    def set_cell_type(self, row: int, col: int, cell_type: str):
        """Set cell type."""
        cell = self.get_cell(row, col)
        if cell is None:
            raise IndexError("Cell position out of bounds")
        cell.type = cell_type

    def set_start(self, row: int, col: int):
        """Set start position (must be walkable)."""
        cell = self.get_cell(row, col)
        if cell and cell.type == 'walkable':
            self.start_pos = (row, col)
        else:
            raise ValueError("Start must be on a walkable cell")

    def set_finish(self, row: int, col: int, finish_side: str):
        """
        Set finish position and side (must be walkable, on border, with exactly two open sides).

        Validation for border and open sides can be extended later.
        """
        cell = self.get_cell(row, col)
        if cell and cell.type == 'walkable':
            self.finish_pos = (row, col)
            self.finish_side = finish_side
        else:
            raise ValueError("Finish must be on a walkable cell")

    def set_gate(self, row: int, col: int):
        """Set gate position."""
        cell = self.get_cell(row, col)
        if cell:
            self.gate_pos = (row, col)
            cell.type = 'gate'
        else:
            raise ValueError("Gate must be on a valid cell")

    def set_gate_key(self, row: int, col: int):
        """Set gate key position."""
        cell = self.get_cell(row, col)
        if cell and cell.type == 'walkable':
            self.gate_key_pos = (row, col)
            cell.item = 'gate_key'

    def get_neighbor(self, row: int, col: int, direction: str):
        """Get neighboring cell in a direction, or None if no neighbor."""
        deltas = {
            'up': (-1, 0),
            'down': (1, 0),
            'left': (0, -1),
            'right': (0, 1),
        }
        dr, dc = deltas.get(direction, (0, 0))
        return self.get_cell(row + dr, col + dc)

def load_level_from_file(filename: str) -> Level:
    """
    Load a level from a text file.
    Each cell is a 4-character slot: [type][id][firing_side][space]
    """
    with open(filename, 'r') as f:
        raw_lines = [line.rstrip('\n') for line in f.readlines() if line.strip()]

    if not raw_lines:
        raise ValueError("Level file is empty.")

    # --- New flexible parsing logic ---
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
    # Each line has slots of 4 chars.
    cols = len(lines[0])
    if any(len(line) != cols for line in lines):
        raise ValueError("All lines in level file must have the same length.")

    level = Level(rows, cols)
    start_pos = None
    finish_pos = None
    priority_cells = []  # List of (r, c, priority_char)

    # First pass: Create cells and set types
    for r, line in enumerate(lines):
        for c, raw_slot in enumerate(line):
            # Pad the raw slot to 4 characters to reuse existing logic
            slot = (raw_slot + "   ")[:4]
            type_char = slot[0]
            id_char = slot[1]
            firing_char = slot[2]

            cell = level.get_cell(r, c)
            cell_type = 'unwalkable'  # Default

            # Determine the specific cell type
            if type_char in ('.', 'O', 'S', 'F', 'R', 'L', 'K'):
                cell_type = 'walkable'
            elif type_char == 'G':
                cell_type = 'gate'
            elif type_char == 'D':
                cell_type = 'door'
            elif type_char == 'T':
                cell_type = 'troll'
            elif type_char == 'A':
                cell_type = 'axe'
            elif type_char == 'E':
                cell_type = 'lever'
            elif type_char == 'P':
                cell_type = 'step_plate'
            elif type_char == 'H':
                cell_type = 'firing_hole'

            cell.type = cell_type

            # Handle special cell types
            if type_char == 'S':
                if start_pos:
                    raise ValueError("Multiple start points ('S') defined.")
                start_pos = (r, c)
            elif type_char == 'F':
                if finish_pos:
                    raise ValueError("Multiple finish points ('F') defined.")
                finish_pos = (r, c)
            elif type_char == 'G':
                if level.gate_pos:
                    raise ValueError("Multiple gate points ('G') defined.")
                level.gate_pos = (r, c)
            elif type_char == 'K':
                if level.gate_key_pos:
                    raise ValueError("Multiple gate key points ('K') defined.")
                level.gate_key_pos = (r, c)
            elif type_char in ('R', 'L'):
                priority_cells.append((r, c, type_char))
            
            # Handle paired items
            if id_char != ' ':
                try:
                    pair_id = int(id_char)
                    cell.pair_id = pair_id
                    if type_char == 'D': level.doors[pair_id] = (r, c)
                    elif type_char == 'E': level.levers[pair_id] = (r, c)
                    elif type_char == 'T': level.trolls[pair_id] = (r, c)
                    elif type_char == 'A': level.axes[pair_id] = (r, c)
                    elif type_char == 'P': level.step_plates[pair_id] = (r, c)
                    elif type_char == 'H': level.firing_holes[pair_id] = (r, c)
                except (ValueError, TypeError):
                    raise ValueError(f"Invalid pair ID '{id_char}' at ({r},{c}). Must be a digit or space.")

            # Handle firing hole side
            if type_char == 'H' and firing_char != ' ':
                side_map = {'1': 'down', '2': 'left', '3': 'up', '4': 'right'}
                if firing_char not in side_map:
                    raise ValueError(f"Invalid firing side '{firing_char}' for H cell at ({r},{c}). Must be 1-4.")
                cell.firing_side = side_map[firing_char]

    if not start_pos:
        raise ValueError("No start point ('S') defined in level file.")
    if not finish_pos:
        raise ValueError("No finish point ('F') defined in level file.")
    if not level.gate_pos:
        raise ValueError("No gate point ('G') defined in level file.")
    if not level.gate_key_pos:
        raise ValueError("No gate key point ('K') defined in level file.")

    level.set_start(*start_pos)
    level.set_gate(*level.gate_pos)
    level.set_gate_key(*level.gate_key_pos)

    # --- Validation for paired items ---
    # Check for mismatched doors and levers
    door_ids = set(level.doors.keys())
    lever_ids = set(level.levers.keys())
    if door_ids != lever_ids:
        missing_levers = door_ids - lever_ids
        missing_doors = lever_ids - door_ids
        raise ValueError(f"Mismatched door-lever pairs. Missing levers for doors: {missing_levers}. Missing doors for levers: {missing_doors}.")

    # Second pass: Determine open sides and finish side
    finish_side = None
    for r in range(rows):
        for c in range(cols):
            cell = level.get_cell(r, c)
            # Unwalkable cells have no open sides.
            # Doors start closed, so they also act as walls initially.
            if cell.type == 'unwalkable' or (cell.type == 'door' and not cell.is_open):
                continue

            for direction in ['up', 'down', 'left', 'right']:
                neighbor = level.get_neighbor(r, c, direction)
                
                # A side is open if there is a neighbor and that neighbor is not a wall.
                # Closed doors are treated as walls for this calculation.
                is_open = (
                    neighbor is not None and
                    not (neighbor.type == 'unwalkable' or (neighbor.type == 'door' and not neighbor.is_open))
                )
                cell.set_side(direction, is_open)

                # If this is the finish cell, find its exit side (no neighbor)
                if (r, c) == finish_pos and neighbor is None:
                    if finish_side:
                        # This implies the finish cell is on a corner with two exits.
                        # The spec is ambiguous, we'll take the first one found for now.
                        pass
                    else:
                        finish_side = direction

    if not finish_side:
        raise ValueError("Finish cell ('F') must be on an edge of the map.")

    level.set_finish(*finish_pos, finish_side)

    # Validation pass: Check for T-junctions without priority
    priority_cell_coords = {(r, c) for r, c, char in priority_cells}
    for r in range(rows):
        for c in range(cols):
            cell = level.get_cell(r, c)
            if cell.type in ('walkable', 'troll', 'axe', 'step_plate', 'lever', 'firing_hole'): # All walkable types
                # According to rules, any 3-way intersection must have a priority.
                if cell.get_open_sides_count() == 3:
                    if (r, c) not in priority_cell_coords:
                        raise ValueError(f"Cell at ({r},{c}) is a T-junction (3 open sides) but is not marked as 'R' or 'L'.")

    # Third pass: Set priorities for R and L cells
    for r, c, char in priority_cells:
        cell = level.get_cell(r, c)
        if cell.get_open_sides_count() == 3:
            priority = 'right' if char == 'R' else 'left'
            cell.set_priority(priority)
        else:
            print(f"Warning: Cell at ({r},{c}) is marked '{char}' but does not have 3 open sides. Priority not set.")

    return level


def load_default_level() -> Level:
    """
    Load a minimal default level with start and finish cells connected.

    1 row, 2 columns:
    [Start] -- [Finish]
    """
    level = Level(1, 2)  # 1 row, 2 columns

    # Set both cells to walkable
    level.set_cell_type(0, 0, 'walkable')  # Start cell
    level.set_cell_type(0, 1, 'walkable')  # Finish cell

    # Set sides for start cell: only right open
    start_cell = level.get_cell(0, 0)
    start_cell.set_side('up', False)
    start_cell.set_side('down', False)
    start_cell.set_side('left', False)
    start_cell.set_side('right', True)

    # Set sides for finish cell: left open (to start), right open (finish side, no neighbor)
    finish_cell = level.get_cell(0, 1)
    finish_cell.set_side('up', False)
    finish_cell.set_side('down', False)
    finish_cell.set_side('left', True)
    finish_cell.set_side('right', True)

    # Set start and finish positions
    level.set_start(0, 0)
    level.set_finish(0, 1, 'right')

    return level


if __name__ == "__main__":
    # Simple sanity test
    lvl = load_default_level()
    print(f"Level: {lvl.rows} x {lvl.cols}")
    print(f"Start: {lvl.start_pos}, Finish: {lvl.finish_pos} (side={lvl.finish_side})")
    for r in range(lvl.rows):
        row_types = [lvl.grid[r][c].type[0].upper() for c in range(lvl.cols)]
        print("".join(row_types))
