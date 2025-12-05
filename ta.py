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

TILE_SIZE = 50 

# Colors
COLOR_WALKABLE = "#F5F5DC"   
COLOR_UNWALKABLE = "#4B3621"  
COLOR_PIT = "#202020"         
COLOR_START = "#7CFC00"       
COLOR_NEXT_MAP = "#DAA520"    
COLOR_GATE = "#A9A9A9"        
COLOR_KEY_TEXT = "#FFD700"    
COLOR_GRID_LINE = "#000000"   

LEVER_DOOR_COLORS = ["#FF00FF", "#00FFFF", "#FFFF00", "#0000FF", "#FF0000", "#00FF00"]

ICON_DISPLAY_MAP = {
    'key': '🔑'
}

questy_images = {}

# --- Global variables ---

placement_mode = None  
loot_count = 2         
one_way_gate_count = 1 
simulation_running = False
play_speed = 10.0      
inventory = []         

current_map: MapData | None = None
questy_pos: tuple[int, int] | None = None
questy_entry_direction: str | None = None 
questy_facing_direction: str | None = None 

def load_questy_images():
    global questy_images
    try:
        base_image = Image.open("Questy.png")
        base_image.thumbnail((TILE_SIZE - 4, TILE_SIZE - 4), Image.Resampling.LANCZOS)
        questy_images['left'] = ImageTk.PhotoImage(base_image)
        questy_images['right'] = ImageTk.PhotoImage(base_image.transpose(Image.FLIP_LEFT_RIGHT))
        questy_images['up'] = ImageTk.PhotoImage(base_image.rotate(-90, expand=True))
        questy_images['down'] = ImageTk.PhotoImage(base_image.rotate(90, expand=True))
    except FileNotFoundError:
        print("Error: Questy.png not found.")
        questy_images = {}

def enter_placement_mode(item_type: str):
    global placement_mode
    placement_mode = item_type
    game_canvas.config(cursor='crosshair' if item_type == 'loot' else 'arrow')

def place_item(event: tk.Event):
    global placement_mode, loot_count, one_way_gate_count, current_map
    if not placement_mode or not current_map:
        return

    x, y = event.x, event.y
    grid_x = x // TILE_SIZE
    grid_y = y // TILE_SIZE
    
    tile = current_map.get_tile(grid_y, grid_x)
    
    # Validation: Items usually placed on walkable floor
    if not tile or tile.tile_type == 'unwalkable':
        return

    if placement_mode == 'loot':
        if loot_count > 0:
            # In AS, loot is an iconTile (ID 230). 
            # We mimic this by setting a transient property or modifying icon_type.
            # Ideally, we should check if tile is empty.
            if tile.icon_type is None:
                tile.icon_type = 'loot'
                loot_count -= 1
                loot_btn.config(text=f"$ x {loot_count}")
                draw_map(current_map, game_canvas, questy_pos)

    elif placement_mode == 'one_way_gate':
        if one_way_gate_count > 0:
            # In AS, One Way Gate is ID 231.
            if tile.icon_type is None:
                tile.tile_type = 'one_way_gate' # It acts as a tile type override in behavior
                one_way_gate_count -= 1
                gate_btn.config(text=f"↑ x {one_way_gate_count}")
                draw_map(current_map, game_canvas, questy_pos)

    if (placement_mode == 'loot' and loot_count == 0) or (
        placement_mode == 'one_way_gate' and one_way_gate_count == 0
    ):
        placement_mode = None
        game_canvas.config(cursor='')

def change_speed(delta: float):
    global play_speed
    play_speed = max(0.5, min(20.0, play_speed + delta))

def refresh_inventory():
    for widget in inventory_frame.winfo_children():
        widget.destroy()

    display_text = "Empty" if not inventory else " ".join([ICON_DISPLAY_MAP.get(item, item) for item in inventory])
    fg_color = "#888888" if not inventory else COLOR_KEY_TEXT
    tk.Label(inventory_frame, text=display_text, bg="#F5F5DC", fg=fg_color, font=("Helvetica", 16)).pack(pady=5)

