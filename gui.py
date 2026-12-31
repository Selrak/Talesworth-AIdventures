import tkinter as tk
import sys
import io
import json
import os
import threading
from queue import Queue, Empty
import signal
from engine import GameEngine, GameState
from level import load_default_level, load_level_from_file, ORIGINAL_LEVELS, load_as3_level
import multiprocessing
import re

try:
    from genetic_solver import GeneticSolver
    from PIL import Image, ImageTk, ImageOps
except ImportError:
    print("Pillow library not found. Please install it using: pip install Pillow")
    sys.exit(1)

try:
    import cairosvg
except ImportError:
    print("CairoSVG library not found. Please install it for SVG support: pip install CairoSVG")
    sys.exit(1)

try:
    import ctypes
except ImportError:
    ctypes = None


# --- Configuration ---
TILE_SIZE = 50 
COLOR_WALKABLE = "#F5F5DC"   
COLOR_UNWALKABLE = "#4B3621"  
COLOR_PIT = "#202020"         
COLOR_START = "#32DF14"    
COLOR_NEXT_MAP = "#EA220B"    
COLOR_GATE = "#A9A9A9"        
COLOR_KEY_TEXT = "#FFD700"    
COLOR_GRID_LINE = "#000000"   
COLOR_STATS_BG = "#2F2F2F"
LEVER_DOOR_COLORS = ["#FF00FF", "#FFFF00", "#00FFFF", "#0000FF", "#FF0000", "#00FF00"]
OGRE_AXE_COLORS = ["#00FF00", "#FF0000", "#0000FF", "#FFFF00", "#00FFFF", "#FF00FF"] # GRBYCM
ICON_DISPLAY_MAP = {'key': '🔑'}
CONFIG_FILE = os.environ.get("TA_GUI_CONFIG", "gui_config.json")

# --- Window Geometry Helpers (inspired by your provided example) ---
_GEOM_RE = re.compile(r"^(\d+)x(\d+)([+-]\d+)([+-]\d+)$")

def _parse_geometry(geom: str):
    m = _GEOM_RE.match(geom.strip())
    if not m:
        return None
    w, h, x, y = map(int, m.groups())
    return w, h, x, y

def _virtual_screen_rect_fallback(root: tk.Tk):
    # Primary screen only (Tk’s view). Better than nothing.
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()

def _virtual_screen_rect_windows(root: tk.Tk):
    # Full “virtual desktop” (multi-monitor) on Windows.
    if ctypes is None:
        return _virtual_screen_rect_fallback(root)
    try:
        user32 = ctypes.windll.user32
        SM_XVIRTUALSCREEN = 76
        SM_YVIRTUALSCREEN = 77
        SM_CXVIRTUALSCREEN = 78
        SM_CYVIRTUALSCREEN = 79
        vx = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
        vy = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        vw = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
        vh = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
        if vw <= 0 or vh <= 0:
            return _virtual_screen_rect_fallback(root)
        return vx, vy, vw, vh
    except Exception:
        return _virtual_screen_rect_fallback(root)

def _clamp_geometry_to_screen(root: tk.Tk, geom: str, min_visible=60) -> str:
    parsed = _parse_geometry(geom)
    if not parsed:
        return geom

    w, h, x, y = parsed
    try:
        is_win32 = root.tk.call("tk", "windowingsystem") == "win32"
    except tk.TclError:
        is_win32 = False

    vx, vy, vw, vh = _virtual_screen_rect_windows(root) if is_win32 else _virtual_screen_rect_fallback(root)

    # Keep at least a bit of the window visible even if monitors changed
    max_x = vx + vw - min_visible
    max_y = vy + vh - min_visible
    min_x = vx - (w - min_visible)
    min_y = vy - (h - min_visible)

    x = max(min_x, min(x, max_x))
    y = max(min_y, min(y, max_y))

    return f"{w}x{h}+{x}+{y}"

