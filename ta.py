import tkinter as tk
import sys

try:
    from PIL import Image, ImageTk
except ImportError:
    print("Pillow library not found. Please install it using: pip install Pillow")
    sys.exit(1)

# Import the renamed classes from level.py
from level import load_default_level, load_level_from_file, MapData, GridTileData

# --- Global configuration ---

TILE_SIZE = 50  # Size of each grid tile in pixels

# Colors
COLOR_WALKABLE = "#F5F5DC"   # off-white / light stone (AS: tileFloor)
COLOR_UNWALKABLE = "#4B3621"  # dark brownish
COLOR_PIT = "#202020"         # dark, "hole"-like (AS: pit)
COLOR_START = "#7CFC00"       # pasture green (AS: tileStart)
COLOR_NEXT_MAP = "#DAA520"    # warm gold (AS: nextMap / finish)
COLOR_GATE = "#A9A9A9"        # dark grey for the gate (AS: gate01MC)
COLOR_KEY_TEXT = "#FFD700"    # gold color for the key symbol (AS: key01)
COLOR_GRID_LINE = "#000000"   # black for closed sides

# Colors for paired items (Lever Doors)
# Doors: Magenta, Cyan, Yellow, Blue, Red, Green (reverse of typical GRBYCM)
LEVER_DOOR_COLORS = ["#FF00FF", "#00FFFF", "#FFFF00", "#0000FF", "#FF0000", "#00FF00"]

# Map internal icon types to their display characters
ICON_DISPLAY_MAP = {
    'key': '🔑'
}

# Dictionary to hold the PhotoImage objects for Questy's sprite (AS: warriorMC)
questy_images = {}

# --- Global variables for placement mode and counters ---

placement_mode = None  # None, 'loot', or 'one_way_gate'
loot_count = 2         # Starting count for Loot Bags (AS: loot / ID 230)
one_way_gate_count = 1 # Starting count for One-Way Gates (AS: oneWayGateMC / ID 231)
simulation_running = False
play_speed = 10.0      # Default speed
inventory = []         # List to track held items (e.g., 'key')

current_map: MapData | None = None
questy_pos: tuple[int, int] | None = None
questy_entry_direction: str | None = None # Direction of entry into the current tile
questy_facing_direction: str | None = None # Direction Questy is currently facing