def blend_colors(color1_hex: str, color2_hex: str, alpha: float = 0.5) -> str:
    r1, g1, b1 = int(color1_hex[1:3], 16), int(color1_hex[3:5], 16), int(color1_hex[5:7], 16)
    r2, g2, b2 = int(color2_hex[1:3], 16), int(color2_hex[3:5], 16), int(color2_hex[5:7], 16)
    r = int(r1 * alpha + r2 * (1 - alpha))
    g = int(g1 * alpha + g2 * (1 - alpha))
    b = int(b1 * alpha + b2 * (1 - alpha))
    return f'#{r:02x}{g:02x}{b:02x}'

def is_tile_walkable(r: int, c: int) -> bool:
    """
    Equivalent to AS LookForUnblockedFloor + logic checking for specific blockers.
    """
    if not current_map: return False
    tile = current_map.get_tile(r, c)
    if not tile: return False # Out of bounds

    # Basic floor check (AS: tileID >= 20)
    if tile.tile_type == 'unwalkable':
        return False
    
    # Specific blocking logic
    if tile.blocked: # Used for closed One-Way Gates
        return False
    
    if tile.tile_type == 'lever_door' and not tile.is_open:
        return False
    
    if tile.tile_type == 'gate' and 'key' not in inventory:
        return False
        
    return True

