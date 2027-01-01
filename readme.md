See [architecture.md](architecture.md) for how the code is organised.

This project will focus on both recreating the game Tales Worth Adventure (the flash 2D version where the hero is Questy that moves through a maze in each level) from the ActionScript codebase (retriewed by decompressing the original SWF file and stored in flash_decompress/scripts_no_assets_filtered). As the player you lay down items in the maze and press "Go!". The items influence Questy's movement and the player aims to complete the level by having Questy collect all Gems and the key and traverse the nextMap tile. This might involve having Questy activate levers to open intermediary doors and pick up axes to kill enemies, as well as avoid pitfalls and arrow traps. The overall world layout is a 2D grid with square tiles containing at most one item. The user places loot bags (or loot, or LB) that attract Questy's attention, and one-way gates (or OWG)  that close forever after Questy has walked through them.
Loot bags and one-way gates may not be placed on the same tile. We shall first recreate the game with very basic graphics, then shall train an AI to play the game on its own.

 The levels are not mazes in that it is difficult to find the right path from start to finish. They are puzzles rather, in the sense that loot + OWG placement is all important, but also limited, and items have to be picked up by Questy (the key, one per level, and if the payer estimates that Questy must go through an ogre or hobgoblin then he might want to have Questy pick up the corresponding axe, knowing that questy can only hold one axe at a time (or have a boulder or arrow kill the ogre, or avoid the ogre entirely ...). Also boulders roll around and arrows are shot when stepping on plates, and both and threaten Questy so measures have to be taken to avoid them. Also doors may be in the way and can be opened with levers - but doors also block boulders and arrows which can be good in some situations. But also arrows and boulders kill ogres ... also Questy can enter infinite loops and never finish an episode ...

I am using VSCode 1.106.3 (user setup) on commit bf9252a2f.

The GUI has a << and a >> button. These slow down and accelerate the general play speed (which impacts everything - how many grid tiles Questy, boulders, arrows traverse per second, and anything else that feels related.).
The Gui has a "$ x <n>" button, indicating how many loot bags the player may still place (<n> provides the current number). When the button is clicked the mouse changes to $ and when moved over a grid in the level, places a loot bag in the middle of that grid and decreases the counter. The mouse only goes back to normal if the counter reaches zero.
The Gui has another " <up arrow in a box> x <n>" button that does the same as the $ button except it places a one-way gate in the grid tile (and decreases the counter, as with the other button).

The map is a 2D grid of tiles. Tiles have four sides: up, down, left and right. This allows to retrieve a tile's neighbor(s) in the 2D grid. Some sides lead to no neighbor (for tiles on the border of the grid). Sides are open or closed. Tiles may contain items and stuff. If Questy enters a tile with an item in it, the item is picked up. 

Levels contain:
- Walkable tiles where Questy can walk. On these tiles, other items may be found or placed. These tiles have two types of sides: walkable and unwalkable. A walkable side must be connected to a walkable tile, an unwalkable side must always be connected to an unwalkable tile. Questy can enter and exit the tile from any walkable side (including the same one if turning around, e.g. "dead end" walkable tile with three unwalkable sides). If at loading, a walkable tile has exactly three walkable sides then it has an "arrowTile" info (priority) which tells which side Questy will exit the tile by if it enters from the open side whose opposite side is closed. The "arrowTile" info is either "right" (next side counter-clockwise, Questy turns clockwise) or "left" (next side clockwise, Questy turns counter-clockwise).
- Unwalkable tiles where Questy can't go, nor items be found or placed.
- Pit tiles: Can be entered from any side (all sides are open). If Questy enters, he dies in horrible sufferings and the level is reset.
- The start tile: a unique walkable tile where Questy is placed when running the reset method (either just after loading the level, or when he dies, or when pressing the "Reset" button). The start tile has three closed sides and one open side. Items may not be placed on this tile.
- The nextMap tile (Finish): A unique walkable tile with two open sides that are opposite each other. It is located on the border of the grid. It has an open side called the finish side. The finish side has no neighbor tile in the grid. If the nextMap tile is traversed by Questy, the level is finished successfully. Items may not be placed on this tile.
- The gate tile: a unique tile with a locked gate in it. The tile is walkable if Questy has the key. Else it is unwalkable.
- The key: a unique tile in the level that contains the key. This tile is therefore both walkable and otherwise empty (e.g. not a pit or anything else).
- A pair of death trap tiles: the plate and the shooter tile. The plate tile is walkable and cannot receive items - neither at load nor by later placement. When stepping on it the shooter tile fires the arrow. The shooter tile is a walkable tile that can accept objects. One of the 4 sides is permanently closed and marked as the firing side. When Questy steps on the plate in the plate tile, an arrow is fired from the center of the shooter tile in the direction opposite of the firing side. The arrow moves at twice the speed of Questy. If an arrow is ever located in the same tile as Questy he dies. There is at most one death trap per level.
- Groups of lever doors + levers. Lever doors are tiles that are either open and thus walkable or closed and not walkable. They all begin closed at level startup. Walking on a lever tile toggles the status of all doors of the group between open and closed (lever tiles are always walkable). Doors + lever always come in groups, recognized by a common color on the display. Neither door nor lever tiles accept items.
- Groups of ogre and axes : tiles with ogres and tiles with axes. Recognized to belong to the same group by their color. When walking on an axe tile, Questy picks up the axe from that tile. If he already has an axe but of another color, then he drops the axe of the other color at this tile, as he can only hold one axe at a time. When walking on an ogre tile, if the ogre is alive: if Questy has got an axe from the same group (with the  corresponding color) then the ogre is killed forever (until reset), it visually disappears from the tile and the tile becomes simply walkable. If Questy does NOT have an axe of the corresponding color then the ogre kills him.

Possible colors for groups (ogre+axe, door+lever) are the usual 6: magenta, cyan, yellow, red, green, blue. Order for ogres is GRBYCM and for doors is Magenta, Yellow, Cyan, Blue, Red, Green. In the original game, there are only green enemies (called ogres) and red enemies (called hobgoblins) but in this clone we'll allow for more than just that and call them all ogres.


Game dynamics:
Loot bags: Questy is lured by the closest bag he can see in a straight line. If several are equally close, he keeps going when one of them is straight ahead, otherwise he follows the tile's arrow (no arrow: normal movement).
Arrows and boulders: an arrow that hits a boulder is lost, the boulder keeps rolling.
Someone walking onto an arrow's tile is hit, and a boulder rolling onto an arrow stops it.
Arrows never pass the main gate, even once Questy has the key.
A boulder flips a lever, fires a plate or shuts a one-way gate when it arrives on the tile. When Questy and a boulder (or the thief) arrive at the same time, the one that turned or set off most recently acts and chooses first; one that had been walled in always comes after the others.
The thief (levels 22 and 32) moves like Questy, at the same speed, and is lured by loot bags. He takes bags and gems, flips levers, shuts one-way gates and removes plates without firing them. He cannot use the key or an axe. Pits, ogres, arrows and boulders kill him; Questy and he do not hurt each other. In level 22, the GUI remembers whether he was dead when Questy reached the gate (last win): if he survived, he is back in level 32, takes the gem on his second step and can escape through a side door; if he died, he is gone and the one-way gate to that door is shut.
Questy (or the thief) walled in on all sides waits for a door to open.
Rules checked against the original code are covered by test_engine_rules.py.

Questy decides his next move based on the *current* state of his neighboring tiles. He does not store a predefined path; he reacts to the world step-by-step.

1.  **Check Neighbors:** Upon entering a tile, Questy looks at the four adjacent tiles (Up, Down, Left, Right).
2.  **Filter Valid Exits:** He identifies which neighbors are "walkable". A neighbor is NOT walkable if:
    * It is a Wall (unwalkable type).
    * It is a Lever Door that is currently closed.
    * It is a Gate and Questy does not have the Key.
    * It is a One-Way Gate that has already shut (blocked).
3.  **Determine Move:**
    * **Dead End:** If only one neighbor is walkable (the one he came from), he turns around.
    * **Corridor:** If two neighbors are walkable, he continues forward (avoiding the tile he just came from).
    * **T-Junction (3 walkable neighbors) or "arrow tiles":** If Questy arrives tom teh "stem" of the T, and has a choice to go left or right, he checks the arrow direction and prioritizes this direction. If he arrives from either branch he continues straight if possible, else takes the turn.
        * (If no arrow is present or he enters from the side, he defaults to straight).
    * **Crossroads (4 walkable neighbors):** He moves straight ahead.

Level files can be loaded from the hard drive.
The list of possible tile keys is:
- X for unwalkable tile
- . for a walkable tile
- S for the start tile
- F for the nextMap tile
- * for a pit tile
- G for the gate tile (locked)
- K for the tile with the key in it.
- For arrow tiles:
    - Zx: "arrowTile" is x, where x is one of n, s, e, w (north, south, east, west). These tiles are always walkable.
    - Zxr: 4-way arrow; Questy (or a boulder) facing a wall with both sides open turns right relative to its heading. x is only used to break ties between equally close loot bags.
- P for plate tiles; Pn is the plate tile of the death trap number n
- H for shooter tiles; Hnm is the shooter of death trap number n. The shooter is located on side m, where m is one of n, e, s or w, and therefore fires in the opposite direction.
- T for ogre tiles; ogre Tn is killed by any axe in group n.
- A for axe tile; axe An kills any ogre in group n.
- D for lever door tiles; door Dn is toggled by any lever in group n.
- E for lever tiles; level En toggles any door in group  n.
- B for boulders, Bx with x = n, e, s, w standing for north, east, south, west : this boulder starts to roll in the x direction.
- → for OWGs (shut at the start); →o for one that starts open
- R for the thief, Rx with x = n, e, s, w: the direction he starts in
- V for the side door the thief escapes through

Levels are described programatically in level.py where they can also be loaded from files that are parsed according to this key above. level.py also allows to load the original levels from the game (stored in memory there).
The game logic runs in engine.py, which can fully run one level given any loot bags / one way gates placements.
The file gui.py provides a GUI for engine.py.