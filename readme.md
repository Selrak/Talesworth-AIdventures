This project will focus on both recreating the game Tales Worth Adventure (the flash 2D version where the hero is Questy that moves through a maze in each level. As the player you lay down items in the and maze press "Go!". The items influence Questy's movement and the player aims to complete the level by having Questy collect all Gems and the door key and traverse the exit door.  This might involve activating levers to open intermediary doors and pick up axes to kill enemies, as well as avoiding pitfalls and arrow traps. The overall world layout is a 2D grid with square cells containing at most one item. The user places gold bags that attract Questy's attention and one-way doors that close forever after Questy has walked through them.
We shall first recreate the game with very basic graphics, then shall train an AI to play the game on its own.

I am using VSCode 1.106.3 (user setup) on commit bf9252a2f.

The GUI has a << and a >> button. These slow down and accelerate the general play speed (which impacts everything - how many grid cells Questy, boulders, arrows traverse per second, and anything else that feels related.).
The Gui has a "$ x <n>" button, indicating how many $ the player may still place (<n> provides the current number). When the button is clicked the mouse the mouse changes to $ and when moved over a grid in the level, places a $ in the middle of that grid and decreases the counter. The mouse only goes back to normal if the counter reaches zero.
The Gui has another " <up arrow in a box> x <n>" button that does the same as the $ button except it places an arrow in a box in the grid cell (and decreases the counter, as with the other button).

The level is a 2D grid of cells. Cells have four sides : up, down, left and right. This allows to retrieve a cell's neighbor(s) in the 2D grid. Some sides lead to no neighbor (for cells on the border of the grid). Sides are open or closed. Cells may contain items and stuff. If Questy enters a cell with an item in it, the item is picked up. 

Levels contain :
- Walkable cells where Questy can walk. On these cells, other items may be found or placed. These cells have two types of sides : walkable and unwalkable. A walkable side must be connected to a walkable cell (this is always true in the levels I will provide), an unwalkable side must always be connected to an unwalkable cell. Questy can enter and exit the cell from any walkable side (including the same one if turning around, e.g. "dead end" walkable cell with three unwalkable sides). If at loading, a walkable cell has exactly three walkable sides then it has a "priority" info which tells which side Questy will exit the cell by if it enters from the open side whose opposite side is closed (there is only one such side). The "priority" info is either "right" (next side counter-clockwise, Questy turns clockwise) or "left" (next side clockwise, Questy turns counter-clockwise).
- Unwalkable cells where Questy can't go, nor items be found or placed.
- Pit cells : Can be entered from any side (all sides are open). If Questy enters, he dies in horrible sufferings and the level is reset.
- The start cell : a unique walkable cell where Questy is placed when running the reset method (either just after loading the level, or when he dies, or when pressing the "Reset" button). The start cell has three closed sides and one open side. Items may not be placed on this cell.
- The finish cell : A unique walkable cell with two open sides that are opposite each other. It is located on the border of the grid (at least one side has no neighbor). It has an open side called the finish side. The finish side has no neighbor cell in the grid. If the finished is traversed by Questy, the level is finished successfully. Items may not be placed on this cell.
- The gate cell : a unique cell with a gate in it. The cell is walkable if Questy has the gate key. Else it is unwalkable.
- The gate key : a unique cell in the level that contains the gate key. This cell is therefore both walkable and otherwise empty (e.g. not a pit or anything else).
- A pair of death trap cells : the step plate and the firing hole cell. The step plate cell is walkable and cannot receive items - neither at load nor by later placement. When stepping on it the firing hole cell fires the arrow. The firing hole cell is a walkable cell that can accept objects. One of the 4 sides is permanently closed and marked as the firing side. When Questy steps on the step plate in the step plate cell, an arrow is fired from the center of the firing hole cell in the direction opposite of the firing side : if left then right, etc. The arrow moves at twice the speed of Questy. If an arrow is ever located in the same cell as Questy he dies. There is at most one death trap per level. If Questy steps multiple times on the plate (exits and reenters the step plate cell) multiple arrows are fired.
- Pairs of doors + levers. Doors are not the gate. Doors are cells that are either open and thus walkable or closed and not walkable. They all begin closed at level startup. Walking on a lever cell toggles the door status between open and closed (lever cells are always walkable). Doors + lever always come in pairs, recognized by a common color on the display. Neither door not lever cells accept items.
- Pairs of troll + axe cells : recognized to belong to the same pair by their color. When walking on an axe cell, Questy picks up the axe from that cell. If he already has an axe then he drops it back at this cell, as he can only hold one axe at a time (they are very heavy axes probably). When walking on a troll cell, if the troll is alive : if Questy has got the corresponding axe from the troll+axe pair then the troll is killed forever (until reset), it visually disappears from the cell and the cell becomes simply walkable. If Questy does NOT have the corresponding axe (either no axe at all or another axe) then the troll kills him and eats his penis for a meal then the game is reset (Questy having died). If the troll is already dead then the troll cell becomes simply walkable? Upon reset all trolls are set to alive.

Possible colors for pairs (troll+axe, door+lever) are the usual 6 : magenta, cyan, yellow, red, green, blue. Order for trolls is GRBYCM and for doors the reverse.

Game dynamicsaaaa
Let's say that Questy enters the current cell by side A.
- If the cell only has side A open : Questy turns around and exits the current cell by side A.
- If the cell has exactly two sides open : Questy exits the current cell by the only other open side that isn't A.
- If the cell has exactly 3 sides open : Questy follow the "priority" info of the cell.
- If the cell has 4 sides open : Questy exits the cell by the opposite side of A. Here are the correspondences : left <-> right and up <-> down. (<-> is a reflexive relationship between two sides that denotes that they are "opposite" of each other. If Questy enters a 4-open-side cell by one member of the relation then he exits by the other.
- Any other case is an error.
(Note : It follow from these dynamics that if Questy enters the finish cell then he will exit it by the finish side and finish the level. Also the finish cell is always traversed straight, no turn - since the two open sides are opposite each other.)
At the start, when clicking GO! (Questy being necessarily in the start cell - since Go! is only active after having run the reset method and is instantly rendered inactive/disabled when pressed), Questy exits the start cell by its only open side.

Level files can be loaded from the hard drive.

The level files contain a rectangle of slots (some number of lines, each line with the same number of slot - else error). A slot is composed of four characters : a letter that tells which cell type we are dealing with, a character to denote an identifier when referring to cells that come in pairs (or a space if that cell type doesn't come in pairs), a digit denoting which side the firing hole is on for firing hole cells (else a space), and a space. The list of possible cell characters is :
- X for unwalkable cell
- O or . for a walkable cell
- S for the start cell
- F for the finish cel
- G for the gate cell
- K for the cell with the gate key in it.
- For cells with 3 open sides, if arriving from the side opposite of the only closed side :
    - R : "priority" is right
    - L : priority is left
- P for step plate cells; Pn is the step plate cell of the death trap number n
- H for firing hole cells; Hnm is the firing hole of death trap number n. The firing hole is located on side m of the firing hole cell, m with m = 1 for down and then m counting up as sides are considered clockwise.
- T for troll cells; Tn is the troll cell of troll-axe pair number n.
- A for axe cell; An is the axe cell of the troll-axe pair number n.
- D for door cells; Dn is the door cell of the door-level pair number n.
- E for lever cells; En is the lver cell of the door-lever pair number n.

These characters will be used as shorthand everywhere else (e.g. X for an unwalkable cell).
The method to load a level is called at app startup if the app python script receives an argument to that effect (else the default level is loaded : it's just : SF - no need for a file as it can be hardcoded in code). The openness of each side of each cell can be deduced by looking at the neighbors connected to each side : no neighbor or X means a closed side, else it's open.