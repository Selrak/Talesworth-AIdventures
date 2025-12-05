import tkinter as tk
import sys

try:
    from PIL import Image, ImageTk
except ImportError:
    print("Pillow library not found. Please install it using: pip install Pillow")
    sys.exit(1)

from level import load_default_level, load_level_from_file, Level, Cell  # Uses the shared Level / Cell defs

# --- Global configuration ---

TILE_SIZE = 50  # Size of each grid cell in pixels

# Colors
COLOR_WALKABLE = "#F5F5DC"   # off-white / light stone
COLOR_UNWALKABLE = "#4B3621"  # dark brownish
COLOR_PIT = "#202020"         # dark, "hole"-like (can be adjusted later)
COLOR_START = "#7CFC00"       # pasture green
COLOR_FINISH = "#DAA520"      # warm gold
COLOR_GATE = "#A9A9A9"        # dark grey for the gate
COLOR_KEY_TEXT = "#FFD700"    # gold color for the key symbol
COLOR_GRID_LINE = "#000000"   # black for closed sides

# Colors for paired items
# Doors: Magenta, Cyan, Yellow, Blue, Red, Green (reverse of GRBYCM)
DOOR_COLORS = ["#FF00FF", "#00FFFF", "#FFFF00", "#0000FF", "#FF0000", "#00FF00"]

# Map internal item names to their display characters
ITEM_DISPLAY_MAP = {
    'gate_key': '🔑'
}

# Dictionary to hold the PhotoImage objects for Questy's sprite
questy_images = {}

# --- Global variables for placement mode and counters ---

placement_mode = None  # None, 'gold', or 'door'
gold_count = 2  # Starting counts; adjustable
door_count = 1
simulation_running = False
play_speed = 10.0  # Default speed; << decreases, >> increases
held_items = []  # List to track inventory items (e.g., 'gate_key'); refresh frame when changed

current_level: Level | None = None
questy_pos: tuple[int, int] | None = None
questy_entry_direction: str | None = None # 'up', 'down', 'left', 'right' - direction of entry into current cell
questy_facing_direction: str | None = None # Direction Questy is currently facing

def load_questy_images():
    """
    Loads the Questy.png sprite and creates rotated versions for each direction.
    Stores them as PhotoImage objects in the global questy_images dictionary.
    """
    global questy_images
    try:
        # Load the base image (which is facing LEFT)
        base_image = Image.open("Questy.png")

        # Resize the image to fit within a tile, preserving aspect ratio
        base_image.thumbnail((TILE_SIZE - 4, TILE_SIZE - 4), Image.Resampling.LANCZOS)

        # Create rotated and flipped versions
        questy_images['left'] = ImageTk.PhotoImage(base_image)
        questy_images['right'] = ImageTk.PhotoImage(base_image.transpose(Image.FLIP_LEFT_RIGHT))
        # Use expand=True to prevent cropping on rotation
        questy_images['up'] = ImageTk.PhotoImage(base_image.rotate(-90, expand=True)) # Clockwise rotation for up
        questy_images['down'] = ImageTk.PhotoImage(base_image.rotate(90, expand=True)) # Counter-clockwise for down

        print("Questy sprites loaded and processed.")

    except FileNotFoundError:
        print("Error: Questy.png not found. Make sure it's in the same directory.")
        questy_images = {} # Ensure it's empty so the game can fall back gracefully

def enter_placement_mode(item_type: str):
    global placement_mode
    placement_mode = item_type
    game_canvas.config(cursor='crosshair' if item_type == 'gold' else 'arrow')
    print(f"Entered placement mode for {item_type}")


def place_item(event: tk.Event):
    """
    Placeholder for item placement logic.

    Currently just logs grid coordinates and updates counters / labels.
    """
    global placement_mode, gold_count, door_count
    if not placement_mode:
        return

    x, y = event.x, event.y

    # Snap to grid
    grid_x = x // TILE_SIZE
    grid_y = y // TILE_SIZE
    print(f"Placed {placement_mode} at grid ({grid_x}, {grid_y})")

    if placement_mode == 'gold':
        if gold_count > 0:
            gold_count -= 1
            gold_btn.config(text=f"$ x {gold_count}")
    elif placement_mode == 'door':
        if door_count > 0:
            door_count -= 1
            door_btn.config(text=f"↑ x {door_count}")

    if (placement_mode == 'gold' and gold_count == 0) or (
        placement_mode == 'door' and door_count == 0
    ):
        placement_mode = None
        game_canvas.config(cursor='')  # Reset cursor


