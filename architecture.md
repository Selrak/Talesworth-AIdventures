# Architecture

Vue d'ensemble du code. Pour le détail : règles du jeu et format des niveaux dans
[readme.md](readme.md), algorithme génétique dans [genetic_solver_spec.md](genetic_solver_spec.md),
code et données d'origine dans [flash_decompress/README.md](flash_decompress/README.md).

## Les modules

```mermaid
graph TD
    DATA["graphics/ (sous-module privé)<br>images + original_levels.py"] --> LEVEL
    LEVEL["level.py<br>niveau → MapData"] --> ENGINE["engine.py<br>règles du jeu, GameEngine"]
    ENGINE --> GUI["gui.py<br>jouer et voir"]
    ENGINE --> BENCH["bench_solver.py<br>mesurer"]
    SOLVER["genetic_solver.py<br>chercher une solution"] --> GUI
    SOLVER --> BENCH
    LEVEL --> SOLVER
    DATA --> GUI
    BENCH --> RES["bench_results/*.json"] --> PAGE["bench_progress.py<br>page de progression"]
```

| Fichier | Rôle | Ne fait pas |
|---|---|---|
| `level.py` | Lit un niveau d'origine (`load_as3_level`) ou un fichier texte (`load_level_from_file`) et produit un `MapData` : grille de `GridTileData`, index des objets, stock de sacs et de grilles | Aucune règle de jeu |
| `engine.py` | `GameEngine` : pose des objets, déroulé d'une partie, victoire ou défaite | Aucun affichage, aucun hasard |
| `gui.py` | `GameGUI` (Tkinter) : dessin, clics, vitesse, lancement du solveur, `gui_config.json` | Aucune règle de déplacement |
| `genetic_solver.py` | `GeneticSolver` : propose des poses et les note d'après le rapport du moteur | `GeneticSolver` ne connaît pas le moteur : sa classe lui est passée en paramètre |
| `bench_solver.py` | Rejoue le solveur N fois par niveau, avec des graines fixes | |
| `test_engine_rules.py` | Tests des règles vérifiées dans le code d'origine | |
| `original_levels.py` | Simple relais vers `graphics/original_levels.py` | |
| `flash_decompress/` | Scripts qui reconstruisent images et niveaux depuis le SWF | Inutile pour jouer |

## Le moteur

**Deux cartes.** `_original_map_data` n'est jamais modifiée ; `map_data` est la copie de travail, que
la partie transforme (portes, grilles, ogres). `reset_level` repart de l'originale et repose les
objets du joueur.

**Trois façons de l'utiliser :**
- pas à pas (GUI) : `request_loot_placement` / `place_gate`, puis `start_simulation`, puis `tick` ;
- d'un coup (solveur) : `simulate_run(plan)` joue toute la partie et renvoie un rapport (`success`,
  `gem_collected`, `event_log`, `path_history`, `cause_of_death`…) ;
- remise à zéro : `reset_level`.

Le moteur est **déterministe** : même pose, même partie. Le solveur en dépend pour mettre ses
simulations en cache, et `simulate_run` pour arrêter une partie dès qu'un état se répète
(`_state_signature`). **Tout nouvel état qui influence la suite doit donc entrer dans cette
signature**, et toute case modifiable dans `_mutable_tile_positions`, sinon la remise à zéro rapide
l'oublie.

### Un tick

Un tick = le temps de parcourir une case (3 cases pour une flèche). Dans l'ordre, `tick` :

1. fait rouler les rochers, puis vérifie s'ils écrasent quelqu'un ;
2. fait avancer les flèches, case par case, et leurs collisions ;
3. tire les flèches de la dalle que Questy quitte ;
4. déplace le voleur, puis Questy, dans la direction choisie ;
5. applique les effets des cases atteintes (levier, grille, clé, sac…).

La direction est choisie par `_check_loot_distraction` (sac visible le plus proche), sinon par
`_choose_direction` (tout droit, flèche au sol, droite, gauche, demi-tour).

Questy seul choisit au début de son pas. Avec un rocher ou un voleur, l'ordre compte : `_settle`
applique les effets et fait choisir chacun à tour de rôle, en fin de tick, dans l'ordre du jeu
d'origine.

### Écart avec l'original

Le jeu Flash n'a pas de tick : tout glisse image par image (9 images par case à la vitesse par
défaut). Les déplacements coïncident, mais les collisions de l'original suivent le contact réel des
dessins, alors que le moteur compare des cases. Voir « Collisions » dans
[flash_decompress/README.md](flash_decompress/README.md).

## Le solveur

Un **génome** est une liste de poses : `{'type': 'LOOT' ou 'GATE', 'r': …, 'c': …}`. À chaque
génération, le solveur simule les génomes encore inconnus, les note (`_calculate_fitness`), puis
sélectionne, croise et mute. Il s'arrête dès qu'une pose gagne, avec la gemme si elle est accessible.

- **Depuis le GUI** : `solve()` tourne dans un thread et répartit les simulations sur des processus
  (`multiprocessing.Pool`). Ce thread ne touche jamais à Tkinter : il dépose ses messages dans une
  file, lue toutes les 50 ms par l'interface.
- **Depuis le benchmark** : un essai par processus, simulations en série. Le temps mesuré est du
  temps CPU.

Réglages dans `genetic_solver_config.json` ; les variables d'environnement `GA_*` ne servent qu'aux
expériences.

## Données du jeu

Images et niveaux ne sont pas à nous : ils vivent dans un dépôt **privé**, monté en sous-module dans
`graphics/`. Ne jamais les committer dans ce dépôt public. Pour les modifier : commit et push dans
`graphics/` d'abord, puis commit du nouveau pointeur ici.

Restent locaux (ignorés par git) : `gui_config.json`, `genetic_solver_last_run.log`, le SWF et sa
décompilation.

## Commandes

```bash
python gui.py                 # jouer (--last : reprendre la dernière session)
python test_engine_rules.py   # tests des règles
python bench_solver.py --levels 15,28 --trials 30
python level.py --convert 5   # exporter un niveau d'origine en fichier texte
```

## Où intervenir

| Pour… | Modifier |
|---|---|
| une règle du jeu | `engine.py`, avec un test, puis remesurer les niveaux touchés |
| un nouveau type de case | `level.py` (les deux lecteurs, `save_level_to_file`), `engine.py`, `GameGUI.draw_map` |
| le solveur | `genetic_solver.py`, 30 essais par niveau avant de décider, résultat noté dans la spec |

Non pris en charge : les salles bonus (19, 25, 30) et le dragon (33).