def load_questy_images():
    """
    Loads the Questy.png sprite and creates rotated versions for each direction.
    Corresponds to the 'warriorMC' asset in ActionScript.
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
        questy_images['up'] = ImageTk.PhotoImage(base_image.rotate(-90, expand=True))
        questy_images['down'] = ImageTk.PhotoImage(base_image.rotate(90, expand=True))

        print("Questy sprites loaded.")

    except FileNotFoundError:
        print("Error: Questy.png not found. Make sure it's in the same directory.")
        questy_images = {}

def enter_placement_mode(item_type: str):
    """
    Sets the UI state for placing user tools (Loot or One-Way Gates).
    """
    global placement_mode
    placement_mode = item_type
    game_canvas.config(cursor='crosshair' if item_type == 'loot' else 'arrow')
    print(f"Entered placement mode for {item_type}")

def place_item(event: tk.Event):
    """
    Handles user clicks on the canvas to place Loot or One-Way Gates.
    Updates the respective counts and UI labels.
    """
    global placement_mode, loot_count, one_way_gate_count
    if not placement_mode:
        return

    x, y = event.x, event.y

    # Snap to grid
    grid_x = x // TILE_SIZE
    grid_y = y // TILE_SIZE
    print(f"Placed {placement_mode} at grid ({grid_x}, {grid_y})")

    if placement_mode == 'loot':
        if loot_count > 0:
            loot_count -= 1
            loot_btn.config(text=f"$ x {loot_count}")
    elif placement_mode == 'one_way_gate':
        if one_way_gate_count > 0:
            one_way_gate_count -= 1
            gate_btn.config(text=f"↑ x {one_way_gate_count}")

    # Exit placement mode if counters run out
    if (placement_mode == 'loot' and loot_count == 0) or (
        placement_mode == 'one_way_gate' and one_way_gate_count == 0
    ):
        placement_mode = None
        game_canvas.config(cursor='')  # Reset cursor

def change_speed(delta: float):
    """Adjust the simulation speed."""
    global play_speed
    play_speed = max(0.5, min(20.0, play_speed + delta))
    print(f"Play speed changed to {play_speed}x")

def refresh_inventory():
    """Redraws the inventory panel with current held items."""
    for widget in inventory_frame.winfo_children():
        widget.destroy()

    display_text = ""
    if not inventory:
        display_text = "Empty"
        fg_color = "#888888"
    else:
        # Join all item symbols into a single string
        display_items = [ICON_DISPLAY_MAP.get(item, item) for item in inventory]
        display_text = " ".join(display_items)
        fg_color = COLOR_KEY_TEXT
    tk.Label(inventory_frame, text=display_text, bg="#F5F5DC", fg=fg_color, font=("Helvetica", 16)).pack(pady=5)

def blend_colors(color1_hex: str, color2_hex: str, alpha: float = 0.5) -> str:
    """Blends two hex colors with a given alpha."""
    r1, g1, b1 = int(color1_hex[1:3], 16), int(color1_hex[3:5], 16), int(color1_hex[5:7], 16)
    r2, g2, b2 = int(color2_hex[1:3], 16), int(color2_hex[3:5], 16), int(color2_hex[5:7], 16)
    r = int(r1 * alpha + r2 * (1 - alpha))
    g = int(g1 * alpha + g2 * (1 - alpha))
    b = int(b1 * alpha + b2 * (1 - alpha))
    return f'#{r:02x}{g:02x}{b:02x}'

def draw_map(map_data: MapData, canvas: tk.Canvas, questy_position: tuple[int, int] | None):
    """
    Render the map grid on the given canvas.
    Corresponds to drawing the 'floorLayer' and 'iconLayer' from the AS code.

    - Walkable tiles: off-white.
    - Unwalkable tiles: dark brownish.
    - Pit tiles: dark "hole".
    - Start tile: pasture green.
    - NextMap tile: warm gold.
    - Questy: sprite (if available).
    - Closed sides: black lines.
    """
    canvas.delete("all")

    if map_data is None:
        return

    rows, cols = map_data.rows, map_data.cols
    width = cols * TILE_SIZE
    height = rows * TILE_SIZE
    canvas.config(scrollregion=(0, 0, width, height))

    for r in range(rows):
        for c in range(cols):
            tile = map_data.get_tile(r, c)
            x0 = c * TILE_SIZE
            y0 = r * TILE_SIZE
            x1 = x0 + TILE_SIZE
            y1 = y0 + TILE_SIZE

            # Base fill by tile_type
            if tile.tile_type == 'lever':
                fill = COLOR_WALKABLE
            elif tile.tile_type == 'walkable':
                fill = COLOR_WALKABLE
            elif tile.tile_type == 'pit':
                fill = COLOR_PIT
            elif tile.tile_type == 'gate':
                fill = COLOR_GATE
            elif tile.tile_type == 'lever_door':
                # Determine color based on pair_id
                color_index = tile.pair_id % len(LEVER_DOOR_COLORS) if tile.pair_id is not None else 0
                door_color = LEVER_DOOR_COLORS[color_index]
                # If the door is open, blend its color to make it semi-transparent
                fill = blend_colors(door_color, COLOR_WALKABLE, 0.5) if tile.is_open else door_color
            else:
                fill = COLOR_UNWALKABLE

            # Override for start / next_map
            if map_data.start_tile == (r, c):
                fill = COLOR_START
            if map_data.next_map_tile == (r, c):
                fill = COLOR_NEXT_MAP

            canvas.create_rectangle(x0, y0, x1, y1, fill=fill, outline="")

            # Draw special features (Gate bars)
            if tile.tile_type == 'gate':
                bar_width = TILE_SIZE / 10
                for i in range(1, 4):
                    bar_x = x0 + i * TILE_SIZE / 4
                    canvas.create_line(bar_x, y0, bar_x, y1, fill=COLOR_GRID_LINE, width=bar_width)

            # Draw Key icon
            if tile.icon_type == 'key':
                canvas.create_text(
                    x0 + TILE_SIZE / 2, y0 + TILE_SIZE / 2,
                    text="🔑",
                    font=("Helvetica", TILE_SIZE // 2),
                    fill=COLOR_KEY_TEXT
                )
            
            # Draw Lever disc
            if tile.tile_type == 'lever':
                color_index = tile.pair_id % len(LEVER_DOOR_COLORS) if tile.pair_id is not None else 0
                lever_color = LEVER_DOOR_COLORS[color_index]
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
            if not tile.sides.get('up', False):
                canvas.create_line(x0, y0, x1, y0, fill=COLOR_GRID_LINE, width=2)
            if not tile.sides.get('down', False):
                canvas.create_line(x0, y1, x1, y1, fill=COLOR_GRID_LINE, width=2)
            if not tile.sides.get('left', False):
                canvas.create_line(x0, y0, x0, y1, fill=COLOR_GRID_LINE, width=2)
            if not tile.sides.get('right', False):
                canvas.create_line(x1, y0, x1, y1, fill=COLOR_GRID_LINE, width=2)
            
            # Draw Arrow Tiles (Priority indicators at 3-way junctions)
            if tile.arrow_tile and tile.get_open_sides_count() == 3:
                # Logic to determine which way the arrow points on screen
                try:
                    closed_side = next(side for side, is_open in tile.sides.items() if not is_open)
                except StopIteration:
                    continue

                sides_clockwise = ['up', 'right', 'down', 'left']
                entry_index = sides_clockwise.index(closed_side)
                exit_direction = None

                if tile.arrow_tile == 'right': # Turn clockwise relative to entry
                    for i in range(1, 4):
                        next_side = sides_clockwise[(entry_index + i) % 4]
                        if tile.sides[next_side]:
                            exit_direction = next_side
                            break
                elif tile.arrow_tile == 'left': # Turn counter-clockwise relative to entry
                    for i in range(1, 4):
                        next_side = sides_clockwise[(entry_index - i + 4) % 4]
                        if tile.sides[next_side]:
                            exit_direction = next_side
                            break
                
                if exit_direction:
                    cx, cy = x0 + TILE_SIZE / 2, y0 + TILE_SIZE / 2
                    arrow_char = {'up': '↑', 'down': '↓', 'left': '←', 'right': '→'}.get(exit_direction, '')
                    if arrow_char:
                        canvas.create_text(cx, cy, text=arrow_char, font=("Helvetica", TILE_SIZE // 2, "bold"), fill="#333333")

    # Draw Questy (Warrior) sprite
    if questy_position is not None:
        qr, qc = questy_position
        if 0 <= qr < rows and 0 <= qc < cols:
            cx = qc * TILE_SIZE + TILE_SIZE / 2
            cy = qr * TILE_SIZE + TILE_SIZE / 2
            
            if questy_facing_direction in questy_images:
                questy_img = questy_images[questy_facing_direction]
                canvas.create_image(cx, cy, image=questy_img)

# --- UI construction ---

root = tk.Tk()
root.title("Talesworth Adventure Recreation")
root.geometry("800x600")

# Left panel for UI
left_frame = tk.Frame(root, width=150, height=600, bg="#D2B48C")
left_frame.pack(side=tk.LEFT, fill=tk.Y)

# CLEAR TOOLS button
clear_btn = tk.Button(left_frame, text="CLEAR TOOLS", command=lambda: print("CLEAR TOOLS clicked"))
clear_btn.pack(pady=5, padx=10, fill=tk.X)

# Loot button (clickable for placement)
loot_btn = tk.Button(
    left_frame,
    text=f"$ x {loot_count}",
    bg="#D2B48C",
    relief=tk.RIDGE,
    command=lambda: enter_placement_mode('loot'),
)
loot_btn.pack(pady=5, padx=10, fill=tk.X)

# One-way gate button (clickable for placement)
gate_btn = tk.Button(
    left_frame,
    text=f"↑ x {one_way_gate_count}",
    bg="#D2B48C",
    relief=tk.RIDGE,
    command=lambda: enter_placement_mode('one_way_gate'),
)
gate_btn.pack(pady=5, padx=10, fill=tk.X)

# GO! button
go_btn = tk.Button(left_frame, text="GO!", command=lambda: start_simulation())
go_btn.pack(pady=10, padx=10, fill=tk.X)

# RESET button
reset_btn = tk.Button(left_frame, text="RESET", command=lambda: reset_simulation())
reset_btn.pack(pady=5, padx=10, fill=tk.X)

# Inventory area
inventory_frame = tk.Frame(left_frame, bg="#F5F5DC", relief=tk.SUNKEN, height=100)
inventory_frame.pack(pady=10, padx=10, fill=tk.X)
inventory_frame.pack_propagate(False)

# Gem count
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

# Right side: level view
game_canvas = tk.Canvas(root, width=650, height=600, bg="#ADD8E6")
game_canvas.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)
game_canvas.bind("<Button-1>", place_item)

def simulation_step():
    """
    Executes a single step of Questy's movement based on game dynamics.
    Handles movement, turns at intersections, interactions with tiles, and win/loss conditions.
    """
    global simulation_running, questy_pos, questy_entry_direction, questy_facing_direction

    if not simulation_running or not current_map or not questy_pos:
        return

    r, c = questy_pos
    current_tile = current_map.get_tile(r, c)

    # --- Determine Exit Direction ---
    # Determine effectively open sides, considering locked gates and closed doors
    open_sides = []
    for side, is_structurally_open in current_tile.sides.items():
        neighbor = current_map.get_neighbor(r, c, side)
        
        # Check specific blocking conditions
        if neighbor and neighbor.tile_type == 'gate' and 'key' not in inventory:
            continue # Blocked by locked gate
        if neighbor and neighbor.tile_type == 'lever_door' and not neighbor.is_open:
            continue # Blocked by closed lever door
        
        if is_structurally_open:
            open_sides.append(side)

    num_open_sides = len(open_sides)
    exit_direction = None

    if num_open_sides == 1:
        # Dead end (or start): exit through the only open side.
        exit_direction = open_sides[0]
    elif num_open_sides == 2:
        # Corridor: exit through the side we didn't enter from.
        exit_direction = next(side for side in open_sides if side != questy_entry_direction)
    elif num_open_sides == 3:
        # T-junction: use Arrow Tile (Priority) logic.
        opposite_map = {'up': 'down', 'down': 'up', 'left': 'right', 'right': 'left'}
        closed_side = next((side for side, is_open in current_tile.sides.items() if not is_open), None)

        # The arrow_tile rule ONLY applies if entering from the side opposite the closed wall.
        if current_tile.arrow_tile and closed_side and questy_entry_direction == opposite_map.get(closed_side):
            sides_clockwise = ['up', 'right', 'down', 'left']
            entry_index = sides_clockwise.index(questy_entry_direction)

            if current_tile.arrow_tile == 'right': # "next side counter-clockwise"
                for i in range(1, 4):
                    next_side = sides_clockwise[(entry_index - i + 4) % 4]
                    if next_side in open_sides:
                        exit_direction = next_side
                        break
            elif current_tile.arrow_tile == 'left': # "next side clockwise"
                for i in range(1, 4):
                    next_side = sides_clockwise[(entry_index + i) % 4]
                    if next_side in open_sides:
                        exit_direction = next_side
                        break
        else:
            # Standard 3-way junction behavior: go straight if possible.
            opposite_side = opposite_map[questy_entry_direction]
            exit_direction = opposite_side

    elif num_open_sides == 4:
        # Crossroads: exit through the opposite side.
        opposite_map = {'up': 'down', 'down': 'up', 'left': 'right', 'right': 'left'}
        exit_direction = opposite_map.get(questy_entry_direction)

    if not exit_direction:
        print(f"Error: Questy is stuck in a tile with {num_open_sides} open sides and no valid exit!")
        reset_simulation()
        return

    # Update Questy's facing direction
    questy_facing_direction = exit_direction

    # --- Check for Win Condition BEFORE moving ---
    if questy_pos == current_map.next_map_tile:
        print("Questy reached the next map! Level complete!")
        root.after(1000, reset_simulation)
        return

    # --- Move Questy ---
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

    # Redraw and check interactions
    draw_map(current_map, game_canvas, questy_pos)

    if check_current_tile(): # Returns True if game should stop
        return

    # Schedule next step
    root.after(int(1000 / play_speed), simulation_step)

def start_simulation():
    global simulation_running
    if simulation_running or current_map is None or questy_pos is None:
        return
    print("GO! clicked. Starting simulation.")
    simulation_running = True
    go_btn.config(state=tk.DISABLED)
    simulation_step()

def reset_simulation():
    """
    Resets the simulation to the initial state:
    - Questy returns to the start tile.
    - Inventory is cleared.
    - Doors are closed.
    """
    global simulation_running, questy_pos, questy_entry_direction, questy_facing_direction
    if current_map is None:
        return
    print("Simulation reset.")
    simulation_running = False
    questy_entry_direction = None
    questy_pos = current_map.start_tile

    # Determine initial facing direction based on start tile exit
    start_tile = current_map.get_tile(*questy_pos)
    try:
        initial_facing = next(side for side, is_open in start_tile.sides.items() if is_open)
        questy_facing_direction = initial_facing
    except StopIteration:
        questy_facing_direction = None

    # Reset items
    inventory.clear()
    if current_map.key_tile:
        r, c = current_map.key_tile
        current_map.get_tile(r, c).icon_type = 'key'
    
    # Reset lever doors
    for door_pos in current_map.lever_doors.values():
        door_tile = current_map.get_tile(*door_pos)
        if door_tile:
            door_tile.is_open = False
            update_sides_around_tile(current_map, *door_pos)

    refresh_inventory()
    go_btn.config(state=tk.NORMAL)
    draw_map(current_map, game_canvas, questy_pos)

def _is_tile_traversable(tile: GridTileData | None) -> bool:
    """Helper to determine if a tile can be moved into (checking walls/doors)."""
    if not tile:
        return False
    return tile.tile_type != 'unwalkable' and not (tile.tile_type == 'lever_door' and not tile.is_open)

def update_sides_around_tile(map_data: MapData, r: int, c: int):
    """
    Recalculates side openness for a tile and its neighbors.
    Crucial for updating state when doors open/close.
    """
    tile_to_update = map_data.get_tile(r, c)
    if not tile_to_update:
        return

    opposite_map = {'up': 'down', 'down': 'up', 'left': 'right', 'right': 'left'}
    for direction in ['up', 'down', 'left', 'right']:
        neighbor = map_data.get_neighbor(r, c, direction)
        opposite_direction = opposite_map[direction]

        if neighbor:
            # Update neighbor side pointing to this tile
            is_open_from_neighbor = _is_tile_traversable(tile_to_update)
            neighbor.set_side(opposite_direction, is_open_from_neighbor)

            # Update this tile side pointing to neighbor
            is_open_from_tile = _is_tile_traversable(neighbor)
            tile_to_update.set_side(direction, is_open_from_tile)

def check_current_tile() -> bool:
    """
    Checks the current tile for interactions (pits, keys, levers, exit).
    Returns True if the simulation loop should stop.
    """
    if not questy_pos or not current_map:
        return True

    r, c = questy_pos

    # Check for Exit Condition
    if (r, c) == current_map.next_map_tile and questy_entry_direction == current_map.next_map_side:
        print("Questy reached the next map! Level complete!")
        root.after(1000, reset_simulation)
        return True

    tile = current_map.get_tile(r, c)
    if not tile:
        print("Questy moved off the map! Resetting.")
        root.after(500, reset_simulation)
        return True
    elif tile.tile_type == 'pit':
        print("Questy fell into a pit! Resetting level.")
        root.after(500, reset_simulation)
        return True
    
    # Check for Key
    if tile.icon_type == 'key':
        print("Questy picked up the key!")
        tile.icon_type = None
        inventory.append('key')
        refresh_inventory()
    
    # Check for Levers
    if tile.tile_type == 'lever' and tile.pair_id is not None:
        door_pos = current_map.lever_doors.get(tile.pair_id)
        if door_pos:
            door_tile = current_map.get_tile(*door_pos)
            door_tile.is_open = not door_tile.is_open
            print(f"Lever {tile.pair_id} stepped on. Door {tile.pair_id} is now {'OPEN' if door_tile.is_open else 'CLOSED'}.")
            update_sides_around_tile(current_map, *door_pos)

    return False

def main():
    global current_map, questy_pos
    load_questy_images()

    if len(sys.argv) > 1:
        level_file = sys.argv[1]
        try:
            current_map = load_level_from_file(level_file)
            print(f"Loaded map from file: {level_file}")
        except (FileNotFoundError, ValueError) as e:
            print(f"Error loading map: {e}")
            print("Falling back to default map.")
            current_map = load_default_level()
    else:
        print("No level file specified, loading default map.")
        current_map = load_default_level()

    reset_simulation()
    root.mainloop()

if __name__ == "__main__":
    main()