# Rebuilding `original_levels.py` and `graphics/` from the original SWF

The game data is not ours to redistribute, so it is not in this public repo. It lives in the
private repo `Selrak/Talesworth-AIdventures-data`, mounted as the `graphics/` submodule:
the GUI assets plus `graphics/original_levels.py` (the root `original_levels.py` only re-exports it).

```bash
git submodule update --init   # needs read access to the private repo
```

Without access, rebuild everything from the SWF as below, then commit the result inside
`graphics/` (it is its own git repo).

The game is **Talesworth Adventure Ep.1 – Quest for the Dragon's Hoard** (Sean "jinxology" Gailey).
Use the **Armor Games build**: its character IDs match the file names used by `gui.py`
(`400_arrowShooter.png`, `421_loot.png`, ...). The Newgrounds build has the same 33 levels,
but every character ID is shifted by +2.

| File | Source |
|---|---|
| `swf/talesworth-adventure-5760_armorgames.swf` (586 442 bytes) | https://cache.armorgames.com/files/games/talesworth-adventure-5760.swf (page: armorgames.com/play/5760) |
| `swf/talesworthAdventure_QftDH.swf` (589 518 bytes, not used) | https://uploads.ungrounded.net/533000/533264_talesworthAdventure_QftDH.swf |

## Tools
- Java: `brew install openjdk`
- JPEXS Free Flash Decompiler 26.6.0: `ffdec_26.6.0.zip` from
  https://github.com/jindrapetrik/jpexs-decompiler/releases, unzipped into `~/tools/ffdec`

```bash
JAVA=/opt/homebrew/opt/openjdk/bin/java
FFDEC="$JAVA -Djava.awt.headless=true -jar $HOME/tools/ffdec/ffdec-cli.jar"
SWF=flash_decompress/swf/talesworth-adventure-5760_armorgames.swf

# scripts, images, shapes, sprites, texts
$FFDEC -export script,image,shape,sprite,text,binaryData flash_decompress/export $SWF
# floor tile (floor01_01MC, frame 1) as SVG
$FFDEC -format sprite:svg -selectid 202 -export sprite /tmp/floor $SWF
cp /tmp/floor/DefineSprite_202_floor01_01MC/1.svg flash_decompress/export_floor/1.svg

python3 flash_decompress/extract_levels.py \
    flash_decompress/export/scripts/customClasses/UI/GameContainer.as graphics/original_levels.py
python3 flash_decompress/build_graphics.py
```

## Where things are in the AS code
- Levels: `customClasses/UI/GameContainer.as`, `LoadMapData()`: 33 `this.maps.push("...")` calls, in game order.
- Tile ID -> graphic name: `customClasses/Data/TileData.as` (big `switch` on `tileID`).
- Questy / boulder / arrow behaviour: `customClasses/Data/AnimatedTileData.as`.

## Level content not supported by the Python engine yet
| Level | What is missing |
|---|---|
| 19, 25, 30 (Bonus Rooms) | No nextMap tile; the goal is a treasure chest (icon 147). `load_as3_level` crashes |
| 22, 32 | Rogue / thief (animated tile 243) |
| 26, 30 | 4-way arrow (arrow ID 52, `dirArrow4WayMC`): turns right relative to the current heading; read as a fixed direction today |
| 33 The Dragon's Domain | Dragon (animated 247), magic sword (icon 174), 8 treasure chests, no nextMap |
| 18, 24, 29 | Decorative bonus-room signs (148/149), ignored, harmless |
| all with gems | Gems are emerald (130), ruby (131) or sapphire (132); the GUI draws them all with `183.png` (emerald) |
