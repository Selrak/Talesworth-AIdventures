import tkinter as tk
import sys
from engine import GameEngine, GameState
from level import load_default_level, load_level_from_file

try:
    from PIL import Image, ImageTk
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
                map_data = load_level_from_file(map_file)
            except Exception as e:
                print(f"Error loading level: {e}")
                map_data = load_default_level()
        else:
            map_data = load_default_level()

        self.engine = GameEngine(map_data, verbose=verbose)
        self.play_speed = 10.0
        self.placement_mode = None
        self.questy_images = {}
        
        self._load_assets()
        self._setup_ui()
        self._refresh_gui_state()
        self.draw_map()

    def _load_assets(self):
        try:
            base_image = Image.open("Questy.png")
            base_image.thumbnail((TILE_SIZE - 4, TILE_SIZE - 4), Image.Resampling.LANCZOS)
            self.questy_images['left'] = ImageTk.PhotoImage(base_image)
            self.questy_images['right'] = ImageTk.PhotoImage(base_image.transpose(Image.FLIP_LEFT_RIGHT))
            self.questy_images['up'] = ImageTk.PhotoImage(base_image.rotate(-90, expand=True))
            self.questy_images['down'] = ImageTk.PhotoImage(base_image.rotate(90, expand=True))
        except FileNotFoundError:
            print("Warning: Questy.png not found. Using placeholders.")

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

    # --- Interaction Methods ---

    def set_placement_mode(self, mode):
        self.placement_mode = mode
        cursor = 'crosshair' if mode == 'loot' else 'arrow' if mode == 'one_way_gate' else ''
        self.canvas.config(cursor=cursor)

    def on_canvas_click(self, event):
        if not self.placement_mode: return
        
        grid_x = event.x // TILE_SIZE
        grid_y = event.y // TILE_SIZE
        
        success = self.engine.place_item(grid_y, grid_x, self.placement_mode)
        if success:
            self._refresh_gui_state()
            self.draw_map()
            
            # Auto-clear mode if run out of items
            if (self.placement_mode == 'loot' and self.engine.available_loot == 0) or \
               (self.placement_mode == 'one_way_gate' and self.engine.available_gates == 0):
                self.placement_mode = None
                self.canvas.config(cursor='')

    def clear_tools(self):
        self.engine.clear_placements()
        self._refresh_gui_state()
        self.draw_map()

    def start_game(self):
        self.engine.start_simulation()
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
                elif tile.tile_type == 'pit': fill = COLOR_PIT
                elif tile.tile_type == 'gate': fill = COLOR_GATE
                elif tile.tile_type != 'unwalkable': fill = COLOR_WALKABLE
                
                if map_data.start_tile == (r, c): fill = COLOR_START
                if map_data.next_map_tile == (r, c): fill = COLOR_NEXT_MAP

                self.canvas.create_rectangle(x0, y0, x1, y1, fill=fill, outline="")

                # Grid Lines / Walls (Visual check only)
                # Helper to check wall existence purely for drawing lines
                def is_wall(nr, nc):
                    nt = map_data.get_tile(nr, nc)
                    return not nt or nt.tile_type == 'unwalkable'

                if is_wall(r-1, c): self.canvas.create_line(x0, y0, x1, y0, fill=COLOR_GRID_LINE, width=2)
                if is_wall(r+1, c): self.canvas.create_line(x0, y1, x1, y1, fill=COLOR_GRID_LINE, width=2)
                if is_wall(r, c-1): self.canvas.create_line(x0, y0, x0, y1, fill=COLOR_GRID_LINE, width=2)
                if is_wall(r, c+1): self.canvas.create_line(x1, y0, x1, y1, fill=COLOR_GRID_LINE, width=2)

                # Objects
                cx, cy = x0 + TILE_SIZE/2, y0 + TILE_SIZE/2
                
                if tile.tile_type == 'gate':
                    for i in range(1, 4):
                        bx = x0 + i * TILE_SIZE/4
                        self.canvas.create_line(bx, y0, bx, y1, fill="black", width=2)

                if tile.icon_type == 'key':
                    self.canvas.create_text(cx, cy, text="🔑", font=("Helvetica", TILE_SIZE//2))
                elif tile.icon_type == 'loot':
                    self.canvas.create_text(cx, cy, text="💰", font=("Helvetica", TILE_SIZE//2), fill="gold")

                if tile.tile_type == 'one_way_gate':
                    self.canvas.create_text(cx, cy, text="GATE", font=("Arial", 8), fill="purple")
                    if tile.blocked:
                        self.canvas.create_line(x0, y0, x1, y1, fill="red", width=3)
                        self.canvas.create_line(x0, y1, x1, y0, fill="red", width=3)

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
            if facing in self.questy_images:
                self.canvas.create_image(qx, qy, image=self.questy_images[facing])
            else:
                self.canvas.create_oval(qx-15, qy-15, qx+15, qy+15, fill="blue")

if __name__ == "__main__":
    root = tk.Tk()

    # Basic argument parsing
    verbose = "--verbose" in sys.argv
    
    # Find the map file argument, ignoring the --verbose flag
    args = [arg for arg in sys.argv[1:] if arg != "--verbose"]
    map_file = args[0] if args else None

    app = GameGUI(root, map_file=map_file, verbose=verbose)
    root.mainloop()