def change_speed(delta: float):
    global play_speed
    play_speed = max(0.5, min(20.0, play_speed + delta))  # Clamp between 0.5x and 5x
    print(f"Play speed changed to {play_speed}x")


def refresh_inventory():
    for widget in inventory_frame.winfo_children():
        widget.destroy()

    display_text = ""
    if not held_items:
        display_text = "Empty"
        fg_color = "#888888" # Grey for "Empty" text
    else:
        # Join all item symbols into a single string
        display_items = [ITEM_DISPLAY_MAP.get(item, item) for item in held_items]
        display_text = " ".join(display_items)
        fg_color = COLOR_KEY_TEXT # Gold for the item symbols
    tk.Label(inventory_frame, text=display_text, bg="#F5F5DC", fg=fg_color, font=("Helvetica", 16)).pack(pady=5)

def blend_colors(color1_hex: str, color2_hex: str, alpha: float = 0.5) -> str:
    """
    Blends two hex colors with a given alpha.
    """
    # Convert hex to RGB tuples
    r1, g1, b1 = int(color1_hex[1:3], 16), int(color1_hex[3:5], 16), int(color1_hex[5:7], 16)
    r2, g2, b2 = int(color2_hex[1:3], 16), int(color2_hex[3:5], 16), int(color2_hex[5:7], 16)

    # Perform alpha blending
    r = int(r1 * alpha + r2 * (1 - alpha))
    g = int(g1 * alpha + g2 * (1 - alpha))
    b = int(b1 * alpha + b2 * (1 - alpha))
    return f'#{r:02x}{g:02x}{b:02x}'


