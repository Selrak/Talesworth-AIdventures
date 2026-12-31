"""Rebuild ../graphics/ from the JPEXS export of the Armor Games SWF.

Usage (from the repo root):
    python flash_decompress/build_graphics.py

Prerequisites (see flash_decompress/README.md):
    flash_decompress/export/images/          <- `ffdec-cli -export image`
    flash_decompress/export_floor/1.svg      <- `ffdec-cli -format sprite:svg -selectid 202 -export sprite`

Each choice below was checked against the ActionScript (TileData.as, GameContainer.as) and the
sprite structure, because the SWF often holds several variants of the same thing
(static bitmap vs. animation frames vs. toolbox icons).
"""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IMAGES = ROOT / "flash_decompress" / "export" / "images"
FLOOR_SVG = ROOT / "flash_decompress" / "export_floor" / "1.svg"
OUT = ROOT / "graphics"

# target name in graphics/  ->  (source file in export/images, why this one)
MAPPING = {
    "421_loot.png":         ("421_loot.png", "icon 'loot' (loot bag)"),
    "411_axeGreen.png":     ("411_axeGreen.png", "icon 172 'axeGreen'"),
    "412_axeRed.png":       ("412_axeRed.png", "icon 173 'axeRed'"),
    "111.png":              ("111.png", "ogreMC (icon 190) idle body; 117/122 are other poses"),
    "113.png":              ("113.png", "ogreArmMC idle arm; 119 is the attack arm (ogreArmAttackMC)"),
    "279.png":              ("279.png", "hobgoblinMC (icon 191) idle body; 282/288 are other poses"),
    "278.png":              ("278.png", "hobgoblin idle arm; 285 is the attack arm"),
    "243.png":              ("243.png", "boulderMC (anim 242) first frame; 245/247/249 are rolling frames"),
    "408_key01.png":        ("408_key01.png", "icon 140 'key01'"),
    "402_plate.png":        ("402_plate.png", "icon 160 'plate'"),
    "400_arrowShooter.png": ("400_arrowShooter.png", "icon 161 'arrowShooter'"),
    "341_arrow.png":        ("341_arrow.png", "arrowMC projectile, pointing up (GUI rotates it)"),
    "183.png":              ("183.png", "emeraldMC (icon 130) frame with drop shadow; rubies 186-190, sapphires 193-197"),
    "owg_bars.png":         ("349.png", "oneWayGateMC child 'bars' (bitmap 349), rotated x4 by the GUI; "
                                         "AS shows bars at alpha 0.2 when placed and 1.0 when shut. "
                                         "346 is the 'wall' child, 343 the 'xImg' marker"),
    "pit.png":              ("425_pit.png", "icon 164 'pit'"),
}


def main():
    if not IMAGES.is_dir():
        sys.exit(f"Missing {IMAGES}: run the JPEXS export first (see flash_decompress/README.md).")
    OUT.mkdir(exist_ok=True)
    for target, (source, why) in MAPPING.items():
        shutil.copyfile(IMAGES / source, OUT / target)
        print(f"{target:22} <- {source:22} {why}")

    # floor01_01MC (floor id 20) frame 1 = bitmap 200 wrapped in an SVG pattern; frame 2 is empty.
    if FLOOR_SVG.exists():
        shutil.copyfile(FLOOR_SVG, OUT / "floor_tile.svg")
        print(f"{'floor_tile.svg':22} <- floor01_01MC frame 1 (bitmap 200)")
    else:
        print(f"WARNING: {FLOOR_SVG} missing, floor_tile.svg not rebuilt")

    # Questy.png is not a single bitmap in the SWF (warriorMC = body + arm + weapon children).
    # It was hand-composed, facing left, and committed in def520f; restore it from git history.
    questy = OUT / "Questy.png"
    if not questy.exists():
        data = subprocess.run(["git", "-C", str(ROOT), "show", "def520f:Questy.png"],
                              capture_output=True, check=True).stdout
        questy.write_bytes(data)
        print(f"{'Questy.png':22} <- git def520f:Questy.png (hand-made composite, faces left)")

    # thief.png: first frame of rogueMCAnim (sprite 339) without the "!" above his head, facing left, x3.
    thief = ROOT / "flash_decompress" / "export_thief" / "1.png"
    if thief.exists():
        from PIL import Image
        img = Image.open(thief).convert("RGBA").crop((0, 26, 88, 89))
        img = img.crop(img.getbbox()).transpose(Image.FLIP_LEFT_RIGHT)
        img.resize((img.width * 3, img.height * 3), Image.NEAREST).save(OUT / "thief.png")
        print(f"{'thief.png':22} <- rogueMCAnim frame 1")
    else:
        print(f"WARNING: {thief} missing, thief.png not rebuilt")


if __name__ == "__main__":
    main()