def draw_map(map_data: MapData, canvas: tk.Canvas, questy_position: tuple[int, int] | None):
    canvas.delete("all")
    if map_data is None: return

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

            # --- Draw Fill ---
            fill = COLOR_UNWALKABLE
            if tile.tile_type == 'lever_door':
                idx = tile.pair_id % len(LEVER_DOOR_COLORS) if tile.pair_id is not None else 0
                c_hex = LEVER_DOOR_COLORS[idx]
                fill = blend_colors(c_hex, COLOR_WALKABLE, 0.5) if tile.is_open else c_hex
            elif tile.tile_type == 'pit':
                fill = COLOR_PIT
            elif tile.tile_type == 'gate':
                fill = COLOR_GATE
            elif tile.tile_type != 'unwalkable':
                fill = COLOR_WALKABLE
            
            if map_data.start_tile == (r, c): fill = COLOR_START
            if map_data.next_map_tile == (r, c): fill = COLOR_NEXT_MAP

            canvas.create_rectangle(x0, y0, x1, y1, fill=fill, outline="")

            # --- Draw Walls (Grid Lines) ---
            # We infer walls by checking if neighbors are unwalkable from THIS tile's perspective
            # Note: This is purely visual. The logical check happens in simulation_step.
            
            # Check Up
            if not is_tile_walkable(r - 1, c):
                # Special visual case: if it's a door/gate, don't draw black line over it unless blocked?
                # For simplicity, if neighbor is strictly unwalkable (wall), draw line.
                neighbor_up = map_data.get_tile(r-1, c)
                if not neighbor_up or neighbor_up.tile_type == 'unwalkable':
                    canvas.create_line(x0, y0, x1, y0, fill=COLOR_GRID_LINE, width=2)
            
            # Check Down
            if not is_tile_walkable(r + 1, c):
                neighbor_down = map_data.get_tile(r+1, c)
                if not neighbor_down or neighbor_down.tile_type == 'unwalkable':
                    canvas.create_line(x0, y1, x1, y1, fill=COLOR_GRID_LINE, width=2)

            # Check Left
            if not is_tile_walkable(r, c - 1):
                neighbor_left = map_data.get_tile(r, c-1)
                if not neighbor_left or neighbor_left.tile_type == 'unwalkable':
                    canvas.create_line(x0, y0, x0, y1, fill=COLOR_GRID_LINE, width=2)

            # Check Right
            if not is_tile_walkable(r, c + 1):
                neighbor_right = map_data.get_tile(r, c+1)
                if not neighbor_right or neighbor_right.tile_type == 'unwalkable':
                    canvas.create_line(x1, y0, x1, y1, fill=COLOR_GRID_LINE, width=2)

            # --- Draw Icons/Items ---
            if tile.tile_type == 'gate':
                bar_width = TILE_SIZE / 10
                for i in range(1, 4):
                    bar_x = x0 + i * TILE_SIZE / 4
                    canvas.create_line(bar_x, y0, bar_x, y1, fill=COLOR_GRID_LINE, width=bar_width)

            if tile.icon_type == 'key':
                canvas.create_text(x0 + TILE_SIZE/2, y0 + TILE_SIZE/2, text="🔑", font=("Helvetica", TILE_SIZE//2), fill=COLOR_KEY_TEXT)
            elif tile.icon_type == 'loot':
                canvas.create_text(x0 + TILE_SIZE/2, y0 + TILE_SIZE/2, text="💰", font=("Helvetica", TILE_SIZE//2), fill="gold")

            if tile.tile_type == 'one_way_gate':
                # Draw visual representation of one way gate
                canvas.create_text(x0 + TILE_SIZE/2, y0 + TILE_SIZE/2, text="GATE", font=("Arial", 8), fill="purple")
                if tile.blocked:
                     canvas.create_line(x0, y0, x1, y1, fill="red", width=3) # X to show closed
                     canvas.create_line(x0, y1, x1, y0, fill="red", width=3)

            if tile.tile_type == 'lever':
                idx = tile.pair_id % len(LEVER_DOOR_COLORS) if tile.pair_id is not None else 0
                color = LEVER_DOOR_COLORS[idx]
                r_d = TILE_SIZE / 4
                cx, cy = x0 + TILE_SIZE/2, y0 + TILE_SIZE/2
                canvas.create_oval(cx-r_d, cy-r_d, cx+r_d, cy+r_d, fill=color, outline=COLOR_GRID_LINE, width=2)

            # --- Draw Arrow Tile (Priority) ---
            # We need to detect T-junctions dynamically for display
            neighbors_walkable = []
            for d, nr, nc in [('up', r-1, c), ('down', r+1, c), ('left', r, c-1), ('right', r, c+1)]:
                if is_tile_walkable(nr, nc):
                    neighbors_walkable.append(d)
            
            if tile.arrow_tile and len(neighbors_walkable) == 3:
                # Logic: Entry from side opposite to closed wall
                # Identify closed side
                all_dirs = {'up', 'down', 'left', 'right'}
                closed_set = all_dirs - set(neighbors_walkable)
                if len(closed_set) == 1:
                    closed_side = list(closed_set)[0]
                    # Logic determines rotation based on closed side
                    # Just draw the arrow text for now
                    arrow_char = '↻' if tile.arrow_tile == 'right' else '↺'
                    canvas.create_text(x0 + TILE_SIZE/2, y0 + TILE_SIZE/2, text=arrow_char, font=("Helvetica", TILE_SIZE//2, "bold"), fill="#333333")

    if questy_position:
        qr, qc = questy_position
        cx, cy = qc * TILE_SIZE + TILE_SIZE/2, qr * TILE_SIZE + TILE_SIZE/2
        if questy_facing_direction in questy_images:
            canvas.create_image(cx, cy, image=questy_images[questy_facing_direction])

# --- UI Setup ---
root = tk.Tk()
root.title("Talesworth Adventure Recreation")
root.geometry("800x600")

left_frame = tk.Frame(root, width=150, height=600, bg="#D2B48C")
left_frame.pack(side=tk.LEFT, fill=tk.Y)

tk.Button(left_frame, text="CLEAR TOOLS", command=lambda: print("CLEAR TOOLS clicked")).pack(pady=5, padx=10, fill=tk.X)

loot_btn = tk.Button(left_frame, text=f"$ x {loot_count}", bg="#D2B48C", relief=tk.RIDGE, command=lambda: enter_placement_mode('loot'))
loot_btn.pack(pady=5, padx=10, fill=tk.X)

gate_btn = tk.Button(left_frame, text=f"↑ x {one_way_gate_count}", bg="#D2B48C", relief=tk.RIDGE, command=lambda: enter_placement_mode('one_way_gate'))
gate_btn.pack(pady=5, padx=10, fill=tk.X)

go_btn = tk.Button(left_frame, text="GO!", command=lambda: start_simulation())
go_btn.pack(pady=10, padx=10, fill=tk.X)

reset_btn = tk.Button(left_frame, text="RESET", command=lambda: reset_simulation())
reset_btn.pack(pady=5, padx=10, fill=tk.X)

inventory_frame = tk.Frame(left_frame, bg="#F5F5DC", relief=tk.SUNKEN, height=100)
inventory_frame.pack(pady=10, padx=10, fill=tk.X)
inventory_frame.pack_propagate(False)

gem_frame = tk.Frame(left_frame, bg="#D2B48C", relief=tk.RIDGE)
gem_frame.pack(pady=20, padx=10, fill=tk.X)
tk.Label(gem_frame, text="Gems", bg="#D2B48C").pack()
tk.Label(gem_frame, text="0 of 25", bg="#D2B48C").pack()

speed_frame = tk.Frame(left_frame, bg="#D2B48C")
speed_frame.pack(pady=10, padx=10, fill=tk.X)
tk.Button(speed_frame, text="<<", command=lambda: change_speed(-0.5)).pack(side=tk.LEFT)
tk.Button(speed_frame, text="<", command=lambda: change_speed(-0.1)).pack(side=tk.LEFT)
tk.Button(speed_frame, text=">", command=lambda: change_speed(0.1)).pack(side=tk.LEFT)
tk.Button(speed_frame, text=">>", command=lambda: change_speed(0.5)).pack(side=tk.LEFT)

tk.Button(left_frame, text="MAP", command=lambda: print("MAP clicked")).pack(pady=5, padx=10, fill=tk.X)

game_canvas = tk.Canvas(root, width=650, height=600, bg="#ADD8E6")
game_canvas.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)
game_canvas.bind("<Button-1>", place_item)

def simulation_step():
    """
    Executes a single step.
    Determines movement by checking neighbors via is_tile_walkable.
    """
    global simulation_running, questy_pos, questy_entry_direction, questy_facing_direction

    if not simulation_running or not current_map or not questy_pos:
        return

    r, c = questy_pos
    current_tile = current_map.get_tile(r, c)

    # 1. Identify valid neighbors
    neighbors = {
        'up': (r - 1, c),
        'down': (r + 1, c),
        'left': (r, c - 1),
        'right': (r, c + 1)
    }
    
    valid_exits = []
    for d, (nr, nc) in neighbors.items():
        if is_tile_walkable(nr, nc):
            valid_exits.append(d)

    # 2. Determine Move Logic
    exit_direction = None
    
    if len(valid_exits) == 0:
        # Stuck?
        print("Questy is stuck!")
        reset_simulation()
        return
    elif len(valid_exits) == 1:
        # Dead end or start: must take the only way out
        exit_direction = valid_exits[0]
    else:
        # More than 1 exit. Filter out the way we came from (unless it's the only way, handled above)
        opposite_map = {'up': 'down', 'down': 'up', 'left': 'right', 'right': 'left'}
        arrival_from = opposite_map.get(questy_entry_direction) if questy_entry_direction else None
        
        candidates = [d for d in valid_exits if d != questy_entry_direction] 
        # Note: questy_entry_direction is where we entered the TILE from.
        # e.g. move UP -> enter 'down' side of next tile. 
        # Actually logic is simpler: We want to avoid REVERSING direction.
        # If I moved UP (facing UP), I entered the current tile from the DOWN side.
        # I want to avoid going DOWN.
        
        # Correction: questy_entry_direction variable usually stores the side of the *current tile* that was entered.
        # e.g. if I moved 'up' from (1,1) to (0,1), I entered (0,1) from 'down'.
        # So I should avoid 'down'.
        
        if questy_entry_direction in valid_exits and len(candidates) > 0:
            # We have options other than going back.
            pass
        else:
            # Dead end behavior handled by len=1 check usually, but if we are in a corridor, candidates will have 1 entry.
            pass

        if len(candidates) == 1:
            exit_direction = candidates[0]
        elif len(candidates) > 1:
            # Junction behavior (T-Junction or Crossroads)
            # Apply Priority (Arrow Tile) logic
            
            # AS Logic: "If the tile has exactly 3 sides open" (meaning 3 valid neighbors in our context including back)
            # AND "if arriving from the side opposite of the only closed side".
            
            # Find the closed side
            all_dirs = ['up', 'right', 'down', 'left']
            closed_sides = [d for d in all_dirs if d not in valid_exits]
            
            # T-Junction check
            if len(valid_exits) == 3 and len(closed_sides) == 1:
                closed_side = closed_sides[0]
                
                # Check arrival condition: "arriving from side opposite of closed side"
                # opposite of closed side == where we entered from.
                if questy_entry_direction == opposite_map[closed_side]:
                    # Apply Rotation
                    entry_index = all_dirs.index(questy_entry_direction)
                    
                    if current_tile.arrow_tile == 'right': # Turn counter-clockwise relative to entry (AS Logic is slightly weird naming)
                        # Actually AS: R: "arrowTile" is right (next side counter-clockwise relative to entry? No, usually Right means clockwise)
                        # Let's trust the logic from previous python file or standard maze rules.
                        # Rule: R means turn Right relative to facing.
                        # Facing is opposite of entry direction.
                        # If I enter from 'down' (Facing Up). Right is 'right'. 
                        # all_dirs clockwise: up, right, down, left.
                        # entry(down) index 2. opposite(up) index 0. Right is index 1.
                        
                        # Let's simplify: 
                        # Right Priority: Try Right, then Left, then Straight? 
                        # AS Logic says: "arrowTile info... is 'right' (next side counter-clockwise) or 'left' (next side clockwise)"
                        # Wait, AS `dirArrow1MC` logic
                        # Let's stick to the README logic provided:
                        # R: "arrowTile" is right
                        # L: "arrowTile" is left
                        
                        # If we assume standard relativity:
                        # Scan sides clockwise starting from entry
                        
                        # Let's use the candidates list.
                        # If entering from 'down' (Facing Up): Candidates are Left, Up, Right.
                        # If closed is Left. Candidates Up, Right.
                        # If Arrow is Right -> Go Right.
                        
                        pass # Need explicit logic here
                        
                        # Robust approach: 
                        # Determine indices in [up, right, down, left]
                        # We are at `entry_index`.
                        # Neighbors are at indices.
                        
                        # Let's search candidates in specific order based on Arrow.
                        # If R: Search Clockwise from Facing.
                        # If L: Search Counter-Clockwise from Facing.
                        facing_idx = all_dirs.index(opposite_map[questy_entry_direction])
                        
                        search_order = []
                        if current_tile.arrow_tile == 'right':
                            # Clockwise: (facing+1), (facing+2), (facing+3)
                            search_order = [(facing_idx + 1)%4, (facing_idx + 2)%4, (facing_idx + 3)%4]
                        elif current_tile.arrow_tile == 'left':
                            # Counter-Clockwise: (facing-1), (facing-2)...
                            search_order = [(facing_idx - 1)%4, (facing_idx - 2)%4, (facing_idx - 3)%4]
                        
                        for idx in search_order:
                            d = all_dirs[idx]
                            if d in candidates:
                                exit_direction = d
                                break
                    else:
                        # No arrow tile or alignment mismatch? Just go straight/first avail.
                        # Logic for 4-way or unprioritized T: Straight is preferred?
                        # AS 4-way logic -> Straight.
                        exit_direction = opposite_map[questy_entry_direction]
                        if exit_direction not in candidates:
                            exit_direction = candidates[0] # Fallback
                else:
                    # Entered from side not opposite to wall (turning into T-bone)
                    # Use standard logic (Straight if possible, else turn)
                    ideal = opposite_map[questy_entry_direction]
                    if ideal in candidates:
                        exit_direction = ideal
                    else:
                        exit_direction = candidates[0]
            else:
                # 4-way or other: Go Straight (Opposite of entry)
                ideal = opposite_map[questy_entry_direction]
                if ideal in candidates:
                    exit_direction = ideal
                else:
                    exit_direction = candidates[0]

    # 3. Execution
    if not exit_direction:
        print("Questy trapped!")
        reset_simulation()
        return

    questy_facing_direction = exit_direction
    
    # Check Next Map
    if questy_pos == current_map.next_map_tile:
        print("Questy reached the next map!")
        root.after(1000, reset_simulation)
        return

    # Update Coords
    nr, nc = questy_pos
    if exit_direction == 'up': nr -= 1; questy_entry_direction = 'down'
    elif exit_direction == 'down': nr += 1; questy_entry_direction = 'up'
    elif exit_direction == 'left': nc -= 1; questy_entry_direction = 'right'
    elif exit_direction == 'right': nc += 1; questy_entry_direction = 'left'
    
    questy_pos = (nr, nc)
    
    # Redraw
    draw_map(current_map, game_canvas, questy_pos)
    
    # Check Logic on new tile
    if check_current_tile_interactions():
        return # Stop if died or won inside check

    root.after(int(1000 / play_speed), simulation_step)

def check_current_tile_interactions() -> bool:
    """
    Handle item pickups, death, switches.
    """
    global questy_pos
    if not questy_pos or not current_map: return True
    r, c = questy_pos
    tile = current_map.get_tile(r, c)
    if not tile: return True

    if tile.tile_type == 'pit':
        print("Fell in pit!")
        root.after(500, reset_simulation)
        return True
    
    if tile.icon_type == 'key':
        print("Got Key!")
        tile.icon_type = None
        inventory.append('key')
        refresh_inventory()
    
    if tile.icon_type == 'loot':
        print("Got Loot!")
        tile.icon_type = None
        # Questy logic usually consumes loot and might repath, but simpler here just to pick up.
    
    if tile.tile_type == 'lever' and tile.pair_id is not None:
        door_pos = current_map.lever_doors.get(tile.pair_id)
        if door_pos:
            dt = current_map.get_tile(*door_pos)
            dt.is_open = not dt.is_open
            print(f"Lever {tile.pair_id} toggled door.")
            # No need to update neighbors anymore, simulation checks state dynamically.

    if tile.tile_type == 'one_way_gate':
        # AS Logic: gate closes AFTER Questy passes? 
        # Usually it closes when he steps OFF it, or ON it?
        # TriggerOneWayGate sets blocked=true.
        # It seems to happen when he enters? Or leaves?
        # Let's assume he enters it, and it locks behind him (blocked=True).
        # Since he is currently ON it, blocked=True doesn't stop him being ON it,
        # but prevents re-entry.
        if not tile.blocked:
            tile.blocked = True
            print("One way gate closed.")

    return False

def start_simulation():
    global simulation_running
    if simulation_running or not current_map: return
    simulation_running = True
    go_btn.config(state=tk.DISABLED)
    simulation_step()

def reset_simulation():
    global simulation_running, questy_pos, questy_entry_direction, questy_facing_direction
    if not current_map: return
    simulation_running = False
    questy_pos = current_map.start_tile
    
    # infer facing
    st = current_map.get_tile(*questy_pos)
    # Check neighbors to see where we can face
    # default to right
    questy_facing_direction = 'right'
    # reset logic
    inventory.clear()
    refresh_inventory()
    
    if current_map.key_tile:
        current_map.get_tile(*current_map.key_tile).icon_type = 'key'
    
    for dp in current_map.lever_doors.values():
        current_map.get_tile(*dp).is_open = False
    
    # Reset gates
    for r in range(current_map.rows):
        for c in range(current_map.cols):
            t = current_map.get_tile(r, c)
            if t.tile_type == 'one_way_gate':
                t.blocked = False
                # If it was placed by user, we might want to remove it? 
                # For now assume static map or user reset handles removal explicitly.

    go_btn.config(state=tk.NORMAL)
    draw_map(current_map, game_canvas, questy_pos)

def main():
    global current_map, questy_pos
    load_questy_images()
    if len(sys.argv) > 1:
        try:
            current_map = load_level_from_file(sys.argv[1])
        except Exception as e:
            print(e)
            current_map = load_default_level()
    else:
        current_map = load_default_level()
    
    reset_simulation()
    root.mainloop()

if __name__ == "__main__":
    main()