def draw_level(level: Level, canvas: tk.Canvas, questy_position: tuple[int, int] | None):
    """
    Render the level grid on the given canvas.

    - Walkable cells: off white / stone.
    - Unwalkable cells: dark brownish.
    - Pit cells: dark "hole".
    - Start cell: pasture green.
    - Finish cell: warm gold.
    - Questy: letter 'Q' in the corresponding cell.
    - Closed sides: black line on that edge.
    - Open sides: no line.
    """
    canvas.delete("all")

    if level is None:
        return

    rows, cols = level.rows, level.cols
    width = cols * TILE_SIZE
    height = rows * TILE_SIZE
    canvas.config(scrollregion=(0, 0, width, height))

    for r in range(rows):
        for c in range(cols):
            cell = level.get_cell(r, c)
            x0 = c * TILE_SIZE
            y0 = r * TILE_SIZE
            x1 = x0 + TILE_SIZE
            y1 = y0 + TILE_SIZE

            # Base fill by type
            # Levers are on walkable tiles, so handle them first.
            if cell.type == 'lever':
                fill = COLOR_WALKABLE
            elif cell.type == 'walkable':
                fill = COLOR_WALKABLE
            elif cell.type == 'pit':
                fill = COLOR_PIT
            elif cell.type == 'gate':
                fill = COLOR_GATE
            elif cell.type == 'door':
                color_index = cell.pair_id % len(DOOR_COLORS) if cell.pair_id is not None else 0
                door_color = DOOR_COLORS[color_index]
                # If the door is open, blend its color to make it semi-transparent.
                fill = blend_colors(door_color, COLOR_WALKABLE, 0.5) if cell.is_open else door_color
            else:
                # 'unwalkable' or unknown -> treat as non-walkable
                fill = COLOR_UNWALKABLE

            # Override for start / finish
            if level.start_pos == (r, c):
                fill = COLOR_START
            if level.finish_pos == (r, c):
                fill = COLOR_FINISH

            canvas.create_rectangle(
                x0,
                y0,
                x1,
                y1,
                fill=fill,
                outline="",  # cell border not used for open/closed; we draw lines explicitly
            )

            # Draw special features on top of the base fill
            # Gate bars
            if cell.type == 'gate':
                # Draw three vertical bars to represent a gate
                bar_width = TILE_SIZE / 10
                for i in range(1, 4):
                    bar_x = x0 + i * TILE_SIZE / 4
                    canvas.create_line(bar_x, y0, bar_x, y1, fill=COLOR_GRID_LINE, width=bar_width)

            # Key symbol
            if cell.item == 'gate_key':
                canvas.create_text(
                    x0 + TILE_SIZE / 2, y0 + TILE_SIZE / 2,
                    text="🔑",
                    font=("Helvetica", TILE_SIZE // 2),
                    fill=COLOR_KEY_TEXT
                )
            
            # Lever disc
            if cell.type == 'lever':
                color_index = cell.pair_id % len(DOOR_COLORS) if cell.pair_id is not None else 0
                lever_color = DOOR_COLORS[color_index]
                # Draw a disc in the middle of the cell
                disc_radius = TILE_SIZE / 4
                cx, cy = x0 + TILE_SIZE / 2, y0 + TILE_SIZE / 2
                canvas.create_oval(
                    cx - disc_radius, cy - disc_radius,
                    cx + disc_radius, cy + disc_radius,
                    fill=lever_color,
                    outline=COLOR_GRID_LINE,
                    width=2
                )

            # Draw closed sides as black lines
            # Up edge
            if not cell.sides.get('up', False):
                canvas.create_line(x0, y0, x1, y0, fill=COLOR_GRID_LINE, width=2)

            # Down edge
            if not cell.sides.get('down', False):
                canvas.create_line(x0, y1, x1, y1, fill=COLOR_GRID_LINE, width=2)

            # Left edge
            if not cell.sides.get('left', False):
                canvas.create_line(x0, y0, x0, y1, fill=COLOR_GRID_LINE, width=2)

            # Right edge
            if not cell.sides.get('right', False):
                canvas.create_line(x1, y0, x1, y1, fill=COLOR_GRID_LINE, width=2)
            
            # Draw priority arrow for R/L cells
            if cell.priority and cell.get_open_sides_count() == 3:
                # Find the closed side to determine the T-junction's orientation
                try:
                    closed_side = next(side for side, is_open in cell.sides.items() if not is_open)
                except StopIteration:
                    continue # Should not happen for a 3-open-side cell

                # Determine the exit direction when entering from opposite the closed side
                sides_clockwise = ['up', 'right', 'down', 'left']
                entry_index = sides_clockwise.index(closed_side)
                exit_direction = None

                if cell.priority == 'right': # Clockwise turn
                    for i in range(1, 4):
                        next_side = sides_clockwise[(entry_index + i) % 4]
                        if cell.sides[next_side]:
                            exit_direction = next_side
                            break
                elif cell.priority == 'left': # Counter-clockwise turn
                    for i in range(1, 4):
                        next_side = sides_clockwise[(entry_index - i + 4) % 4]
                        if cell.sides[next_side]:
                            exit_direction = next_side
                            break
                
                # Draw the arrow character pointing towards the exit direction
                if exit_direction:
                    cx, cy = x0 + TILE_SIZE / 2, y0 + TILE_SIZE / 2
                    arrow_char = ''
                    if exit_direction == 'up':
                        arrow_char = '↑'
                    elif exit_direction == 'down':
                        arrow_char = '↓'
                    elif exit_direction == 'left':
                        arrow_char = '←'
                    elif exit_direction == 'right':
                        arrow_char = '→'
                    
                    if arrow_char:
                        canvas.create_text(
                            cx, cy,
                            text=arrow_char,
                            font=("Helvetica", TILE_SIZE // 2, "bold"),
                            fill="#333333" # A slightly softer black/grey
                        )




    # Draw Questy as letter Q
    if questy_position is not None:
        qr, qc = questy_position
        if 0 <= qr < rows and 0 <= qc < cols:
            cx = qc * TILE_SIZE + TILE_SIZE / 2
            cy = qr * TILE_SIZE + TILE_SIZE / 2
            
            # Draw Questy sprite if available
            if questy_facing_direction in questy_images:
                questy_img = questy_images[questy_facing_direction]
                canvas.create_image(cx, cy, image=questy_img)
            


# --- UI construction ---

root = tk.Tk()
root.title("Talesworth Adventure Recreation")
root.geometry("800x600")  # Adjustable

# Left panel for UI
left_frame = tk.Frame(root, width=150, height=600, bg="#D2B48C")  # Tan
left_frame.pack(side=tk.LEFT, fill=tk.Y)

# CLEAR TOOLS button
clear_btn = tk.Button(left_frame, text="CLEAR TOOLS", command=lambda: print("CLEAR TOOLS clicked"))
clear_btn.pack(pady=5, padx=10, fill=tk.X)

# Gold button (clickable for placement)
gold_btn = tk.Button(
    left_frame,
    text=f"$ x {gold_count}",
    bg="#D2B48C",
    relief=tk.RIDGE,
    command=lambda: enter_placement_mode('gold'),
)
gold_btn.pack(pady=5, padx=10, fill=tk.X)

# One-way door button (clickable for placement)
door_btn = tk.Button(
    left_frame,
    text=f"↑ x {door_count}",
    bg="#D2B48C",
    relief=tk.RIDGE,
    command=lambda: enter_placement_mode('door'),
)
door_btn.pack(pady=5, padx=10, fill=tk.X)

# GO! button
go_btn = tk.Button(left_frame, text="GO!", command=lambda: start_simulation())
go_btn.pack(pady=10, padx=10, fill=tk.X)

# RESET button
reset_btn = tk.Button(left_frame, text="RESET", command=lambda: reset_simulation())
reset_btn.pack(pady=5, padx=10, fill=tk.X)

# Inventory area (empty frame; items added dynamically)
inventory_frame = tk.Frame(left_frame, bg="#F5F5DC", relief=tk.SUNKEN, height=100)
inventory_frame.pack(pady=10, padx=10, fill=tk.X)
inventory_frame.pack_propagate(False) # Prevent frame from shrinking


# Gem count (starts at 0)
gem_frame = tk.Frame(left_frame, bg="#D2B48C", relief=tk.RIDGE)
gem_frame.pack(pady=20, padx=10, fill=tk.X)
tk.Label(gem_frame, text="Gems", bg="#D2B48C").pack()
tk.Label(gem_frame, text="0 of 25", bg="#D2B48C").pack()

# Speed controls
speed_frame = tk.Frame(left_frame, bg="#D2B48C")
speed_frame.pack(pady=10, padx=10, fill=tk.X)
tk.Button(speed_frame, text="<<", command=lambda: change_speed(-0.5)).pack(side=tk.LEFT)
tk.Button(speed_frame, text="<", command=lambda: change_speed(-0.1)).pack(side=tk.LEFT)
tk.Button(speed_frame, text=">", command=lambda: change_speed(0.1)).pack(side=tk.LEFT)
tk.Button(speed_frame, text=">>", command=lambda: change_speed(0.5)).pack(side=tk.LEFT)

# MAP button
map_btn = tk.Button(left_frame, text="MAP", command=lambda: print("MAP clicked"))
map_btn.pack(pady=5, padx=10, fill=tk.X)

# Right side: level view (canvas; bind for placement clicks)
game_canvas = tk.Canvas(root, width=650, height=600, bg="#ADD8E6")  # Background unused under cells
game_canvas.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)
game_canvas.bind("<Button-1>", place_item)


def simulation_step():
    """
    Executes a single step of Questy's movement based on game dynamics.
    Schedules the next step if the simulation is still running.
    """
    global simulation_running, questy_pos, questy_entry_direction, questy_facing_direction

    if not simulation_running or not current_level or not questy_pos:
        return

    r, c = questy_pos
    current_cell = current_level.get_cell(r, c)

    # --- Determine Exit Direction ---
    # Dynamically determine open sides, considering locked gates
    open_sides = []
    for side, is_structurally_open in current_cell.sides.items():
        # A side might be structurally open but functionally blocked.
        # We need to check the neighbor's status.
        neighbor = current_level.get_neighbor(r, c, side)

        # A gate is traversable only if we have the key.
        if neighbor and neighbor.type == 'gate' and 'gate_key' not in held_items:
            continue # Blocked by gate

        # A door is traversable only if it's open.
        if neighbor and neighbor.type == 'door' and not neighbor.is_open:
            continue # Blocked by closed door

        if is_structurally_open:
            open_sides.append(side)

    num_open_sides = len(open_sides)
    exit_direction = None

    if num_open_sides == 1:
        # Dead end (or start cell): exit through the only open side.
        exit_direction = open_sides[0]
    elif num_open_sides == 2:
        # Corridor: exit through the other open side.
        exit_direction = next(side for side in open_sides if side != questy_entry_direction)
    elif num_open_sides == 3:
        # T-junction: use priority.
        opposite_map = {'up': 'down', 'down': 'up', 'left': 'right', 'right': 'left'}
        closed_side = next((side for side, is_open in current_cell.sides.items() if not is_open), None)

        # The priority rule ONLY applies if entering from the side opposite the closed wall.
        if current_cell.priority and closed_side and questy_entry_direction == opposite_map.get(closed_side):
            sides_clockwise = ['up', 'right', 'down', 'left']
            entry_index = sides_clockwise.index(questy_entry_direction)

            if current_cell.priority == 'right': # "next side counter-clockwise"
                # Find next open side counter-clockwise
                for i in range(1, 4):
                    next_side = sides_clockwise[(entry_index - i + 4) % 4]
                    if next_side in open_sides:
                        exit_direction = next_side
                        break
            elif current_cell.priority == 'left': # "next side clockwise"
                # Find next open side clockwise
                for i in range(1, 4):
                    next_side = sides_clockwise[(entry_index + i) % 4]
                    if next_side in open_sides:
                        exit_direction = next_side
                        break
        else:
            # Standard 3-way junction behavior: always go straight.
            # The only case where straight is blocked is the priority-turn case, handled above.
            opposite_side = opposite_map[questy_entry_direction]
            exit_direction = opposite_side

    elif num_open_sides == 4:
        # Crossroads: exit through the opposite side.
        opposite_map = {'up': 'down', 'down': 'up', 'left': 'right', 'right': 'left'}
        exit_direction = opposite_map.get(questy_entry_direction)

    if not exit_direction:
        print(f"Error: Questy is stuck in a cell with {num_open_sides} open sides and no valid exit!")
        reset_simulation()
        return

    # Update Questy's facing direction for the next draw cycle
    questy_facing_direction = exit_direction

    # --- Check for Win Condition BEFORE moving ---
    # If Questy is on the finish cell, the rules guarantee he will exit correctly.
    if questy_pos == current_level.finish_pos:
        print("Questy reached the finish! Level complete!")
        # A small delay can make the win more visible before reset
        root.after(1000, reset_simulation)
        return # Stop the simulation

    # --- Move Questy and update state for next step ---
    next_r, next_c = r, c
    if exit_direction == 'up':
        next_r -= 1
        questy_entry_direction = 'down'
    elif exit_direction == 'down':
        next_r += 1
        questy_entry_direction = 'up'
    elif exit_direction == 'left':
        next_c -= 1
        questy_entry_direction = 'right'
    elif exit_direction == 'right':
        next_c += 1
        questy_entry_direction = 'left'

    questy_pos = (next_r, next_c)

    # --- Redraw and Check for Events ---
    draw_level(current_level, game_canvas, questy_pos)

    # Check for win/loss conditions
    if check_current_cell(): # Returns True if game should stop (win/loss)
        return # Stop the loop

    # Schedule the next step
    root.after(int(1000 / play_speed), simulation_step)


def start_simulation():
    """
    Starts the simulation loop for Questy's movement.
    """
    global simulation_running

    if simulation_running or current_level is None or questy_pos is None:
        return

    print("GO! clicked. Starting simulation.")
    simulation_running = True
    go_btn.config(state=tk.DISABLED)

    # Kick off the first step of the simulation
    simulation_step()


def reset_simulation():
    """
    Resets the simulation to its initial state as per the specifications.
    - Questy returns to the start cell.
    - Questy's entry direction is cleared.
    - The GO! button is re-enabled.
    - The simulation stops.
    """
    global simulation_running, questy_pos, questy_entry_direction, questy_facing_direction

    # Stop any running simulation before resetting
    if current_level is None:
        return

    print("Simulation reset.")
    simulation_running = False
    questy_entry_direction = None

    # Reset Questy's position to the start
    questy_pos = current_level.start_pos

    # Set initial facing direction based on the start cell's exit
    start_cell = current_level.get_cell(*questy_pos)
    try:
        initial_facing = next(side for side, is_open in start_cell.sides.items() if is_open)
        questy_facing_direction = initial_facing
    except StopIteration:
        questy_facing_direction = None # Should not happen on a valid start cell

    # Reset inventory and items on the map
    held_items.clear()
    if current_level.gate_key_pos:
        r, c = current_level.gate_key_pos
        current_level.get_cell(r, c).item = 'gate_key'
    
    # Reset all doors to closed
    for door_pos in current_level.doors.values():
        door_cell = current_level.get_cell(*door_pos)
        if door_cell:
            door_cell.is_open = False
            # Ensure the walls around the door are correctly re-established
            update_sides_around_cell(current_level, *door_pos)

    refresh_inventory()
    # Re-enable the GO! button
    go_btn.config(state=tk.NORMAL)

    # Redraw the level to show Questy back at the start
    draw_level(current_level, game_canvas, questy_pos)

def _is_cell_traversable(cell: Cell | None) -> bool:
    """Helper to determine if a cell can be moved into."""
    if not cell:
        return False
    # A cell is traversable if it's not a wall and not a closed door.
    return cell.type != 'unwalkable' and not (cell.type == 'door' and not cell.is_open)

def update_sides_around_cell(level: Level, r: int, c: int):
    """
    Recalculates the open/closed status of the sides for a cell and its neighbors.
    Essential for when a door opens or closes.
    """
    cell_to_update = level.get_cell(r, c)
    if not cell_to_update:
        return

    # Update the sides of all neighbors of the toggled cell
    opposite_map = {'up': 'down', 'down': 'up', 'left': 'right', 'right': 'left'}
    for direction in ['up', 'down', 'left', 'right']:
        neighbor = level.get_neighbor(r, c, direction)
        opposite_direction = opposite_map[direction]

        if neighbor:
            # Update the neighbor's side that points towards the door cell.
            is_open_from_neighbor = _is_cell_traversable(cell_to_update)
            neighbor.set_side(opposite_direction, is_open_from_neighbor)

            # Update the door cell's side that points towards the neighbor.
            is_open_from_cell = _is_cell_traversable(neighbor)
            cell_to_update.set_side(direction, is_open_from_cell)

def check_current_cell() -> bool:
    """
    Checks the cell Questy is on for events like pits or the finish.
    Returns True if the game should stop, False otherwise.
    """
    if not questy_pos or not current_level:
        return True # Stop if state is invalid

    r, c = questy_pos

    # Check for out of bounds (which can happen if Questy exits the finish cell)
    if (r, c) == current_level.finish_pos and questy_entry_direction == current_level.finish_side:
        print("Questy reached the finish! Level complete!")
        # A small delay can make the win more visible before reset
        root.after(1000, reset_simulation)
        return True

    cell = current_level.get_cell(r, c)
    if not cell: # Questy moved off the map through a non-finish exit
        print("Questy moved off the map! Resetting.")
        root.after(500, reset_simulation)
        return True
    elif cell.type == 'pit':
        print("Questy fell into a pit! Resetting level.")
        root.after(500, reset_simulation)
        return True
    
    # Check for items
    if cell.item == 'gate_key':
        print("Questy picked up the gate key!")
        cell.item = None # Remove key from cell
        held_items.append('gate_key')
        refresh_inventory()
    
    # Check for levers
    if cell.type == 'lever' and cell.pair_id is not None:
        door_pos = current_level.doors.get(cell.pair_id)
        if door_pos:
            door_cell = current_level.get_cell(*door_pos)
            door_cell.is_open = not door_cell.is_open # Toggle state
            print(f"Lever {cell.pair_id} stepped on. Door {cell.pair_id} is now {'OPEN' if door_cell.is_open else 'CLOSED'}.")
            # The level's structure has changed, so we must update the sides around the door.
            update_sides_around_cell(current_level, *door_pos)


    return False

def main():
    global current_level, questy_pos

    # Load images before creating the main window content
    load_questy_images()

    # Check for a command-line argument for the level file
    if len(sys.argv) > 1:
        level_file = sys.argv[1]
        try:
            current_level = load_level_from_file(level_file)
            print(f"Loaded level from file: {level_file}")
        except (FileNotFoundError, ValueError) as e:
            print(f"Error loading level: {e}")
            print("Falling back to default level.")
            current_level = load_default_level()
    else:
        # Load default level if no file is provided
        print("No level file specified, loading default level.")
        current_level = load_default_level()

    # Reset to the initial state (places Questy, draws level, etc.)
    reset_simulation()

    # Enter the Tk main loop
    root.mainloop()


if __name__ == "__main__":
    main()