class GameGUI:
    def __init__(self, root, map_file=None, verbose=False, use_last_session=False):
        self.root = root
        self.root.title("Talesworth Adventure (Python Engine)")
        
        # --- Window Placement ---
        self.config = self._load_config()
        self._setup_window_placement()

        # Initialize Engine
        map_data = None
        if map_file:
            match = re.match(r"original-level-(\d+)", map_file)
            if match:
                try:
                    level_num = int(match.group(1))
                    if 1 <= level_num <= len(ORIGINAL_LEVELS):
                        level_string = ORIGINAL_LEVELS[level_num - 1]
                        map_data = load_as3_level(level_string, self.config.get("thief_dead", False))
                    else:
                        print(f"Error: Original level number {level_num} is out of range (1-{len(ORIGINAL_LEVELS)}).")
                except (ValueError, IndexError):
                     print(f"Error: Invalid original level number specified in '{map_file}'.")
            else: # It's a file path
                try:
                    map_data = load_level_from_file(map_file, verbose=verbose)
                except Exception as e:
                    print(f"Error loading level from file '{map_file}': {e}")
        
        self.current_level_identifier = map_file # For saving session

        if use_last_session:
            print("Attempting to load last session...")
            last_level = self.config.get("last_level_identifier")
            if last_level:
                # Use the same logic as if it were a map_file argument
                # This re-uses the logic above to load original or file-based levels
                self.map_file = last_level
                self.current_level_identifier = last_level
                # Re-run the map loading logic with the identifier from the config
                # This is a bit of a re-run, but it centralizes the loading logic
                self.__init__(root, map_file=last_level, verbose=verbose)
                self._apply_last_placements()
                return # Stop further initialization as we've re-initialized
        
        if not map_data:
            print("Loading default level instead.")
            map_data = load_default_level()

        self.engine = GameEngine(map_data, verbose=verbose)
        self.play_speed = 10.0
        self.placement_mode = None
        self.map_file = map_file
        self.current_level_identifier = map_file
        self.current_level_name = "Unknown Level" # New: To store the display name
        self.images = {}
        self.mouse_icon_id = None 
        # ID for the erase cross icon
        self.erase_icon_id = None
        # New: Cache for dynamically created transparent images
        self.transparent_image_cache = {}
        # New: Track last mouse tile position for performance
        self.last_mouse_tile = (-1, -1)

        # Solver state
        self.solver_running = False
        self.solver_instance = None
        self.level_selection_window_open = False
        self._set_current_level_name() # Set initial name
        
        self._load_assets()
        self._setup_ui()
        self._update_level_stats_display()
        self._refresh_gui_state()

        # Apply last placements if they exist in config (for non --last startup)
        if not use_last_session and self.config.get("last_level_identifier") == self.current_level_identifier:
             self._apply_last_placements()

        self.draw_map()

    def _set_current_level_name(self):
        """Determines and sets the display name for the current level."""
        if not self.current_level_identifier:
            self.current_level_name = "Default Level"
            return

        match = re.match(r"original-level-(\d+)", self.current_level_identifier)
        if match:
            try:
                level_num = int(match.group(1))
                level_index = level_num - 1
                if 0 <= level_index < len(ORIGINAL_LEVELS):
                    level_name = self._get_original_level_names()[level_index]
                    self.current_level_name = f"{level_num}: {level_name}"
                    return
            except (ValueError, IndexError):
                pass # Fallback below
        self.current_level_name = os.path.basename(self.current_level_identifier)

    def _apply_last_placements(self):
        last_placements = self.config.get("last_placements", [])
        if last_placements:
            print("GUI: Applying saved tool placements...")
            success = self.engine.set_placements_from_list(last_placements)
            if not success:
                print("GUI: Warning: Some saved placements were invalid for this level and were not loaded.")
                self.status_label.config(text="Last placement reload failed.")
            else:
                print("GUI: Saved placements successfully loaded.")
            self._refresh_gui_state() # Refresh UI regardless to show what was placed
            self.draw_map()

    def _setup_window_placement(self):
        """Initializes variables and bindings for robust window placement saving."""
        self._last_normal_geom = None
        self._save_after_id = None

        # Restore first
        self._load_window_geometry()

        # Then set up bindings to track future changes
        self.root.bind("<Configure>", self._on_configure, add=True)
        self.root.bind("<Map>", self._schedule_save, add=True)
        self.root.bind("<Unmap>", self._schedule_save, add=True)
        self.root.protocol("WM_DELETE_WINDOW", self._on_closing)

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

        # Load Thief Images (drawn facing left, like Questy)
        try:
            thief_img = Image.open("graphics/thief.png").convert("RGBA")
            thief_img.thumbnail((TILE_SIZE - 4, TILE_SIZE - 4), Image.Resampling.LANCZOS)
            self.images['thief_left'] = ImageTk.PhotoImage(thief_img)
            self.images['thief_right'] = ImageTk.PhotoImage(thief_img.transpose(Image.FLIP_LEFT_RIGHT))
            self.images['thief_up'] = ImageTk.PhotoImage(thief_img.rotate(-90, expand=True))
            self.images['thief_down'] = ImageTk.PhotoImage(thief_img.rotate(90, expand=True))
        except FileNotFoundError:
            if self.engine.verbose: print("GUI : Warning: graphics/thief.png not found. The thief will be text.")

        # Load Loot Bag + Red Tinted Version for invalid placement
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

        # Load and compose One-Way Gate images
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

        # Load Pit image
        try:
            pit_img = Image.open("graphics/pit.png")
            pit_img = pit_img.resize((TILE_SIZE, TILE_SIZE), Image.Resampling.LANCZOS)
            self.images['pit'] = ImageTk.PhotoImage(pit_img)
        except FileNotFoundError:
            if self.engine.verbose: print("GUI : Warning: graphics/pit.png not found. Pits will be drawn as solid color.")
        
        # Load Axe and Ogre assets
        axe_files = {
            0: "graphics/411_axeGreen.png", # Green
            1: "graphics/412_axeRed.png",   # Red
            # Add more here for B, Y, C, M if assets exist
        }
        ogre_files = {
            0: ("graphics/111.png", "graphics/113.png"), # Green Ogre (body, arm)
            1: ("graphics/279.png", "graphics/278.png"), # Red Ogre (body, arm)
        }

        for i, filename in axe_files.items():
            try:
                img = Image.open(filename).convert("RGBA")
                img.thumbnail((TILE_SIZE - 10, TILE_SIZE - 10), Image.Resampling.NEAREST)
                self.images[f'axe_{i}'] = ImageTk.PhotoImage(img)
            except FileNotFoundError:
                if self.engine.verbose: print(f"GUI : Warning: Axe graphic not found: {filename}")

        for i, (body_file, arm_file) in ogre_files.items():
            try:
                body = Image.open(body_file).convert("RGBA")
                arm = Image.open(arm_file).convert("RGBA")

                # Create a blank canvas to composite the ogre
                composite = Image.new("RGBA", body.size, (0,0,0,0))
                composite.paste(arm, (0,0), arm)
                composite.paste(body, (0,0), body)

                # Resize and store
                composite.thumbnail((TILE_SIZE - 4, TILE_SIZE - 4), Image.Resampling.NEAREST)
                self.images[f'ogre_{i}'] = ImageTk.PhotoImage(composite)
            except FileNotFoundError:
                if self.engine.verbose: print(f"GUI : Warning: Ogre graphics not found for pair {i}: {body_file}, {arm_file}")

        # Load Boulder asset
        try:
            boulder_img = Image.open("graphics/243.png").convert("RGBA")
            boulder_img.thumbnail((TILE_SIZE - 4, TILE_SIZE - 4), Image.Resampling.NEAREST)
            self.images['boulder'] = ImageTk.PhotoImage(boulder_img)
        except FileNotFoundError:
            if self.engine.verbose: print("GUI : Warning: graphics/243.png not found. Boulders will not be drawn.")

        # Load Floor Tile asset (SVG)
        try:
            # Use cairosvg to convert SVG to PNG in memory
            png_data = cairosvg.svg2png(url="graphics/floor_tile.svg", output_width=TILE_SIZE, output_height=TILE_SIZE)
            floor_img = Image.open(io.BytesIO(png_data))
            self.images['floor_tile'] = ImageTk.PhotoImage(floor_img)
        except (NameError, FileNotFoundError, OSError) as e: # NameError if cairosvg failed import
            if self.engine.verbose: 
                print(f"GUI : Warning: Could not load 'graphics/floor_tile.svg'. Using solid color fallback. Error: {e}")

        # Load Key asset
        try:
            # Load the original key image
            key_img = Image.open("graphics/408_key01.png").convert("RGBA")
            
            # Resize it while maintaining aspect ratio
            target_size = (TILE_SIZE - 10, TILE_SIZE - 10)
            key_img.thumbnail(target_size, Image.Resampling.NEAREST)

            # Create a new transparent square canvas
            padded_key = Image.new("RGBA", target_size, (0, 0, 0, 0))
            
            # Calculate position to paste the resized image in the center
            paste_x = (target_size[0] - key_img.width) // 2
            paste_y = (target_size[1] - key_img.height) // 2
            padded_key.paste(key_img, (paste_x, paste_y))

            photo_image = ImageTk.PhotoImage(padded_key)
            self.images['key_on_map'] = photo_image
            self.images['key_item'] = photo_image
        except FileNotFoundError:
            if self.engine.verbose: print("GUI : Warning: graphics/408_key01.png not found. Key will be text.")

        # Create a placeholder for held axe in inventory
        self.images['axe_inventory'] = {}
        for i in self.engine.map_data.axes.keys():
            if f'axe_{i}' in self.images:
                self.images['axe_inventory'][i] = self.images[f'axe_{i}']

        # Load Arrow Trap assets
        try:
            plate_img = Image.open("graphics/402_plate.png").convert("RGBA")
            plate_img.thumbnail((TILE_SIZE, TILE_SIZE), Image.Resampling.NEAREST)
            self.images['plate'] = ImageTk.PhotoImage(plate_img)
        except FileNotFoundError:
            if self.engine.verbose: print("GUI : Warning: graphics/402_plate.png not found.")

        try:
            shooter_img = Image.open("graphics/400_arrowShooter.png").convert("RGBA")
            shooter_img.thumbnail((TILE_SIZE, TILE_SIZE), Image.Resampling.NEAREST)
            self.images['shooter'] = ImageTk.PhotoImage(shooter_img)
        except FileNotFoundError:
            if self.engine.verbose: print("GUI : Warning: graphics/400_arrowShooter.png not found.")

        try:
            arrow_img = Image.open("graphics/341_arrow.png").convert("RGBA")
            base_arrow_size = (TILE_SIZE - 10, TILE_SIZE - 10)
            arrow_img.thumbnail(base_arrow_size, Image.Resampling.NEAREST)
            
            # Cache rotated versions of the arrow image
            rotation_map = {'up': 0, 'right': -90, 'down': 180, 'left': 90} # Corrected from original code
            for direction, angle in rotation_map.items():
                rotated_pil = arrow_img.rotate(angle, expand=True)
                # Re-thumbnail after rotation if expand=True changes dimensions significantly
                rotated_pil.thumbnail(base_arrow_size, Image.Resampling.NEAREST)
                self.images[f'arrow_{direction}'] = ImageTk.PhotoImage(rotated_pil)
        except FileNotFoundError:
            if self.engine.verbose: print("GUI : Warning: graphics/341_arrow.png not found.")

        # Load Gem asset
        try:
            gem_img = Image.open("graphics/183.png").convert("RGBA")
            gem_img.thumbnail((TILE_SIZE - 10, TILE_SIZE - 10), Image.Resampling.NEAREST)
            self.images['gem'] = ImageTk.PhotoImage(gem_img)
        except FileNotFoundError:
            if self.engine.verbose: print("GUI : Warning: graphics/183.png not found. Gem will not be drawn.")

    def _setup_ui(self):
        # Left Sidebar
        self.left_frame = tk.Frame(self.root, width=150, height=650, bg="#D2B48C")
        self.left_frame.pack(side=tk.LEFT, fill=tk.Y)
        self.left_frame.pack_propagate(False) # This is the fix!

        self.clear_tools_btn = tk.Button(self.left_frame, text="CLEAR TOOLS", command=self.clear_tools)
        self.clear_tools_btn.pack(pady=5, padx=10, fill=tk.X)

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

        # Genetic Solver Button
        # The command will toggle between starting and stopping the solver.
        self.solver_btn = tk.Button(
            self.left_frame, text="Genetic Solver", 
            command=self.toggle_genetic_solver
        )
        self.solver_btn.pack(pady=5, padx=10, fill=tk.X)

        # Inventory Display
        self.inventory_frame = tk.Frame(self.left_frame, bg="#F5F5DC", relief=tk.SUNKEN, height=100)
        self.inventory_frame.pack(pady=10, padx=10, fill=tk.X)
        self.inventory_frame.pack_propagate(False)

        # Speed Controls
        self.speed_frame = tk.Frame(self.left_frame, bg="#D2B48C")
        self.speed_frame.pack(pady=10, padx=10, fill=tk.X)
        
        # Slower button on the left
        tk.Button(self.speed_frame, text="<<", command=lambda: self.change_speed(-0.5)).pack(side=tk.LEFT)
        # Faster button on the right
        tk.Button(self.speed_frame, text=">>", command=lambda: self.change_speed(0.5)).pack(side=tk.RIGHT)
        # Speed label in the middle
        self.speed_label = tk.Label(self.speed_frame, text=f"x{self.play_speed:.1f}", bg="#D2B48C", font=("Arial", 10))
        self.speed_label.pack(side=tk.LEFT, fill=tk.X, expand=True)

        # --- Level Name Display ---
        self.level_name_label = tk.Label(
            self.left_frame, text=self.current_level_name, bg="#D2B48C", fg="black",
            font=("Arial", 10, "bold"), justify=tk.LEFT, anchor='sw', wraplength=130
        )

        # --- Level Stats Display ---
        self.stats_label = tk.Label(
            self.left_frame, text="", bg="#F5F5DC", fg="black",
            font=("Arial", 10, "bold"), justify=tk.LEFT, anchor='sw',
            wraplength=130 # Match status_label for consistent wrapping
        )
        # Bind click event to copy stats to clipboard
        self.stats_label.bind("<Button-1>", self.copy_stats_to_clipboard)

        # Status Label
        # This label is packed from the bottom, allowing it to expand upwards.
        # The widgets above it are packed from the top, creating a natural boundary.
        # Pack this one FIRST so it's at the very bottom.
        self.status_label = tk.Label(
            self.left_frame, text=self.engine.status_message, bg="#D2B48C",
            font=("Arial", 10, "bold"), justify=tk.LEFT, anchor='sw',
            wraplength=130 # 150 (frame width) - 20 (padx)
        )
        self.status_label.pack(side=tk.BOTTOM, pady=(0, 20), padx=10, fill=tk.X)

        # Pack the stats label SECOND so it appears above the status label.
        self.stats_label.pack(side=tk.BOTTOM, pady=(5, 0), padx=10, fill=tk.X)
        self.level_name_label.pack(side=tk.BOTTOM, pady=(10, 0), padx=10, fill=tk.X)

        # Main Canvas
        self.canvas = tk.Canvas(self.root, width=700, height=650, bg="#ADD8E6")
        self.canvas.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)
        self.canvas.bind("<Button-1>", self.on_canvas_click)
        self.canvas.bind("<Motion>", self.on_mouse_move)
        self.canvas.bind("<Leave>", self.on_mouse_leave)
        self.root.bind("<F5>", self.reload_level)
        # Add F6 binding to show original levels menu
        self.root.bind("<F6>", self.show_original_levels_menu)
        self.root.bind("<F7>", self.toggle_genetic_solver)
        # Add Page Up/Down bindings for level navigation
        self.root.bind("<Prior>", self.load_adjacent_original_level) # Page Up
        self.root.bind("<Next>", self.load_adjacent_original_level)  # Page Down

    def _format_stats_text(self, stats) -> str:
        """Formats the LevelStats object into a display string, handling pluralization."""
        s = stats
        map_data = self.engine.map_data

        def p(count, singular, plural=None):
            """Helper for pluralization. e.g., p(1, 'ogre') -> '1 ogre'"""
            if plural is None:
                plural = singular + 's'
            return f"{count} {singular if count == 1 else plural}"

        lines = [
            "--- Level Stats ---",
            f"Walkable: {s.walkable_tiles}",
            f"Placeable: {s.placeable_tiles}",
            f"Ambiguous Turns: {p(s.arrow_tiles, 'turn')}",
            f"Pits: {p(s.pits, 'pit')}",
            f"Boulders: {p(s.boulders, 'boulder')}",
            f"Gem: {'Yes' if s.gems > 0 else 'No'}",
            f"Traps: {p(s.shooters, 'shooter')}, {p(s.plates, 'plate')}",
            f"Mechanisms: {p(s.doors, 'door')}, {p(s.levers, 'lever')}",
            "--- Starting Resources ---",
            f"Loot: {p(map_data.initial_loot, 'bag', 'bags')}",
            f"Gates: {p(map_data.initial_gates, 'gate')}",
        ]
        # Insert ogre stats after Boulders (index 5)
        insert_pos = 6
        # Add Ogre/Axe stats only if they exist
        if s.red_ogres > 0 or s.red_axes > 0:
            lines.insert(insert_pos, f"Red Ogres: {s.red_ogres}, Axes: {s.red_axes}")
        if s.green_ogres > 0 or s.green_axes > 0:
            lines.insert(insert_pos, f"Green Ogres: {s.green_ogres}, Axes: {s.green_axes}")

        return "\n".join(lines)

    def _update_level_stats_display(self):
        """Gets formatted stats from the engine and updates the stats label."""
        # Get the raw stats data from the engine
        stats_data = self.engine.map_data.get_stats()
        # Format the data into a string within the GUI
        stats_text = self._format_stats_text(stats_data)
        self.stats_label.config(text=stats_text)
        self.level_name_label.config(text=self.current_level_name)
    # --- Window Placement Logic ---

    def _load_config(self):
        """Loads the entire config file into a dictionary."""
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, 'r') as f:
                    return json.load(f)
            except (json.JSONDecodeError, KeyError) as e:
                print(f"GUI: Could not read config file '{CONFIG_FILE}'. Using defaults. Error: {e}")
        return {}

    def _load_window_geometry(self):
        """Applies window geometry from the loaded config."""
        normal_geom = self.config.get("normal_geometry")
        state = self.config.get("state", "normal")

        if normal_geom:
            clamped_geom = _clamp_geometry_to_screen(self.root, normal_geom)
            self.root.geometry(clamped_geom)
            self._last_normal_geom = clamped_geom
        else:
            self.root.geometry("900x650")

        if state == "zoomed":
            self.root.after_idle(lambda: self.root.state("zoomed"))

    def _on_configure(self, event):
        if event.widget is not self.root:
            return

        try:
            state = self.root.state()
            if state == "normal":
                w, h = self.root.winfo_width(), self.root.winfo_height()
                x, y = self.root.winfo_x(), self.root.winfo_y()
                if w >= 120 and h >= 120: # Filter out transient sizes
                    self._last_normal_geom = f"{w}x{h}+{x}+{y}"
        except tk.TclError:
            return # Window may be destroyed

        self._schedule_save()

    def _schedule_save(self, event=None):
        if self._save_after_id is not None:
            self.root.after_cancel(self._save_after_id)
        self._save_after_id = self.root.after(250, self._save_now) # Debounce

    def _save_now(self):
        self._save_after_id = None
        try:
            self.root.update_idletasks()
            state = self.root.state()
        except tk.TclError:
            return # Window destroyed

        # Update state in our self.config object
        self.config["state"] = "normal" if state == "iconic" else state
        if self._last_normal_geom:
            self.config["normal_geometry"] = _clamp_geometry_to_screen(self.root, self._last_normal_geom)

        # --- New: Save Last Level and Placements ---
        if self.current_level_identifier:
            self.config["last_level_identifier"] = self.current_level_identifier
        
        placements = []
        for (r, c), item_type in self.engine.placed_items.items():
            placements.append({'r': r, 'c': c, 'type': item_type})
        self.config["last_placements"] = placements

        # Write the entire updated config object to the file
        data = self.config
        with open(CONFIG_FILE, 'w') as f:
            json.dump(data, f, indent=4)

    def _on_closing(self):
        self._save_now()
        self.root.destroy()

    def copy_stats_to_clipboard(self, event=None):
        """Copies the content of the stats label to the clipboard."""
        stats_text = self.stats_label.cget("text")
        self.root.clipboard_clear()
        self.root.clipboard_append(stats_text)
        self.status_label.config(text="Stats copied to clipboard!")

    # --- Interaction Methods ---

    def set_placement_mode(self, mode):
        # Do not enter placement mode if no items are available for that mode.
        if mode == 'loot' and self.engine.available_loot <= 0:
            return
        if mode == 'one_way_gate' and self.engine.available_gates <= 0:
            return

        self.placement_mode = mode
        
        # Hide system cursor if we are drawing our own image cursor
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

    def on_mouse_move(self, event, force_update=False):
        # Prevent any mouse-over effects while the solver is running
        if self.solver_running:
            return

        col = event.x // TILE_SIZE
        row = event.y // TILE_SIZE

        # Performance Optimization
        # Only run update logic if the mouse has moved to a new tile.
        if not force_update and (row, col) == self.last_mouse_tile:
            return
        self.last_mouse_tile = (row, col)

        # Erase Logic
        # Check if the mouse is over a user-placed item.
        is_over_placed_item = (row, col) in self.engine.placed_items

        if is_over_placed_item:
            # Show default cursor and hide placement tool, but ONLY if not in an active placement mode.
            # This prevents the cursor from reappearing right after placing an item.
            if not self.placement_mode:
                self.canvas.config(cursor='')
            if self.mouse_icon_id: self.canvas.itemconfig(self.mouse_icon_id, state='hidden')
            
            # Draw the erase 'X'
            self.draw_erase_indicator(row, col)
            return # Skip the rest of the placement logic
        else:
            # Hide erase 'X' and restore placement tool visibility if needed
            if self.erase_icon_id: self.canvas.delete(*self.erase_icon_id); self.erase_icon_id = None
            if self.mouse_icon_id: self.canvas.itemconfig(self.mouse_icon_id, state='normal')

        # Control cursor visibility based on item count
        # If in a placement mode but no items are left, hide our custom cursor and show the default one.
        should_hide_cursor = (self.placement_mode == 'loot' and self.engine.available_loot <= 0) or \
                             (self.placement_mode == 'one_way_gate' and self.engine.available_gates <= 0)

        if self.mouse_icon_id:
            # Also hide if we are in erase mode (is_over_placed_item is True)
            if should_hide_cursor or is_over_placed_item:
                self.canvas.itemconfig(self.mouse_icon_id, state='hidden')
                if not is_over_placed_item: self.canvas.config(cursor='') # Show default unless erase cursor is active
            else:
                self.canvas.itemconfig(self.mouse_icon_id, state='normal')
                self.canvas.config(cursor='none') # Hide default cursor

        if self.mouse_icon_id and self.placement_mode in ('loot', 'one_way_gate'):
            # Center the icon on the tile
            # Instead of tracking exact mouse pixels, center the icon on the current tile.
            center_x = col * TILE_SIZE + TILE_SIZE // 2
            center_y = row * TILE_SIZE + TILE_SIZE // 2
            self.canvas.coords(self.mouse_icon_id, center_x, center_y)
            
            # Always raise the icon to ensure it's on top of map elements
            self.canvas.tag_raise(self.mouse_icon_id)
            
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
        
        # Reset last known tile to ensure the icon reappears immediately upon re-entry.
        self.last_mouse_tile = (-1, -1)

        # Hide erase indicator
        if self.erase_icon_id:
            self.canvas.delete(*self.erase_icon_id)
            self.erase_icon_id = None

    def on_canvas_click(self, event):
        grid_x = event.x // TILE_SIZE
        grid_y = event.y // TILE_SIZE
        
        # Prevent any canvas interaction while the solver is running
        if self.solver_running:
            return

        success = False

        # Erase Action
        # If the click is on a tile with a user-placed item, remove it.
        if (grid_y, grid_x) in self.engine.placed_items: # Erase action
            # Store the current placement mode to restore it after erasing.
            # This handles the case where we erase while a tool is active.
            mode_before_erase = self.placement_mode
            
            # Temporarily disable placement mode to ensure the correct cursor behavior.
            self.placement_mode = None

            success = self.engine.remove_placed_item(grid_y, grid_x) # Perform the erase.
            
            # Restore the original placement mode.
            self.placement_mode = mode_before_erase

            if success: # If erase was successful, refresh the UI.
                self._refresh_gui_state() # Update buttons.
                self.draw_map() # Redraw the map without the item.
                self.on_mouse_move(event, force_update=True) # Force cursor/icon update.
            return # End the click handler here.

        if not self.placement_mode: return
        
        # Use specific request method for loot
        if self.placement_mode == 'loot':
            success = self.engine.request_loot_placement(grid_y, grid_x)
        # Fallback for gates (using old generic place_item or specific if added)
        elif self.placement_mode == 'one_way_gate':
            success = self.engine.place_gate(grid_y, grid_x)

        if success:
            self._refresh_gui_state()
            self.draw_map()
            # Manually trigger a mouse move to update visuals (like the erase 'X') under the cursor.
            self.on_mouse_move(event, force_update=True)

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
        """Stops simulation and reloads the level to its initial state, preserving user placements."""
        # Preserve user placements before the hard reset
        saved_placements = list(self.engine.placed_items.items())

        # Perform a hard reset of the engine to get a clean slate.
        self.engine.reset_level()
        
        # Re-apply the saved placements for the GUI user.
        # A headless agent would skip this part.
        for (r, c), item_type in saved_placements:
            if item_type == 'loot':
                self.engine.request_loot_placement(r, c)
            elif item_type == 'one_way_gate':
                self.engine.place_gate(r, c)

        # Refresh the GUI to reflect the newly reset state.
        self._refresh_gui_state() # Update buttons and inventory
        self.draw_map() # Redraw the clean map with reapplied tools

    def change_speed(self, delta):
        self.play_speed = max(0.5, min(20.0, self.play_speed + delta))
        self.speed_label.config(text=f"x{self.play_speed:.1f}")

    def _refresh_gui_state(self):
        self.loot_btn.config(text=f"$ x {self.engine.available_loot}")
        self.gate_btn.config(text=f"↑ x {self.engine.available_gates}")

        is_interactive = self.engine.state != GameState.RUNNING and not self.solver_running

        # Disable/enable placement buttons based on available count.
        self.loot_btn.config(state=tk.NORMAL if self.engine.available_loot > 0 and is_interactive else tk.DISABLED)
        self.gate_btn.config(state=tk.NORMAL if self.engine.available_gates > 0 and is_interactive else tk.DISABLED)
        
        # The GO button is disabled during simulation or solving.
        self.go_btn.config(state=tk.DISABLED if self.engine.state == GameState.RUNNING or self.solver_running else tk.NORMAL)

        # The RESET and CLEAR buttons are for interrupting the simulation or editing.
        # They should be DISABLED only when the solver is running.
        is_solver_active = self.solver_running
        self.reset_btn.config(state=tk.DISABLED if is_solver_active else tk.NORMAL)
        self.clear_tools_btn.config(state=tk.DISABLED if is_solver_active or self.engine.state == GameState.RUNNING else tk.NORMAL)

        # Solver button state depends on both simulation and solver running state.
        if self.solver_running:
            self.solver_btn.config(text="STOP Solver", bg="#FF6B6B", state=tk.NORMAL)
        else:
            self.solver_btn.config(text="Genetic Solver", bg="#D2B48C", relief=tk.RIDGE)
            # Disable solver button if simulation is running
            self.solver_btn.config(state=tk.DISABLED if self.engine.state == GameState.RUNNING else tk.NORMAL)
        
        # --- New: Redraw Inventory with Images ---
        # Clear previous inventory items
        for widget in self.inventory_frame.winfo_children(): # Clear previous inventory items
            widget.destroy()

        inventory_items = []

        # Add held axe first, if any
        if self.engine.held_axe is not None:
            axe_img_key = f'axe_{self.engine.held_axe}'
            if axe_img_key in self.images:
                inventory_items.append({'image': self.images[axe_img_key]})

        # Add other inventory items (like the key)
        for item in self.engine.inventory:
            if item == 'key' and 'key_item' in self.images:
                inventory_items.append({'image': self.images['key_item']})
            elif item in ICON_DISPLAY_MAP:
                inventory_items.append({'text': ICON_DISPLAY_MAP[item], 'fg': COLOR_KEY_TEXT})

        if not inventory_items:
            tk.Label(self.inventory_frame, text="", bg="#F5F5DC").pack() # Keep frame size
        else:
            for item_data in inventory_items:
                label = tk.Label(self.inventory_frame, bg="#F5F5DC", font=("Helvetica", 16), **item_data)
                label.pack(side=tk.LEFT, padx=5, pady=5)

        # Update status label with more accurate cropping
        # This logic respects the "expand upwards" requirement.
        # The maximum height is determined by the space between the status label and the speed buttons.
        # A font-based calculation is more robust than character counting.
        from tkinter.font import Font

        font = Font(font=self.status_label.cget("font"))
        line_height = font.metrics("linespace")
        max_height = 80 # Approximate max height in pixels before hitting speed buttons.
        max_lines = max_height // line_height

        message = self.engine.status_message
        words = message.split(' ')
        lines = []
        current_line = ""
        for word in words:
            if font.measure(current_line + " " + word) < self.status_label.cget("wraplength"):
                current_line += " " + word if current_line else word
            else:
                lines.append(current_line)
                current_line = word
        lines.append(current_line)

        if len(lines) > max_lines:
            # Re-join the allowed lines and find the character limit to crop the original message.
            allowed_text = "\n".join(lines[:max_lines])
            # We crop the original message to preserve word integrity at the end.
            # The length of the joined lines gives a good crop point.
            crop_point = len(allowed_text) - 3 # Leave space for "..."
            message = self.engine.status_message[:crop_point] + "..."

        self.status_label.config(text=message)

    def game_loop(self):
        if self.engine.state == GameState.RUNNING:
            self.engine.tick()
            self._refresh_gui_state()
            self.draw_map()
            
            if self.engine.state == GameState.RUNNING:
                self.root.after(int(1000 / self.play_speed), self.game_loop)
            else:
                # Simulation finished (Won/Lost)
                self._record_thief_outcome()
                self._refresh_gui_state()
                # As requested, reset the game automatically after 1 second
                self.root.after(1000, self.reset_game)

    def _record_thief_outcome(self):
        """The thief's fate in the last win of level 22 decides whether he returns in level 32."""
        if (self.engine.state == GameState.WON and self.current_level_identifier == "original-level-22"
                and self.engine.thief_dead_at_gate is not None):
            self.config["thief_dead"] = self.engine.thief_dead_at_gate
            self._schedule_save()

    def toggle_genetic_solver(self, event=None):
        """Starts or stops the genetic solver."""
        if self.solver_running:
            self.stop_genetic_solver()
        else:
            self.start_genetic_solver()

    def stop_genetic_solver(self):
        """Signals the running solver thread to stop."""
        if self.solver_instance:
            self.solver_instance.stop()
            # The solver thread will see the signal and exit, which will be handled
            # by the `check_queue` polling loop. No need to destroy the overlay here.
            # The button text will be reset in `check_queue` when the thread finishes.

    def start_genetic_solver(self):
        """Initializes and runs the genetic solver in a new thread."""
        if self.engine.state == GameState.RUNNING or self.solver_running:
            return

        # --- Create Overlay ---
        # Create a semi-transparent Toplevel window as an overlay
        self.solver_overlay = tk.Toplevel(self.root)
        self.solver_overlay.overrideredirect(True)
        self.solver_overlay.attributes('-alpha', 0.7)
        self.solver_overlay.config(bg='black')
        # Hide the window initially to prevent it from flashing in the corner
        self.solver_overlay.withdraw()

        self.solver_overlay.transient(self.root)

        def update_overlay_position(event=None):
            if self.solver_overlay.winfo_exists():
                self.root.update_idletasks()
                canvas_x, canvas_y = self.canvas.winfo_rootx(), self.canvas.winfo_rooty()
                canvas_w, canvas_h = self.canvas.winfo_width(), self.canvas.winfo_height()
                overlay_w, overlay_h = 400, 150
                overlay_x = canvas_x + (canvas_w // 2) - (overlay_w // 2)
                overlay_y = canvas_y + (canvas_h // 2) - (overlay_h // 2)
                self.solver_overlay.geometry(f"{overlay_w}x{overlay_h}+{overlay_x}+{overlay_y}")
                # This is the key fix: Bring the overlay to the front after moving it.
                self.solver_overlay.lift()

        # This ensures the main window's geometry is up-to-date before we calculate the overlay's position.
        self.root.update_idletasks()
        update_overlay_position()
        self.root.bind('<Configure>', update_overlay_position)
        # Now that it's positioned, make the overlay visible.
        self.solver_overlay.deiconify()

        # Use a Label for multiline text
        info_label = tk.Label(
            self.solver_overlay,
            text="Solving...\nPreparing...",
            font=("Arial", 24, "bold"),
            bg="black",
            fg="white",
            justify=tk.CENTER
        )
        info_label.pack(expand=True, fill=tk.BOTH)

        # Force the overlay to be drawn and brought to the front immediately
        self.solver_overlay.lift()
        # This is the key fix: Force tkinter to process all pending events,
        # including drawing the newly created overlay, BEFORE starting the
        # CPU-intensive solver thread. This makes the overlay appear instantly.
        self.root.update()

        # --- Setup Threading ---
        # Use a queue to get progress and results back from the thread
        result_queue = Queue()

        def progress_callback(generation, fitness, best_genome, is_new_best, mutation_rate):
            """Function to be called from the solver thread to update progress."""
            result_queue.put({
                'type': 'progress', 
                'gen': generation, 
                'fitness': fitness, 
                'mutation_rate': mutation_rate,
                'genome': best_genome if is_new_best else None # Only send genome if it's a new best
            })

        def solver_thread_func():
            """The function that the solver thread will execute."""
            try:
                # We need to pass the original, unmodified level data to the solver
                self.solver_instance = GeneticSolver(
                    engine_class=GameEngine,
                    level_data=self.engine._original_map_data,
                    progress_callback=progress_callback
                )
                solver = self.solver_instance
                # solve() returns (best_genome, generations, cataclysms); generations < GENERATIONS
                # means a winning genome was found (an empty genome [] is a valid solution).
                genome, generations, _ = solver.solve()
                result_queue.put({
                    'type': 'done',
                    'solution': genome,
                    'found': genome is not None and generations < solver.GENERATIONS,
                    'stopped': solver._stop_event.is_set(),
                })
            except Exception as e:
                # New: Print the full error to the console for debugging
                import traceback
                print("--- GENETIC SOLVER ERROR ---")
                traceback.print_exc()
                print("----------------------------")
                result_queue.put({'type': 'error', 'message': "An error occurred."})

        # Start the solver in a new thread
        solver_thread = threading.Thread(target=solver_thread_func, daemon=True)
        solver_thread.start()

        # --- Polling Loop for Updates ---
        def check_queue():
            """Drains the queue of messages from the solver thread, then polls again unless done."""
            while True:
                try:
                    message = result_queue.get_nowait()
                except Empty:
                    self.root.after(50, check_queue)  # Nothing more for now, keep polling
                    return

                if message['type'] == 'progress':
                    # Update the overlay text
                    mut_rate = message.get('mutation_rate', 0.0)
                    info_label.config(text=f"Solving...\nGeneration: {message['gen']}\nBest Fitness: {message['fitness']:.0f}\nMutation Rate: {mut_rate:.2f}")
                    # If the message contains a genome, it's a new best. Apply it.
                    new_best_genome = message.get('genome')
                    if new_best_genome:
                        self.apply_solver_solution(new_best_genome)
                elif message['type'] == 'done':
                    # Solver finished, apply the solution
                    self.solver_running = False
                    self.solver_instance = None
                    self.root.unbind('<Configure>')

                    solution = message.get('solution')
                    if solution is not None:  # [] is a valid (empty) placement
                        self.apply_solver_solution(solution)
                    if message.get('stopped'):
                        info_label.config(text="Solver Stopped.\nBest solution applied.")
                    elif message.get('found'):
                        info_label.config(text="Solver Finished!\nSolution Applied.")
                    else:
                        info_label.config(text="Solver finished.\nNo solution found,\nbest attempt applied.")

                    self.root.after(1500, self.solver_overlay.destroy)
                    self._refresh_gui_state() # Re-enable buttons
                    return  # Stop polling
                elif message['type'] == 'error':
                    self.solver_running = False
                    self.solver_instance = None
                    self.root.unbind('<Configure>')
                    info_label.config(text="Error during solving.")
                    self.root.after(3000, self.solver_overlay.destroy)
                    self._refresh_gui_state()
                    return  # Stop polling

        # Disable buttons while solver is running
        self.go_btn.config(state=tk.DISABLED)
        self._refresh_gui_state() # Use the centralized function to set button states
        self.solver_btn.config(text="STOP Solver", bg="#FF6B6B") # Change button

        self.solver_running = True

        # Start the polling
        check_queue()

    def apply_solver_solution(self, solution_genome):
        """Clears existing placements and applies the one from the solver."""
        # Clear existing placements silently
        self.engine.clear_placements(silent=True)

        for placement in solution_genome:
            r, c, item_type = placement['r'], placement['c'], placement['type']
            if item_type.lower() == 'loot':
                self.engine.request_loot_placement(r, c)
            elif item_type.lower() == 'gate':
                self.engine.place_gate(r, c)

        self._refresh_gui_state()
        self.draw_map()
        
        # Button state is now managed in _refresh_gui_state and the solver loop
        # Re-enable buttons after solver is done
        # self.go_btn.config(state=tk.NORMAL)
        # self.reset_btn.config(state=tk.NORMAL)
        # self.solver_btn.config(state=tk.NORMAL)
        # self.clear_tools_btn.config(state=tk.NORMAL)

    def reload_level(self, event=None):
        """Reloads the current level from its file and resets the engine."""
        if not self.map_file:
            if self.engine.verbose: print("GUI: Cannot reload, no map file was specified on startup.")
            return

        # Preserve user placements before reloading
        saved_placements = list(self.engine.placed_items.items())

        if self.engine.verbose: print(f"GUI: Reloading level from '{self.map_file}'...")
        try:
            new_map_data = load_level_from_file(self.map_file, verbose=self.engine.verbose)
            self.engine = GameEngine(new_map_data, verbose=self.engine.verbose)
            self.current_level_identifier = self.map_file
            self._set_current_level_name()

            # Re-apply user placements
            for (r, c), item_type in saved_placements:
                if item_type == 'loot':
                    self.engine.request_loot_placement(r, c)
                elif item_type == 'one_way_gate':
                    self.engine.place_gate(r, c)

            self._refresh_gui_state()
            self._update_level_stats_display()
            self.draw_map()
            self.status_label.config(text="Level Reloaded")
        except Exception as e:
            print(f"Error reloading level '{self.map_file}': {e}")
            self.status_label.config(text="Reload Failed!")

    def show_original_levels_menu(self, event=None):
        """Creates and displays a Toplevel window to select an original level."""
        if self.engine.state == GameState.RUNNING:
            if self.engine.verbose: print("GUI: Cannot open level select while simulation is running.") # Prevent opening during simulation
            return

        # New: If the window is already open, bring it to the front and do nothing else.
        if self.level_selection_window_open:
            # This assumes the window object is stored, but a simple flag is safer.
            return
        self.level_selection_window_open = True

        level_window = tk.Toplevel(self.root)
        level_window.title("Select Original Level")

        root_x = self.root.winfo_x()
        root_y = self.root.winfo_y()
        root_w = self.root.winfo_width()
        root_h = self.root.winfo_height()

        # --- New: Corrected Dynamic Sizing and Centering Logic ---
        win_w = 300  # Keep a fixed width

        # 1. Create and populate the widgets first.
        listbox = tk.Listbox(level_window, selectmode=tk.SINGLE)
        level_names = self._get_original_level_names()
        for i, name in enumerate(level_names):
            listbox.insert(tk.END, f"{i+1:02d}: {name}")

        # --- This is the key change: Explicitly set the listbox height ---
        listbox.config(height=len(level_names))

        load_button = tk.Button(level_window, text="Load Selected Level")

        # 2. Pack the widgets so Tkinter can calculate their sizes.
        listbox.pack(padx=10, pady=(10, 0), fill=tk.BOTH, expand=True)
        load_button.pack(pady=5, padx=10)

        # 3. Force an update to get the true required height of the packed widgets.
        level_window.update_idletasks()
        required_h = level_window.winfo_reqheight() + 30 # Add a margin for the title bar

        # 5. Constrain the calculated height to be no taller than the monitor.
        screen_h = level_window.winfo_screenheight()
        win_h = min(required_h, screen_h - 50)

        def on_load():
            selection = listbox.curselection()
            if not selection:
                return
            selected_index = selection[0]
            self._load_original_level_by_index(selected_index)
            level_window.destroy()
            self.level_selection_window_open = False # Reset flag

        def on_window_close():
            """Custom close handler to reset the flag."""
            self.level_selection_window_open = False
            level_window.destroy()

        # 6. Set the command and bindings now that everything is placed.
        load_button.config(command=on_load)
        listbox.bind("<Double-1>", lambda e: on_load())

        # 7. Calculate final position and set the geometry.
        level_window.protocol("WM_DELETE_WINDOW", on_window_close) # Handle closing via 'X' button

        pos_x = root_x + (root_w // 2) - (win_w // 2)
        pos_y = root_y + (root_h // 2) - (win_h // 2)
        level_window.geometry(f"{win_w}x{win_h}+{pos_x}+{pos_y}")
        level_window.transient(self.root) # Keep it on top of the main window
        level_window.grab_set() # Make the window modal

    def _get_original_level_names(self):
        """Extracts and returns a list of names from the original level data."""
        level_names = []
        for level_string in ORIGINAL_LEVELS:
            raw_name = level_string[0:40]
            map_name = raw_name.replace('~', '').replace('`', ' ').strip()
            level_names.append(map_name)
        return level_names

    def _load_original_level_by_index(self, index: int):
        """Loads an original level given its 0-based index."""
        if not (0 <= index < len(ORIGINAL_LEVELS)):
            return

        level_string = ORIGINAL_LEVELS[index]
        level_names = self._get_original_level_names()
        if self.engine.verbose: print(f"GUI: Loading original level '{level_names[index]}'")
        
        new_map_data = load_as3_level(level_string, self.config.get("thief_dead", False))
        self.engine = GameEngine(new_map_data, verbose=self.engine.verbose)
        self.current_level_identifier = f"original-level-{index + 1}"
        self._set_current_level_name()
        
        self._update_level_stats_display()
        self.clear_tools() # Resets UI and redraws map
        self.status_label.config(text=f"Loaded: {level_names[index]}")

    def load_adjacent_original_level(self, event):
        """Handles PageUp/PageDown to navigate between original levels."""
        if self.engine.state == GameState.RUNNING:
            return

        # Check if the current level is an original one
        if not self.current_level_identifier or not self.current_level_identifier.startswith("original-level-"):
            return

        match = re.match(r"original-level-(\d+)", self.current_level_identifier)
        if not match:
            return
        
        current_level_num = int(match.group(1)) # This is 1-based
        num_levels = len(ORIGINAL_LEVELS)
        
        if event.keysym == 'Prior': # Page Up
            next_level_num = current_level_num - 1
            if next_level_num < 1:
                next_level_num = num_levels # Wrap to the last level
        elif event.keysym == 'Next': # Page Down
            next_level_num = current_level_num + 1
            if next_level_num > num_levels:
                next_level_num = 1 # Wrap to the first level
        else:
            return

        # Load the new level (index is 0-based)
        self._load_original_level_by_index(next_level_num - 1)

    def show_original_levels_menu_old(self, event=None):
        """Creates and displays a Toplevel window to select an original level."""
        if self.engine.state == GameState.RUNNING:
            if self.engine.verbose: print("GUI: Cannot open level select while simulation is running.") # Prevent opening during simulation
            return

        # New: If the window is already open, bring it to the front and do nothing else.
        if self.level_selection_window_open:
            # This assumes the window object is stored, but a simple flag is safer.
            return
        self.level_selection_window_open = True

        level_window = tk.Toplevel(self.root)
        level_window.title("Select Original Level")

        root_x = self.root.winfo_x()
        root_y = self.root.winfo_y()
        root_w = self.root.winfo_width()
        root_h = self.root.winfo_height()

        # --- New: Corrected Dynamic Sizing and Centering Logic ---
        win_w = 300  # Keep a fixed width

        # 1. Create and populate the widgets first.
        listbox = tk.Listbox(level_window, selectmode=tk.SINGLE)
        level_names = []
        for i, level_string in enumerate(ORIGINAL_LEVELS): # Extract level name from the raw string
            raw_name = level_string[0:40]
            map_name = raw_name.replace('~', '').replace('`', ' ').strip()
            level_names.append(map_name)
            listbox.insert(tk.END, f"{i+1:02d}: {map_name}")

        # --- This is the key change: Explicitly set the listbox height ---
        listbox.config(height=len(level_names))

        load_button = tk.Button(level_window, text="Load Selected Level")

        # 2. Pack the widgets so Tkinter can calculate their sizes.
        listbox.pack(padx=10, pady=(10, 0), fill=tk.BOTH, expand=True)
        load_button.pack(pady=5, padx=10)

        # 3. Force an update to get the true required height of the packed widgets.
        level_window.update_idletasks()
        required_h = level_window.winfo_reqheight() + 30 # Add a margin for the title bar

        # 5. Constrain the calculated height to be no taller than the monitor.
        screen_h = level_window.winfo_screenheight()
        win_h = min(required_h, screen_h - 50)

        def on_load():
            selection = listbox.curselection()
            if not selection:
                return
            selected_index = selection[0]
            self._load_original_level_by_index(selected_index)

        def on_window_close():
            """Custom close handler to reset the flag."""
            self.level_selection_window_open = False
            level_window.destroy()

        # 6. Set the command and bindings now that everything is placed.
        load_button.config(command=on_load)
        listbox.bind("<Double-1>", lambda e: on_load())

        # 7. Calculate final position and set the geometry.
        level_window.protocol("WM_DELETE_WINDOW", on_window_close) # Handle closing via 'X' button

        pos_x = root_x + (root_w // 2) - (win_w // 2)
        pos_y = root_y + (root_h // 2) - (win_h // 2)
        level_window.geometry(f"{win_w}x{win_h}+{pos_x}+{pos_y}")
        level_window.transient(self.root) # Keep it on top of the main window
        level_window.grab_set() # Make the window modal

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
        
        self.mouse_icon_id = None
        self.erase_icon_id = None

        # New: Clear the transparent image cache at the start of each redraw
        # to prevent memory leaks from old images.
        self.transparent_image_cache.clear()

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
                outline_color = ""
                outline_width = 0

                if tile.tile_type == 'lever_door':
                    idx = tile.group_id % len(LEVER_DOOR_COLORS) if tile.group_id is not None else 0
                    door_color = LEVER_DOOR_COLORS[idx]
                    # Only fill with solid color if the door is CLOSED
                    if not tile.is_open:
                        fill = door_color
                        outline_color = "black"
                        outline_width = 2
                    else:
                        # If open, it's just a floor tile with an overlay, no solid fill or border
                        fill = None
                elif tile.tile_type == 'gate': 
                    fill = COLOR_GATE 
                    outline_color = "black"
                    outline_width = 2
                elif tile.tile_type != 'unwalkable':
                    # Default to walkable, but set to None later if floor tile is drawn
                    fill = COLOR_WALKABLE
                
                if map_data.start_tile == (r, c): fill = COLOR_START
                if map_data.next_map_tile == (r, c): fill = COLOR_NEXT_MAP

                # Special case for pit: use image if available, otherwise fallback color
                if tile.tile_type == 'pit':
                    if 'pit' in self.images: fill = None # Don't draw color if we have an image
                    else: fill = COLOR_PIT

                # --- New: Draw floor tile image if available and tile is walkable ---
                # Corrected: Also draw floor under open doors
                is_walkable_base = tile.tile_type not in ['unwalkable', 'pit'] or (tile.tile_type == 'lever_door' and tile.is_open)
                if 'floor_tile' in self.images and is_walkable_base:
                    self.canvas.create_image(x0, y0, anchor=tk.NW, image=self.images['floor_tile'])
                    # If this is a generic walkable tile, don't draw the solid color over it.
                    if fill == COLOR_WALKABLE: fill = None

                if fill: # Draw the base tile color
                    self.canvas.create_rectangle(x0, y0, x1, y1, fill=fill, outline=outline_color, width=outline_width)
                
                # --- Corrected: Draw semi-transparent overlay for open doors ---
                if tile.tile_type == 'lever_door' and tile.is_open:
                    idx = tile.group_id % len(LEVER_DOOR_COLORS) if tile.group_id is not None else 0 # Redundant but safe
                    door_color_hex = LEVER_DOOR_COLORS[idx]

                    # Create a unique key for the cache
                    cache_key = f"door_{idx}_open"

                    if cache_key not in self.transparent_image_cache:
                        # Convert hex color to an RGBA tuple with 50% alpha
                        h = door_color_hex.lstrip('#')
                        rgba_color = tuple(int(h[i:i+2], 16) for i in (0, 2, 4)) + (128,) # 128/255 is ~50% alpha

                        # Create a new image with this transparent color
                        transparent_img = Image.new("RGBA", (TILE_SIZE, TILE_SIZE), rgba_color)
                        self.transparent_image_cache[cache_key] = ImageTk.PhotoImage(transparent_img)
                    
                    # Draw the transparent image over the floor tile
                    self.canvas.create_image(x0, y0, anchor=tk.NW, image=self.transparent_image_cache[cache_key])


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

                # --- Headless Rendering Logic ---
                if (r, c) == map_data.key_tile and 'key' not in self.engine.inventory:
                    if 'key_on_map' in self.images:
                        self.canvas.create_image(cx, cy, image=self.images['key_on_map'])
                    else: # Fallback to text
                        self.canvas.create_text(cx, cy, text="🔑", font=("Helvetica", TILE_SIZE//2)) # Draw key emoji

                if tile.tile_type == 'gem' and not self.engine.gem_collected:
                    if 'gem' in self.images:
                        self.canvas.create_image(cx, cy, image=self.images['gem'])

                # Corrected: Check the type of the placed item before drawing
                if (r, c) in self.engine.active_loot or (self.engine.state == GameState.EDITING and self.engine.placed_items.get((r, c)) == 'loot'):
                    if 'loot_valid' in self.images:
                        self.canvas.create_image(cx, cy, image=self.images['loot_valid'])
                    else:
                        self.canvas.create_text(cx, cy, text="💰", font=("Helvetica", TILE_SIZE//2), fill="gold")
                
                if tile.tile_type == 'axe' and tile.group_id is not None:
                    img_key = f'axe_{tile.group_id}'
                    if img_key in self.images:
                        self.canvas.create_image(cx, cy, image=self.images[img_key])
                    else: # Fallback
                        idx = tile.group_id % len(OGRE_AXE_COLORS) if tile.group_id is not None else 0
                        self.canvas.create_text(cx, cy, text="A", font=("Arial", 12), fill=OGRE_AXE_COLORS[idx])

                if tile.tile_type == 'ogre' and tile.is_alive and tile.group_id is not None:
                    img_key = f'ogre_{tile.group_id}'
                    if img_key in self.images:
                        self.canvas.create_image(cx, cy, image=self.images[img_key])

                if tile.tile_type == 'one_way_gate':
                    # Use OWG images if available
                    if 'owg_placed' in self.images and 'owg_blocked' in self.images:
                        img_key = 'owg_blocked' if tile.blocked else 'owg_placed'
                        self.canvas.create_image(cx, cy, image=self.images[img_key])
                    else: # Fallback to text
                        self.canvas.create_text(cx, cy, text="GATE", font=("Arial", 8), fill="purple")
                        if tile.blocked: self.canvas.create_line(x0, y0, x1, y1, fill="red", width=3)
                if tile.tile_type == 'lever':
                    idx = tile.group_id % len(LEVER_DOOR_COLORS) if tile.group_id is not None else 0
                    self.canvas.create_oval(cx-10, cy-10, cx+10, cy+10, fill=LEVER_DOOR_COLORS[idx], outline="black", width=2)
                
                if tile.tile_type == 'plate' and 'plate' in self.images:
                    self.canvas.create_image(cx, cy, image=self.images['plate'])

                if tile.tile_type == 'shooter' and 'shooter' in self.images:
                    # Rotate the shooter image based on its firing side
                    shooter_img = self.images['shooter']
                    if tile.firing_side and f'shooter_{tile.firing_side}' not in self.images:
                        rotation_map = {'up': 0, 'right': -90, 'down': 180, 'left': 90}
                        angle = rotation_map.get(tile.firing_side, 0)
                        # We need to rotate the source PIL image and create a new PhotoImage
                        rotated_pil = Image.open("graphics/400_arrowShooter.png").convert("RGBA")
                        rotated_pil.thumbnail((TILE_SIZE, TILE_SIZE), Image.Resampling.NEAREST)
                        rotated_pil = rotated_pil.rotate(angle)
                        shooter_img = ImageTk.PhotoImage(rotated_pil)
                        self.images[f'shooter_{tile.firing_side}'] = shooter_img # Cache it
                    self.canvas.create_image(cx, cy, image=self.images.get(f'shooter_{tile.firing_side}', shooter_img))

                # Arrows (Priority)
                if tile.arrow_tile: # Arrows
                    arrow_map = {
                        'right': '→',
                        'left': '←',
                        'up': '↑',
                        'down': '↓'
                    }
                    char = '↻' if tile.arrow_four_way else arrow_map.get(tile.arrow_tile)
                    if char: self.canvas.create_text(cx, cy, text=char, font=("Helvetica", TILE_SIZE//2, "bold"), fill="#333333")

        # Draw Thieves
        for thief in self.engine.thieves:
            tx, ty = thief.pos[1] * TILE_SIZE + TILE_SIZE/2, thief.pos[0] * TILE_SIZE + TILE_SIZE/2
            thief_img = self.images.get(f'thief_{thief.direction}')
            if thief_img:
                self.canvas.create_image(tx, ty, image=thief_img)
            else:
                self.canvas.create_text(tx, ty, text="R", font=("Helvetica", TILE_SIZE//2, "bold"), fill="#2F6FD6")

        # Draw Boulders
        if 'boulder' in self.images and self.engine.boulders:
            for boulder_state in self.engine.boulders:
                r, c = boulder_state[0]
                bx, by = c * TILE_SIZE + TILE_SIZE/2, r * TILE_SIZE + TILE_SIZE/2
                self.canvas.create_image(bx, by, image=self.images['boulder'])

        # Draw Arrows
        if 'arrow_up' in self.images and self.engine.arrows: # Check for a specific loaded arrow asset
            for arrow in self.engine.arrows:
                r, c = arrow.pos
                ax, ay = c * TILE_SIZE + TILE_SIZE/2, r * TILE_SIZE + TILE_SIZE/2
                # Use cached rotated image
                self.canvas.create_image(ax, ay, image=self.images.get(f'arrow_{arrow.direction}'))

        # Draw Questy
        if self.engine.questy_pos:
            qr, qc = self.engine.questy_pos
            qx, qy = qc * TILE_SIZE + TILE_SIZE/2, qr * TILE_SIZE + TILE_SIZE/2

            # Draw held axe under Questy
            if self.engine.held_axe is not None:
                axe_img_key = f'axe_{self.engine.held_axe}'
                if axe_img_key in self.images:
                    # Draw it slightly offset to look like it's being carried
                    self.canvas.create_image(qx + 5, qy + 5, image=self.images[axe_img_key])

            # Draw Questy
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

def setup_signal_handlers(app_instance):
    """
    Sets up signal handlers to catch termination signals (like from an IDE)
    and trigger the application's save logic.
    """
    def graceful_exit_handler(signum, frame):
        print(f"GUI: Caught signal {signum}, attempting to save state...")
        if app_instance:
            app_instance._save_now()
        sys.exit(0)

    # SIGTERM is the standard signal for termination (e.g., from `kill` or IDE stop buttons)
    signal.signal(signal.SIGTERM, graceful_exit_handler)
    # SIGINT is for Ctrl+C in the console
    signal.signal(signal.SIGINT, graceful_exit_handler)

def main():
    """Main function to set up and run the GUI."""
    root = tk.Tk()
    
    verbose = "--verbose" in sys.argv
    use_last = "--last" in sys.argv

    # Filter out flags to find positional arguments
    args = [arg for arg in sys.argv[1:] if arg not in ("--verbose", "--last")]
    
    map_file = None
    if use_last:
        if args: # If --last is used, no other file/level args should be present
            print("Error: --last argument cannot be used with a map file or original level identifier.")
            sys.exit(1)
    else:
        map_file = args[0] if args else None

    app = GameGUI(root, map_file=map_file, verbose=verbose, use_last_session=use_last)

    # Set up handlers to save state on abrupt termination
    setup_signal_handlers(app)
    root.mainloop()

if __name__ == "__main__":
    # This is crucial for multiprocessing on Windows. It prevents child processes
    # from re-importing and re-executing the main script's code, which would
    # lead to an infinite loop of process creation.
    multiprocessing.freeze_support()
    main()