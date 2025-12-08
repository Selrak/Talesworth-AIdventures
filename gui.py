import tkinter as tk
import sys
from engine import GameEngine, GameState
from level import load_default_level, load_level_from_file

try:
    from PIL import Image, ImageTk, ImageOps
except ImportError:
    print("Pillow library not found. Please install it using: pip install Pillow")
    sys.exit(1)

# --- Configuration ---
TILE_SIZE = 50 
COLOR_WALKABLE = "#F5F5DC"   
COLOR_UNWALKABLE = "#4B3621"  
COLOR_PIT = "#202020"         
COLOR_START = "#7CFC00"       
COLOR_NEXT_MAP = "#DAA520"    
COLOR_GATE = "#A9A9A9"        
COLOR_KEY_TEXT = "#FFD700"    
COLOR_GRID_LINE = "#000000"   
LEVER_DOOR_COLORS = ["#FF00FF", "#00FFFF", "#FFFF00", "#0000FF", "#FF0000", "#00FF00"]
ICON_DISPLAY_MAP = {'key': '🔑'}

class GameGUI:
    def __init__(self, root, map_file=None, verbose=False):
        self.root = root
        self.root.title("Talesworth Adventure (Python Engine)")
        self.root.geometry("900x650")

        # Initialize Engine
        if map_file:
            try:
                map_data = load_level_from_file(map_file, verbose=verbose)
            except Exception as e:
                print(f"Error loading level '{map_file}': {e}")
                print("Loading default level instead.")
                map_data = load_default_level()
        else:
            map_data = load_default_level()

        self.engine = GameEngine(map_data, verbose=verbose)
        self.play_speed = 10.0
        self.placement_mode = None
        
        # Changed: Generic images dictionary to hold Questy and Loot assets
        self.images = {}
        # Changed: ID for the floating mouse cursor on the canvas
        self.mouse_icon_id = None 
        # New: ID for the erase cross icon
        self.erase_icon_id = None
        
        self._load_assets()
        self._setup_ui()
        self._refresh_gui_state()
        self.draw_map()

    def _load_assets(self):
        # Load Questy Images
        try:
            base_image = Image.open("graphics/Questy.png")
            base_image.thumbnail((TILE_SIZE - 4, TILE_SIZE - 4), Image.Resampling.LANCZOS)
            self.images['left'] = ImageTk.PhotoImage(base_image)
            self.images['right'] = ImageTk.PhotoImage(base_image.transpose(Image.FLIP_LEFT_RIGHT))
            self.images['up'] = ImageTk.PhotoImage(base_image.rotate(-90, expand=True))
            self.images['down'] = ImageTk.PhotoImage(base_image.rotate(90, expand=True))
        except FileNotFoundError:
            if self.engine.verbose: print("GUI : Warning: graphics/Questy.png not found. Using placeholders.")

        # Changed: Load Loot Bag + Red Tinted Version for invalid placement
        try:
            # Using 421_loot.png as requested
            loot_img = Image.open("graphics/421_loot.png") 
            loot_img.thumbnail((TILE_SIZE, TILE_SIZE), Image.Resampling.LANCZOS)
            self.images['loot_valid'] = ImageTk.PhotoImage(loot_img)
            
            # Create Red Version manually by manipulating channels
            if loot_img.mode != 'RGBA':
                loot_img = loot_img.convert('RGBA')
            r, g, b, a = loot_img.split()
            # Enhance Red, suppress Green/Blue to create a red tint
            r = r.point(lambda i: i * 1.5) 
            g = g.point(lambda i: i * 0.2)
            b = b.point(lambda i: i * 0.2)
            loot_red = Image.merge('RGBA', (r, g, b, a))
            self.images['loot_invalid'] = ImageTk.PhotoImage(loot_red)
            
        except FileNotFoundError:
            if self.engine.verbose: print("GUI : Warning: graphics/421_loot.png not found. Loot cursor will be missing.")

        # Changed: Load and compose One-Way Gate images
        try:
            bar_img = Image.open("graphics/owg_bars.png").convert("RGBA")
            bar_img = bar_img.resize((TILE_SIZE, TILE_SIZE), Image.Resampling.LANCZOS)

            # --- Create composite images ---
            def create_gate_composite(opacity_multiplier):
                gate_base = Image.new("RGBA", (TILE_SIZE, TILE_SIZE), (0,0,0,0))
                for i in range(4):
                    rotated_bar = bar_img.rotate(i * 90)
                    
                    # Adjust alpha channel
                    r, g, b, a = rotated_bar.split()
                    a = a.point(lambda p: int(p * opacity_multiplier))
                    
                    gate_base.paste(Image.merge("RGBA", (r,g,b,a)), (0,0), mask=a)
                return gate_base

            # Placed/Valid cursor (50% transparent)
            gate_placed_img = create_gate_composite(0.5)
            self.images['owg_placed'] = ImageTk.PhotoImage(gate_placed_img)

            # Blocked/Opaque version (100% opaque)
            gate_blocked_img = create_gate_composite(1.0)
            self.images['owg_blocked'] = ImageTk.PhotoImage(gate_blocked_img)

            # Invalid cursor (red tint of the OPAQUE version for visibility)
            r, g, b, a = gate_blocked_img.split()
            r, g, b = r.point(lambda i: i * 1.5), g.point(lambda i: i * 0.2), b.point(lambda i: i * 0.2)
            self.images['owg_invalid'] = ImageTk.PhotoImage(Image.merge('RGBA', (r,g,b,a)))
        except FileNotFoundError:
            if self.engine.verbose: print("GUI : Warning: graphics/owg_bars.png not found. OWG will be text.")

        # Load Pit Image
        try:
            pit_img = Image.open("graphics/pit.png")
            pit_img = pit_img.resize((TILE_SIZE, TILE_SIZE), Image.Resampling.LANCZOS)
            self.images['pit'] = ImageTk.PhotoImage(pit_img)
        except FileNotFoundError:
            if self.engine.verbose: print("GUI : Warning: graphics/pit.png not found. Pits will be drawn as solid color.")

    def _setup_ui(self):
        # Left Sidebar
        self.left_frame = tk.Frame(self.root, width=150, height=650, bg="#D2B48C")
        self.left_frame.pack(side=tk.LEFT, fill=tk.Y)

        tk.Button(self.left_frame, text="CLEAR TOOLS", command=self.clear_tools).pack(pady=5, padx=10, fill=tk.X)

        self.loot_btn = tk.Button(self.left_frame, text=f"$ x {self.engine.available_loot}", 
                                  bg="#D2B48C", relief=tk.RIDGE, 
                                  command=lambda: self.set_placement_mode('loot'))
        self.loot_btn.pack(pady=5, padx=10, fill=tk.X)

        self.gate_btn = tk.Button(self.left_frame, text=f"↑ x {self.engine.available_gates}", 
                                  bg="#D2B48C", relief=tk.RIDGE, 
                                  command=lambda: self.set_placement_mode('one_way_gate'))
        self.gate_btn.pack(pady=5, padx=10, fill=tk.X)

        self.go_btn = tk.Button(self.left_frame, text="GO!", command=self.start_game)
        self.go_btn.pack(pady=10, padx=10, fill=tk.X)

        self.reset_btn = tk.Button(self.left_frame, text="RESET", command=self.reset_game)
        self.reset_btn.pack(pady=5, padx=10, fill=tk.X)

        # Inventory Display
        self.inventory_frame = tk.Frame(self.left_frame, bg="#F5F5DC", relief=tk.SUNKEN, height=100)
        self.inventory_frame.pack(pady=10, padx=10, fill=tk.X)
        self.inventory_frame.pack_propagate(False)
        self.inv_label = tk.Label(self.inventory_frame, text="", bg="#F5F5DC", fg="#888888", font=("Helvetica", 16))
        self.inv_label.pack(pady=5)

        # Speed Controls
        self.speed_frame = tk.Frame(self.left_frame, bg="#D2B48C")
        self.speed_frame.pack(pady=10, padx=10, fill=tk.X)
        tk.Button(self.speed_frame, text="<<", command=lambda: self.change_speed(-0.5)).pack(side=tk.LEFT)
        tk.Button(self.speed_frame, text=">>", command=lambda: self.change_speed(0.5)).pack(side=tk.LEFT)

        # Status Bar
        self.status_label = tk.Label(self.left_frame, text=self.engine.status_message, bg="#D2B48C", font=("Arial", 10, "bold"))
        self.status_label.pack(side=tk.BOTTOM, pady=20)

        # Main Canvas
        self.canvas = tk.Canvas(self.root, width=700, height=650, bg="#ADD8E6")
        self.canvas.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)
        self.canvas.bind("<Button-1>", self.on_canvas_click)
        # Changed: Added Motion binding to track mouse for floating cursor
        self.canvas.bind("<Motion>", self.on_mouse_move)
        # New: Add Leave binding to hide cursor when mouse exits canvas
        self.canvas.bind("<Leave>", self.on_mouse_leave)

    # --- Interaction Methods ---

    def set_placement_mode(self, mode):
        self.placement_mode = mode
        
        # Changed: Hide system cursor if we are drawing our own image cursor
        if (mode == 'loot' and 'loot_valid' in self.images) or \
           (mode == 'one_way_gate' and 'owg_placed' in self.images):
            self.canvas.config(cursor='none')
            # Initialize floating icon if not exists
            if not self.mouse_icon_id:
                img = self.images['loot_valid'] if mode == 'loot' else self.images['owg_placed']
                self.mouse_icon_id = self.canvas.create_image(-100, -100, image=img, anchor=tk.CENTER)
        else:
            self.canvas.config(cursor='')
            
            # Remove floating icon
            if self.mouse_icon_id:
                self.canvas.delete(self.mouse_icon_id)
                self.mouse_icon_id = None

    def on_mouse_move(self, event):
        # Changed: Handle floating cursor position and tinting
        col = event.x // TILE_SIZE
        row = event.y // TILE_SIZE

        # --- New: Erase Logic ---
        # Check if the mouse is over a user-placed item.
        is_over_placed_item = (row, col) in self.engine.placed_items

        if is_over_placed_item:
            # Show default cursor and hide placement tool
            self.canvas.config(cursor='')
            if self.mouse_icon_id: self.canvas.itemconfig(self.mouse_icon_id, state='hidden')
            
            # Draw the erase 'X'
            self.draw_erase_indicator(row, col)
            return # Skip the rest of the placement logic
        else:
            # Hide erase 'X' and restore placement tool visibility if needed
            if self.erase_icon_id: self.canvas.delete(*self.erase_icon_id); self.erase_icon_id = None
            if self.mouse_icon_id: self.canvas.itemconfig(self.mouse_icon_id, state='normal')

        if self.mouse_icon_id and self.placement_mode in ('loot', 'one_way_gate'):
            # Update position
            self.canvas.coords(self.mouse_icon_id, event.x, event.y)
            
            # Always raise the icon to ensure it's on top of map elements
            self.canvas.tag_raise(self.mouse_icon_id)

            # Check validity for Color Tinting
            col = event.x // TILE_SIZE
            row = event.y // TILE_SIZE
            
            is_valid = False
            valid_img_key, invalid_img_key = None, None

            if self.placement_mode == 'loot':
                # For now, check_loot_validity is the only one. We can add one for gates if needed.
                is_valid = self.engine.check_loot_validity(row, col)
                valid_img_key, invalid_img_key = 'loot_valid', 'loot_invalid'
            elif self.placement_mode == 'one_way_gate':
                # OWG uses the same placement restrictions as loot, so we can reuse the check.
                is_valid = self.engine.check_loot_validity(row, col)
                valid_img_key, invalid_img_key = 'owg_placed', 'owg_invalid'

            # Swap Image based on validity
            img_to_use = self.images.get(valid_img_key) if is_valid else self.images.get(invalid_img_key)
            if img_to_use:
                self.canvas.itemconfig(self.mouse_icon_id, image=img_to_use)

    def on_mouse_leave(self, event):
        """Hides the floating placement icon and erase indicator when the mouse leaves the canvas."""
        # Hide placement tool
        if self.mouse_icon_id:
            self.canvas.itemconfig(self.mouse_icon_id, state='hidden')
        
        # Hide erase indicator
        if self.erase_icon_id:
            self.canvas.delete(*self.erase_icon_id)
            self.erase_icon_id = None

    def on_canvas_click(self, event):
        grid_x = event.x // TILE_SIZE
        grid_y = event.y // TILE_SIZE
        
        success = False

        # --- New: Erase Action ---
        # If the click is on a tile with a user-placed item, remove it.
        if (grid_y, grid_x) in self.engine.placed_items:
            success = self.engine.remove_placed_item(grid_y, grid_x)
            if success:
                self._refresh_gui_state()
                self.draw_map()
                # Manually trigger a mouse move to update visuals under cursor
                self.on_mouse_move(event)
            return

        if not self.placement_mode: return
        
        # Changed: Use specific request method for loot
        if self.placement_mode == 'loot':
            success = self.engine.request_loot_placement(grid_y, grid_x)
        # Fallback for gates (using old generic place_item or specific if added)
        elif self.placement_mode == 'one_way_gate':
            success = self.engine.place_gate(grid_y, grid_x)

        if success:
            self._refresh_gui_state()
            self.draw_map()
            
            # Auto-clear mode if run out of items
            if (self.placement_mode == 'loot' and self.engine.available_loot == 0) or \
               (self.placement_mode == 'one_way_gate' and self.engine.available_gates == 0):
                self.set_placement_mode(None)
                self.canvas.config(cursor='')

    def clear_tools(self):
        self.engine.clear_placements()
        self._refresh_gui_state()
        self.draw_map()

    def start_game(self):
        self.engine.start_simulation()
        self.set_placement_mode(None) # Ensure cursor is cleared on start
        self._refresh_gui_state()
        self.game_loop()

    def reset_game(self):
        self.engine.stop_simulation()
        self._refresh_gui_state()
        self.draw_map()

    def change_speed(self, delta):
        self.play_speed = max(0.5, min(20.0, self.play_speed + delta))

    def _refresh_gui_state(self):
        self.loot_btn.config(text=f"$ x {self.engine.available_loot}")
        self.gate_btn.config(text=f"↑ x {self.engine.available_gates}")
        self.go_btn.config(state=tk.DISABLED if self.engine.state == GameState.RUNNING else tk.NORMAL)
        
        # Inventory
        inv = self.engine.inventory
        txt = " ".join([ICON_DISPLAY_MAP.get(i, i) for i in inv]) if inv else ""
        fg = COLOR_KEY_TEXT if inv else "#888888"
        self.inv_label.config(text=txt, fg=fg)
        
        self.status_label.config(text=self.engine.status_message)

    def game_loop(self):
        if self.engine.state == GameState.RUNNING:
            self.engine.tick()
            self._refresh_gui_state()
            self.draw_map()
            
            if self.engine.state == GameState.RUNNING:
                self.root.after(int(1000 / self.play_speed), self.game_loop)
            else:
                # Simulation finished (Won/Lost)
                self._refresh_gui_state()
                # As requested, reset the game automatically after 1 second
                self.root.after(1000, self.reset_game)

    # --- Rendering ---

    def blend_colors(self, hex1, hex2, alpha=0.5):
        """Blends two hex colors. hex1 is foreground, hex2 is background."""
        hex1 = hex1.lstrip('#')
        hex2 = hex2.lstrip('#')

        r1, g1, b1 = int(hex1[0:2], 16), int(hex1[2:4], 16), int(hex1[4:6], 16)
        r2, g2, b2 = int(hex2[0:2], 16), int(hex2[2:4], 16), int(hex2[4:6], 16)

        r = int(r1 * alpha + r2 * (1 - alpha))
        g = int(g1 * alpha + g2 * (1 - alpha))
        b = int(b1 * alpha + b2 * (1 - alpha))

        return f'#{r:02x}{g:02x}{b:02x}'

    def draw_map(self):
        self.canvas.delete("all")
        
        # Changed: Reset the mouse icon ID since "all" was deleted.
        self.mouse_icon_id = None
        # New: Reset erase icon ID
        self.erase_icon_id = None

        # Changed: Re-create the floating cursor after clear if in a placement mode
        if self.placement_mode and not self.mouse_icon_id:
            img_key = None
            if self.placement_mode == 'loot': img_key = 'loot_valid'
            elif self.placement_mode == 'one_way_gate': img_key = 'owg_placed'
            if img_key and img_key in self.images:
                self.mouse_icon_id = self.canvas.create_image(-100, -100, image=self.images[img_key], anchor=tk.CENTER)

        map_data = self.engine.map_data
        if not map_data: return

        width = map_data.cols * TILE_SIZE
        height = map_data.rows * TILE_SIZE
        self.canvas.config(scrollregion=(0, 0, width, height))

        for r in range(map_data.rows):
            for c in range(map_data.cols):
                tile = map_data.get_tile(r, c)
                x0, y0 = c * TILE_SIZE, r * TILE_SIZE
                x1, y1 = x0 + TILE_SIZE, y0 + TILE_SIZE

                # Base Fill
                fill = COLOR_UNWALKABLE
                if tile.tile_type == 'lever_door':
                    idx = tile.pair_id % len(LEVER_DOOR_COLORS) if tile.pair_id is not None else 0
                    door_color = LEVER_DOOR_COLORS[idx]
                    fill = door_color
                    if tile.is_open:
                        fill = self.blend_colors(door_color, COLOR_WALKABLE, 0.4) 
                elif tile.tile_type == 'gate': fill = COLOR_GATE
                elif tile.tile_type != 'unwalkable': fill = COLOR_WALKABLE
                
                if map_data.start_tile == (r, c): fill = COLOR_START
                if map_data.next_map_tile == (r, c): fill = COLOR_NEXT_MAP

                # Special case for pit: use image if available, otherwise fallback color
                if tile.tile_type == 'pit':
                    if 'pit' in self.images: fill = None # Don't draw color if we have an image
                    else: fill = COLOR_PIT

                self.canvas.create_rectangle(x0, y0, x1, y1, fill=fill, outline="")

                # Grid Lines / Walls (Visual check only)
                def is_wall(nr, nc):
                    nt = map_data.get_tile(nr, nc)
                    return not nt or nt.tile_type == 'unwalkable'

                if is_wall(r-1, c): self.canvas.create_line(x0, y0, x1, y0, fill=COLOR_GRID_LINE, width=2)
                if is_wall(r+1, c): self.canvas.create_line(x0, y1, x1, y1, fill=COLOR_GRID_LINE, width=2)
                if is_wall(r, c-1): self.canvas.create_line(x0, y0, x0, y1, fill=COLOR_GRID_LINE, width=2)
                if is_wall(r, c+1): self.canvas.create_line(x1, y0, x1, y1, fill=COLOR_GRID_LINE, width=2)

                # Objects
                cx, cy = x0 + TILE_SIZE/2, y0 + TILE_SIZE/2
                
                if tile.tile_type == 'pit' and 'pit' in self.images:
                    self.canvas.create_image(cx, cy, image=self.images['pit'])

                if tile.tile_type == 'gate':
                    for i in range(1, 4):
                        bx = x0 + i * TILE_SIZE/4
                        self.canvas.create_line(bx, y0, bx, y1, fill="black", width=2)

                if tile.icon_type == 'key':
                    self.canvas.create_text(cx, cy, text="🔑", font=("Helvetica", TILE_SIZE//2))
                elif tile.icon_type == 'loot':
                    # Changed: Use the loaded loot image if available, otherwise fallback to text
                    if 'loot_valid' in self.images:
                        self.canvas.create_image(cx, cy, image=self.images['loot_valid'])
                    else:
                        self.canvas.create_text(cx, cy, text="💰", font=("Helvetica", TILE_SIZE//2), fill="gold")

                if tile.tile_type == 'one_way_gate':
                    # Changed: Use OWG images if available
                    if 'owg_placed' in self.images and 'owg_blocked' in self.images:
                        img_key = 'owg_blocked' if tile.blocked else 'owg_placed'
                        self.canvas.create_image(cx, cy, image=self.images[img_key])
                    else: # Fallback to text
                        self.canvas.create_text(cx, cy, text="GATE", font=("Arial", 8), fill="purple")
                        if tile.blocked: self.canvas.create_line(x0, y0, x1, y1, fill="red", width=3)
                if tile.tile_type == 'lever':
                    idx = tile.pair_id % len(LEVER_DOOR_COLORS) if tile.pair_id is not None else 0
                    self.canvas.create_oval(cx-10, cy-10, cx+10, cy+10, fill=LEVER_DOOR_COLORS[idx], outline="black", width=2)

                # Arrows (Priority)
                if tile.arrow_tile:
                    char = '↻' if tile.arrow_tile == 'right' else '↺'
                    self.canvas.create_text(cx, cy, text=char, font=("Helvetica", TILE_SIZE//2, "bold"), fill="#333333")

        # Draw Questy
        if self.engine.questy_pos:
            qr, qc = self.engine.questy_pos
            qx, qy = qc * TILE_SIZE + TILE_SIZE/2, qr * TILE_SIZE + TILE_SIZE/2
            facing = self.engine.questy_facing_direction
            if facing in self.images:
                self.canvas.create_image(qx, qy, image=self.images[facing])
            else:
                self.canvas.create_oval(qx-15, qy-15, qx+15, qy+15, fill="blue")
        
    def draw_erase_indicator(self, row, col):
        """Draws a red 'X' over the specified tile."""
        if self.erase_icon_id:
            self.canvas.delete(*self.erase_icon_id)

        x0, y0 = col * TILE_SIZE, row * TILE_SIZE
        
        # The cross expands to 66% of the tile diagonal.
        # A corner is at (x0, y0), opposite is (x0+TS, y0+TS).
        # We inset the start/end points by (1 - 0.66) / 2 = 17% of the TILE_SIZE.
        inset = TILE_SIZE * 0.17
        
        l1 = self.canvas.create_line(x0 + inset, y0 + inset, x0 + TILE_SIZE - inset, y0 + TILE_SIZE - inset, fill="red", width=4)
        l2 = self.canvas.create_line(x0 + inset, y0 + TILE_SIZE - inset, x0 + TILE_SIZE - inset, y0 + inset, fill="red", width=4)
        self.erase_icon_id = (l1, l2)

if __name__ == "__main__":
    root = tk.Tk()

    # Basic argument parsing
    verbose = "--verbose" in sys.argv
    
    # Find the map file argument, ignoring the --verbose flag
    args = [arg for arg in sys.argv[1:] if arg != "--verbose"]
    map_file = args[0] if args else None

    app = GameGUI(root, map_file=map_file, verbose=verbose)
    root.mainloop()