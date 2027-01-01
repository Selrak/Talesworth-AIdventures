# Spécification du solveur génétique (`genetic_solver.py`)

Ce document décrit chaque choix de l'algorithme génétique selon trois axes :
**1. Méthode** (ce que fait le code), **2. Justification** (ce que ça apporte à la résolution),
**3. Risques / prix à payer**.

Règle de rédaction : toute justification ou tout risque **non mesuré** est marqué *(hypothèse)*.
Quand une mesure du benchmark (`bench_solver.py`, 10 essais par niveau) confirme ou infirme un
point, la mention *(hypothèse)* est remplacée par les niveaux où l'effet a été observé.

Définitions utilisées par le benchmark :
- **Niveaux valides** : les 33 niveaux originaux sauf 19, 25, 30, 33 (pas de sortie : coffre / dragon),
  soit 29 niveaux. Les mesures antérieures au voleur en comptent 27 (sans 22 ni 32).
- **Résolu** : le solveur renvoie un génome gagnant (sortie atteinte **et** gemme ramassée si le
  niveau en a une).
- **Générations** : nombre de générations évaluées (indice de la génération gagnante + 1). Un échec
  compte pour le plafond (`generations` de la config, 2000) et le taux d'échec est publié à part.
- **Limite de temps** : un essai qui dépasse 60 s **de temps CPU de son processus** est aussi un échec
  (`--time-limit 60`, valeur par défaut du benchmark). Le temps CPU ne compte ni la mise en veille de
  la machine, ni l'attente quand les cœurs sont saturés. (R0 et M1 ont été jugés en temps réel ; un
  benchmark pendant lequel le Mac s'est mis en veille a montré 10 essais arrêtés ensemble à 312 s
  pour 12 générations, d'où le passage au temps CPU à partir de M3.) La référence a été mesurée sans
  limite, puis recalculée avec la règle des 60 s à partir des temps enregistrés.
- **Coût** : nombre de simulations (générations × population) et temps réel. Un gain en générations
  obtenu seulement en gonflant la population n'est pas accepté.
- **Cible principale (à partir de M6)** : pour chaque niveau, au moins 9 essais sur 10 terminés en
  moins de **5 s dans le GUI**. Le GUI répartit les simulations sur les 10 cœurs ; mesuré sur 10 essais
  rejoués avec les mêmes graines (générations identiques), le temps GUI vaut 0,15 à 0,27 fois le temps
  CPU mono-cœur du benchmark : on retient 0,2, soit **25 s CPU** dans le benchmark. Indicateur : le
  9e essai le plus rapide sur 10 (un échec compte pour l'infini) ; on compte les niveaux sous 25 s.
  La moyenne en générations reste un indicateur secondaire. Raison : le bouton du GUI doit répondre
  vite pour la personne qui joue ; une moyenne mélange les niveaux et ne voit pas les longues attentes.
- **Statistique** : les résultats sont bimodaux (un essai réussit vite ou jamais) et tronqués (échec
  = plafond), donc moyenne et écart type sont dominés par le nombre d'échecs ; avec 10 essais, l'erreur
  type d'une moyenne de niveau difficile est d'environ ±280 générations. On juge un progrès au nombre
  d'essais sous le seuil plutôt qu'à des tests supposant des lois normales.

---

## 0. Vue d'ensemble

Le problème : choisir des cases pour un inventaire fixe d'objets (N sacs de butin `LOOT`, M portes à
sens unique `GATE`) tel que la simulation déterministe du moteur (`engine.GameEngine.simulate_run`)
se termine par une victoire (et la gemme si présente). L'espace de recherche vaut environ
`P^(N+M)` où `P` est le nombre de cases plaçables (de l'ordre de 40 à 90), donc jusqu'à ~10^20 pour
les gros inventaires (niveau 21 : 10 sacs).

Boucle par génération : évaluer toute la population (simulation) → calculer la fitness → trier →
adapter la mutation / déclencher un cataclysme → garder les élites → produire les enfants par
tournoi + croisement + mutation.

---

## 1. Représentation (génome)

**1. Méthode.** Un génome est une liste de longueur fixe `N+M`, un gène par objet de l'inventaire,
dans l'ordre `LOOT…LOOT, GATE…GATE`. Chaque gène = `{'type', 'r', 'c'}`. Les positions sont tirées
dans `walkable_tiles` : cases `walkable` hors départ, sortie, grille et clé. Deux gènes peuvent
pointer la même case ; au placement, le moteur refuse silencieusement le second objet (case déjà
occupée), qui est donc perdu pour la simulation.

**2. Justification.**
- Longueur fixe et ordre fixe des types : le croisement gène à gène reste toujours valide (un enfant
  a exactement l'inventaire du niveau) *(hypothèse)*.
- Les collisions permettent implicitement « de ne pas utiliser » un objet, ce qui est parfois
  nécessaire (solutions utilisant moins d'objets que l'inventaire) *(hypothèse)*.

**3. Risques / prix.**
- `walkable_tiles` n'exclut pas les cases de départ des rochers, que le moteur refuse : des gènes
  sont gaspillés *(hypothèse)*.
- Le filtre teste aussi un type `'arrow'` qui n'existe pas (code mort sans effet).
- Symétrie : les sacs sont interchangeables, donc `k!` génomes différents codent le même placement.
  Le croisement uniforme mélange des positions de sacs « sans rapport », et une bonne combinaison
  peut être cassée *(hypothèse)*.
- Une collision gaspille un objet de façon invisible : le génome semble utiliser N objets mais n'en
  pose que N-1 *(hypothèse)*.

## 2. Initialisation

**1. Méthode.** `_init_population` : chaque gène reçoit une case uniforme dans `walkable_tiles`.

**2. Justification.** Couverture uniforme de l'espace, aucun biais a priori *(hypothèse)*.

**3. Risques / prix.** Aucune connaissance du niveau (chemin de Questy, cases visibles depuis le
trajet). Sur les grands niveaux, la plupart des placements initiaux sont hors du trajet et
n'influencent rien : population initiale peu informative *(hypothèse)*.

## 3. Évaluation (simulation)

**1. Méthode.** Chaque génome est joué en entier par `evaluate_genome_worker` : nouveau
`GameEngine` (copie profonde de la carte), `simulate_run(plan, max_ticks=1000)`, rapport (succès,
pas, cause de mort, gemme, cases uniques, distance finale à la sortie, clé, objets déclenchés,
journal d'événements). Par défaut (GUI), un `multiprocessing.Pool` évalue la population en
parallèle. `solve(parallel=False)` évalue en série (utilisé par le benchmark, qui parallélise les
essais à la place).

*Modification M1 — détection de boucle.* `simulate_run` mémorise à chaque tick une signature
complète de l'état (position, directions et inventaire de Questy, haches, sacs actifs, gemme,
rochers, flèches, état des portes / portes à sens unique / ogres / haches). Si une signature se
répète, la partie est une boucle infinie (moteur déterministe) : arrêt immédiat, rapporté comme un
timeout (`Exceeded max ticks (infinite loop detected)`).

**2. Justification.** La simulation est la vérité terrain : déterministe, exacte, elle n'impose
aucun modèle approché du jeu. Le parallélisme exploite tous les cœurs dans le GUI *(hypothèse)*.
- M1 : une partie en boucle était simulée jusqu'à 1000 ticks pour rien. Observé : 357 boucles sur
  1 080 génomes aléatoires (tous niveaux valides), simulations ×3,1 plus rapides, fitness identique
  (hors nouveauté) sur les 1 080 ; générations identiques essai par essai sur les 236 essais résolus
  en moins de 60 s avant et après ; temps total des essais résolus ×1,30 plus court. Gains les plus nets là où les boucles
  dominent : simulations par seconde ×2,5 au niveau 28, ×1,9 au niveau 27, ×1,25 au niveau 21.

*Modification M3 — copies rapides.* `MapData.__deepcopy__` ne recopie que ce qu'une partie peut
modifier (les cases, attribut par attribut, et les conteneurs) et partage les valeurs immuables ; les
génomes sont copiés gène par gène (`dict(g)`) au lieu de `copy.deepcopy`.

- M3 : la copie profonde générique de la carte (2 par génome évalué) dominait le coût d'une
  simulation. Observé : rapports identiques sur 1 080 simulations aléatoires, simulations ×4,3 plus
  rapides ; générations identiques sur les 236 essais comparables à M1 ; ~1 100 simulations par
  seconde CPU (médiane, contre ~250 à 450 par seconde réelle dans R0/M1 sur les niveaux 21, 27, 28).
  Les essais qui tiennent désormais dans 60 s : niveaux 17, 23, 29 (0 % d'échecs au lieu de 10 à
  40 %), 18 (10 % au lieu de 30 %), 21 (50 % au lieu de 80 %), 27 (70 % au lieu de 100 %).

**3. Risques / prix.**
- Coût de l'algorithme : chaque évaluation copiait 2 fois la carte en profondeur (`__init__` +
  `reset_level`) et simule jusqu'à 1000 ticks. Confirmé : la copie générique dominait (M3 : ×4,3 sur
  les simulations). Les 2 copies restent payées (copies rapides) ; en supprimer une est encore possible.
- M3 : `MapData.__deepcopy__` suppose que seules les cases et les conteneurs listés sont modifiés
  pendant une partie ; un futur attribut mutable ajouté à `MapData` devra y être ajouté.
- M1 : le journal d'événements d'une partie en boucle est tronqué au premier cycle, ce qui change sa
  signature de nouveauté (§5), donc les tirages aléatoires suivants et toute la trajectoire de
  l'algorithme. Observé au niveau 27 (essai 8 sans limite de temps : 96 → 262 générations) ; aucun
  effet sur les 236 essais comparables des autres niveaux. Le
  calcul de signature coûte un peu à chaque tick, compensé par l'arrêt anticipé.
- Le `Pool` envoie `level_data` (MapData complet) et la classe moteur pour **chaque** génome : la
  sérialisation peut coûter autant que la simulation sur les niveaux faciles *(hypothèse)*.
- Démarrage du `Pool` (~0,3-0,7 s, mode spawn sur macOS) à chaque appel de `solve()` : mesuré dans
  le GUI (niveau 1 résolu en ~0,4 s, quasi entièrement du démarrage).
- `max_ticks=1000` ici, alors que la fitness raisonne sur 2000 pas (voir §4) : incohérence sans
  effet tant qu'aucune solution ne dépasse 1000 pas *(hypothèse)*.

## 4. Fonction de fitness

**1. Méthode.** `_calculate_fitness(report, is_novel)`, par paliers :

| Palier | Condition | Points |
|---|---|---|
| Succès | `success` | 100 000 + (2000 − pas), +5000 si gemme ramassée (niveau à gemme) |
| Clé | clé en poche (même mort ensuite) | +50 000 |
| Timeout | boucle infinie (`Exceeded max ticks`) | −10 000, et aucun bonus d'événement |
| Kills | `KILLED`/`DESTROYED` dans le journal | +5000 chacun, max 5 |
| Dalles | `TRIGGERED_PLATE` | +1000 chacune, max 3 |
| Portes | `OPEN_DOOR` | +2000 chacune, max 3 |
| Nouveauté | signature d'événements jamais vue | +2000 |
| Exploration | cases uniques visitées | +50 par case |
| Économie | objets déclenchés | −50 par objet |
| Distance | hors timeout : distance de Manhattan finale à la sortie | +(100 − d) × 5 |
| Gemme | gemme ramassée (hors succès) | +2000 |

**2. Justification.**
- Paliers très séparés : tout succès bat tout échec, et avoir la clé bat tout ce qui ne l'a pas.
  L'ordre lexicographique guide la recherche vers les jalons obligatoires (clé → grille → sortie)
  *(hypothèse)*.
- Les bonus d'événements (ogres tués, dalles, leviers) récompensent les étapes intermédiaires des
  puzzles à mécanismes *(hypothèse)*.
- La pénalité de timeout évite de récompenser les boucles infinies, qui « explorent » beaucoup et
  accumulent des événements. Confirmé par M4 (pénalité retirée) : tout empire aux niveaux 21, 27 et
  28 (échecs 50→60 %, 70→90 %, 70→90 %), alors même que M1 coupe déjà les boucles au premier cycle.
- Distance et exploration donnent un gradient quand aucun jalon n'est atteint *(hypothèse)*.

**3. Risques / prix.**
- La distance de Manhattan ignore les murs : elle peut pousser vers une impasse proche de la sortie
  à vol d'oiseau *(hypothèse)*.
- `DESTROYED` n'est jamais émis par le moteur, et les ogres tués par un rocher ou une flèche ne sont
  pas journalisés : seuls les kills « à la hache » sont récompensés *(hypothèse sur l'impact)*.
- `OPEN_DOOR` est émis à chaque bascule de levier, y compris quand il **ferme** les portes : le bonus
  peut récompenser un mauvais état *(hypothèse)*.
- Le bonus clé (+50 000) écrase tout le reste : une fois la clé prise par toute la population,
  plus de pression vers la grille ou la sortie autre que la distance (±500) *(hypothèse)*.
- Gemme exigée : un succès sans gemme vaut < 105 000 et le solveur continue. Dans un niveau où la
  gemme est sur un détour, la population peut converger vers la sortie directe (≥ 100 000) et ne
  plus jamais explorer le détour *(hypothèse)*.
- −50 par objet déclenché pénalise des solutions qui ont besoin de tous leurs objets (faible
  amplitude) *(hypothèse)*.

## 5. Archive de nouveauté

**1. Méthode.** La signature d'un individu est le tuple de son journal d'événements. Une archive
globale (sur tout le run) retient les signatures vues ; la première apparition d'une signature
rapporte +2000.

**2. Justification.** Favoriser les comportements nouveaux et éviter que la population ne s'enlise
dans une stratégie unique *(hypothèse)*.

**3. Risques / prix.**
- Fitness non stationnaire : un génome élite nouveau à la génération g perd ses +2000 à g+1. Le
  « meilleur courant » peut baisser sans que rien n'ait régressé, ce qui fausse le compteur de
  stagnation *(hypothèse)*.
- Le bonus est accordé au premier individu de la génération qui porte la signature, pas au plus
  méritant *(hypothèse)*.
- Une signature vide (aucun événement) n'est jamais nouvelle ; l'archive n'est jamais purgée
  (mémoire croissante, négligeable sur 2000 générations) *(hypothèse)*.

## 6. Sélection par tournoi

**1. Méthode.** `_tournament_select` : `TOURNAMENT_SIZE` individus (config : 5) tirés **avec remise**
dans la population classée ; le meilleur est copié.

**2. Justification.** Pression de sélection réglable par `k`, robuste aux écarts d'échelle de la
fitness à paliers (seul l'ordre compte) *(hypothèse)*.

**3. Risques / prix.** `k=5` sur 200 individus est une pression forte : convergence rapide vers un
optimum local, perte de diversité *(hypothèse)*.

## 7. Élitisme

**1. Méthode.** Les `ELITISM_COUNT` meilleurs (config : 7) passent tels quels à la génération
suivante.

**2. Justification.** Le meilleur ne peut pas être perdu ; progression monotone du meilleur
(au bruit de la nouveauté près) *(hypothèse)*.

**3. Risques / prix.** Les élites étaient réévaluées chaque génération (simulation à nouveau payée
alors que le moteur est déterministe). Supprimé par M5 (cache), qui évite aussi de resimuler les
enfants identiques à un parent : le gaspillage dépassait les 3,5 % supposés (CPU −13 % au niveau 21,
−11 % au niveau 27).

## 8. Croisement

**1. Méthode.** `_crossover` : uniforme, chaque gène vient de l'un ou l'autre parent avec
probabilité 0,5. Toujours appliqué (pas de taux de croisement).

**2. Justification.** Recombine des positions d'objets indépendantes, utile quand chaque objet
résout une étape distincte du puzzle *(hypothèse)*.

**3. Risques / prix.** Les objets interagissent fortement (un sac change le trajet, donc l'effet de
tous les objets en aval) : le croisement uniforme casse souvent les combinaisons gagnantes
*(hypothèse)*. Voir aussi la symétrie des sacs (§1).

## 9. Mutation

**1. Méthode.** `_mutate` : avec probabilité `current_mutation_rate` (par génome, pas par gène), un
seul gène reçoit une case uniforme dans tout le niveau.

**2. Justification.** Une seule modification à la fois garde la majeure partie d'une bonne
solution ; le tirage uniforme permet des sauts n'importe où *(hypothèse)*.

*Modification M6 — mutation locale (par défaut).* Quand un gène mute, une fois sur deux il va sur
une case plaçable à 2 pas ou moins (distance de Manhattan) de sa position actuelle, sinon sur une
case uniforme comme avant (`GA_MUTATION_MODE=one` pour l'opérateur d'origine).

- M6 : affiner un placement presque bon. Observé : niveau 21 1063,5 → 527,2 (50 → 20 % d'échecs),
  27 1466,9 → 970,6 (70 → 40 %), 28 1420,7 → 855,0 (70 → 40 %), 18 235,8 → 97,2 (10 → 0 %).

**3. Risques / prix.**
- Sans mutation locale, un sac presque bien placé devait retomber exactement sur la bonne case parmi
  ~50-90. Confirmé par M6 (gains aux niveaux 18, 21, 27, 28).
- M6 : moins de sauts lointains. Observé : niveau 29 54,4 → 122,1, 23 105,5 → 131,0,
  15 7,7 → 14,5 ; +2 à +3 générations aux niveaux 12, 14, 24.
- Avec un taux de 0,35, 65 % des enfants ne sont que des recombinaisons des parents : peu de
  nouveauté génétique une fois la population homogène *(hypothèse)*.

## 10. Mutation adaptative

**1. Méthode.** Compteur de stagnation : remis à 0 (et taux remis à `base_mutation_rate`, config
0,35) quand le meilleur de la génération dépasse le meilleur historique. Au-delà de 10 générations
sans progrès, le taux augmente de 0,05 par génération, jusqu'à `max_mutation_rate` (0,8).

**2. Justification.** Exploiter tant que ça progresse, explorer davantage quand ça stagne
*(hypothèse)*.

**3. Risques / prix.** Le compteur dépend du bruit de la nouveauté (§5) *(hypothèse)*.

## 11. Cataclysme

**1. Méthode.** Au-delà de 25 générations de stagnation : on garde les élites et on remplace **tout
le reste** de la population par des individus aléatoires (le message de log dit « bottom 70 % »,
mais le code remplace `POPULATION_SIZE − ELITISM_COUNT` individus). Le compteur repart à 0.

**2. Justification.** Sortir d'un optimum local en réinjectant massivement de la diversité, tout en
gardant le meilleur acquis *(hypothèse)*.

*Modification M7 — redémarrage complet (par défaut, N = 120).* Après 120 générations sans que le
meilleur de la génération ne dépasse le meilleur depuis le dernier redémarrage, toute la population
(élites comprises) est remplacée par des individus aléatoires ; le meilleur global reste mémorisé.

**3. Risques / prix.** Les individus aléatoires sont très en dessous des élites (paliers de
fitness) : le tournoi les élimine en quelques générations et la population reconverge vers les
élites, donc vers le même optimum local. Confirmé indirectement : les échecs sont des enlisements
(distribution bimodale aux niveaux 21, 27, 28) et un redémarrage sans élites les réduit (M7 :
échecs 10 → 4 sur 270, niveau 27 à 0 % d'échecs, niveau 28 de 40 à 10 %).
- M7 : un redémarrage interrompt un niveau qui progresse lentement mais régulièrement. Observé avec
  N = 60 (niveau 29 : 14,8 → 45,1 s, niveau 23 : 24,7 → 30,8 s) ; atténué avec N = 120 (29 : 14,7 s),
  mais le 23 reste juste au-dessus de la cible (36,3 s).

## 12. Arrêt

**1. Méthode.** Succès (fitness ≥ 100 000, `success` vrai, et gemme si le niveau en a une), ou
`GENERATIONS` atteint (config : 2000), ou arrêt utilisateur. Retour : `(génome, génération,
cataclysmes)` ; `génération < GENERATIONS` signifie qu'une solution a été trouvée.

**2. Justification.** Ne jamais accepter un « succès » qui ne vient pas du moteur (la fitness seule
pourrait être gonflée) *(hypothèse)*.

**3. Risques / prix.** Aucun.

## 13. Paramètres (`genetic_solver_config.json`)

| Paramètre | Valeur | Remarque |
|---|---|---|
| `population_size` | 200 | |
| `generations` | 2000 | plafond, et coût d'un échec dans le benchmark |
| `base_mutation_rate` | 0,35 | |
| `max_mutation_rate` | 0,8 | |
| `tournament_size` | 5 | |
| `elitism_count` | 7 | |

Le paramètre `is_trap_puzzle` est calculé mais jamais utilisé.

---

## Journal des mesures et modifications

Chaque modification de l'algorithme est décrite ici avec la mesure avant / après
(`bench_solver.py`, 10 essais par niveau, graines fixes `1000 × niveau + essai`).

### R0 — Référence d'origine (plafond 2000 générations, sans limite de temps)

`bench_results/baseline.json` — algorithme d'origine, config corrigée (population 200), 10 essais
par niveau, 10 essais simultanés. Durée totale 88 min.

| Niv. | Nom | Moy. | σ | Max | Échecs | Simulations | Temps |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | The Adventure Begins... | 1.0 | 0.0 | 1 | 0% | 200 | 0.4 s |
| 2 | Loot Bag Junkie | 1.0 | 0.0 | 1 | 0% | 200 | 1.9 s |
| 3 | One Way Ticket To Treasure | 1.0 | 0.0 | 1 | 0% | 200 | 1.9 s |
| 4 | Meet The Directional Arrow | 1.0 | 0.0 | 1 | 0% | 200 | 1.7 s |
| 5 | A Determined Adventurer | 1.0 | 0.0 | 1 | 0% | 200 | 2.2 s |
| 6 | Questy's First Decision | 1.3 | 0.5 | 2 | 0% | 260 | 2.3 s |
| 7 | The Lots Of Help Room | 1.1 | 0.3 | 2 | 0% | 220 | 0.6 s |
| 8 | Lever Doors Have No Peepholes | 1.6 | 0.5 | 2 | 0% | 320 | 2.9 s |
| 9 | One Circle Is Enough | 1.5 | 0.7 | 3 | 0% | 300 | 2.6 s |
| 10 | The Room 'O Many Pits | 5.4 | 2.1 | 8 | 0% | 1080 | 3.5 s |
| 11 | Questy's Cat-like Reflexes Are Key | 6.0 | 1.8 | 9 | 0% | 1200 | 3.5 s |
| 12 | I Got Your Back | 25.5 | 18.5 | 61 | 0% | 5100 | 17.7 s |
| 13 | The Art Of The Lever | 2.8 | 0.6 | 4 | 0% | 560 | 4.1 s |
| 14 | Change Of Scenery | 16.0 | 15.0 | 38 | 0% | 3200 | 9.4 s |
| 15 | Gathering No Moss | 7.7 | 3.5 | 13 | 0% | 1540 | 3.7 s |
| 16 | An Architect's First Design | 13.9 | 6.8 | 25 | 0% | 2780 | 8.0 s |
| 17 | Loops Abound When Gates Are Found | 68.5 | 100.4 | 349 | 0% | 13700 | 49.9 s |
| 18 | Taking Things In Pieces | 109.4 | 226.7 | 736 | 0% | 21880 | 104.3 s |
| 20 | Keep Your Eyes On The Prize | 8.5 | 4.2 | 20 | 0% | 1700 | 4.1 s |
| 21 | Working In Reverse | 367.8 | 508.0 | 1770 | 0% | 73560 | 281.3 s |
| 23 | Who Does The Dirty Work? | 105.5 | 91.0 | 268 | 0% | 21100 | 50.9 s |
| 24 | Remember Where You Put It | 11.0 | 7.4 | 29 | 0% | 2200 | 6.8 s |
| 26 | How Many Ways To Skin An Ogre? | 25.1 | 22.1 | 68 | 0% | 5020 | 13.7 s |
| 27 | Boulders Care Nothing For Loot | 931.9 | 696.7 | 2000 | 20% | 186380 | 791.6 s |
| 28 | Line 'Em Up! | 1407.5 | 924.7 | 2000 | 60% | 281500 | 1757.7 s |
| 29 | The Room That Looks Like EG | 54.4 | 54.2 | 184 | 0% | 10880 | 32.0 s |
| 31 | Those Pesky Arrow Traps | 21.6 | 25.4 | 93 | 0% | 4320 | 13.1 s |

**Moyenne des moyennes : 118.5 générations.**

Pire cas : **niveau 28 « Line 'Em Up! », 1407,5 générations en moyenne (σ 924,7), 60 % d'échecs**.
Ensuite 27 (931,9, 20 % d'échecs) et 21 (367,8).

### R0@60s — la même référence, règle des 60 s appliquée

`bench_results/baseline_60s.json` : mêmes essais, tout essai de plus de 60 s compté comme un échec.

| Niv. | Nom | Moy. | σ | Max | Échecs | Simulations | Temps |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | The Adventure Begins... | 1.0 | 0.0 | 1 | 0% | 200 | 0.4 s |
| 2 | Loot Bag Junkie | 1.0 | 0.0 | 1 | 0% | 200 | 1.9 s |
| 3 | One Way Ticket To Treasure | 1.0 | 0.0 | 1 | 0% | 200 | 1.9 s |
| 4 | Meet The Directional Arrow | 1.0 | 0.0 | 1 | 0% | 200 | 1.7 s |
| 5 | A Determined Adventurer | 1.0 | 0.0 | 1 | 0% | 200 | 2.2 s |
| 6 | Questy's First Decision | 1.3 | 0.5 | 2 | 0% | 260 | 2.3 s |
| 7 | The Lots Of Help Room | 1.1 | 0.3 | 2 | 0% | 220 | 0.6 s |
| 8 | Lever Doors Have No Peepholes | 1.6 | 0.5 | 2 | 0% | 320 | 2.9 s |
| 9 | One Circle Is Enough | 1.5 | 0.7 | 3 | 0% | 300 | 2.6 s |
| 10 | The Room 'O Many Pits | 5.4 | 2.1 | 8 | 0% | 1080 | 3.5 s |
| 11 | Questy's Cat-like Reflexes Are Key | 6.0 | 1.8 | 9 | 0% | 1200 | 3.5 s |
| 12 | I Got Your Back | 25.5 | 18.5 | 61 | 0% | 5100 | 17.7 s |
| 13 | The Art Of The Lever | 2.8 | 0.6 | 4 | 0% | 560 | 4.1 s |
| 14 | Change Of Scenery | 16.0 | 15.0 | 38 | 0% | 3200 | 9.4 s |
| 15 | Gathering No Moss | 7.7 | 3.5 | 13 | 0% | 1540 | 3.7 s |
| 16 | An Architect's First Design | 13.9 | 6.8 | 25 | 0% | 2780 | 8.0 s |
| 17 | Loops Abound When Gates Are Found | 233.6 | 620.9 | 2000 | 10% | 13700 | 49.9 s |
| 18 | Taking Things In Pieces | 607.6 | 960.9 | 2000 | 30% | 21880 | 104.3 s |
| 20 | Keep Your Eyes On The Prize | 8.5 | 4.2 | 20 | 0% | 1700 | 4.1 s |
| 21 | Working In Reverse | 1806.7 | 611.3 | 2000 | 90% | 73560 | 281.3 s |
| 23 | Who Does The Dirty Work? | 824.5 | 1012.0 | 2000 | 40% | 21100 | 50.9 s |
| 24 | Remember Where You Put It | 11.0 | 7.4 | 29 | 0% | 2200 | 6.8 s |
| 26 | How Many Ways To Skin An Ogre? | 25.1 | 22.1 | 68 | 0% | 5020 | 13.7 s |
| 27 | Boulders Care Nothing For Loot | 2000.0 | 0.0 | 2000 | 100% | 186380 | 791.6 s |
| 28 | Line 'Em Up! | 1610.5 | 821.2 | 2000 | 80% | 281500 | 1757.7 s |
| 29 | The Room That Looks Like EG | 236.0 | 620.5 | 2000 | 10% | 10880 | 32.0 s |
| 31 | Those Pesky Arrow Traps | 212.3 | 628.1 | 2000 | 10% | 4320 | 13.1 s |

**Moyenne des moyennes : 283.8 générations.**

Pire cas : **niveau 27 « Boulders Care Nothing For Loot », 2000 générations (σ 0), 100 % d'échecs**.

### M1 — détection de boucle (§3)

`bench_results/loopdetect.json` (mesuré en deux parties sur les cœurs libres : 25 niveaux sur
3 workers, puis 27-28 sur 4 workers, en parallèle de la fin de R0).

| Niv. | Nom | Moy. | σ | Max | Échecs | Simulations | Temps |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | The Adventure Begins... | 1.0 | 0.0 | 1 | 0% | 200 | 0.4 s |
| 2 | Loot Bag Junkie | 1.0 | 0.0 | 1 | 0% | 200 | 0.4 s |
| 3 | One Way Ticket To Treasure | 1.0 | 0.0 | 1 | 0% | 200 | 0.5 s |
| 4 | Meet The Directional Arrow | 1.0 | 0.0 | 1 | 0% | 200 | 0.4 s |
| 5 | A Determined Adventurer | 1.0 | 0.0 | 1 | 0% | 200 | 0.5 s |
| 6 | Questy's First Decision | 1.3 | 0.5 | 2 | 0% | 260 | 0.6 s |
| 7 | The Lots Of Help Room | 1.1 | 0.3 | 2 | 0% | 220 | 0.5 s |
| 8 | Lever Doors Have No Peepholes | 1.6 | 0.5 | 2 | 0% | 320 | 0.8 s |
| 9 | One Circle Is Enough | 1.5 | 0.7 | 3 | 0% | 300 | 0.6 s |
| 10 | The Room 'O Many Pits | 5.4 | 2.1 | 8 | 0% | 1080 | 2.3 s |
| 11 | Questy's Cat-like Reflexes Are Key | 6.0 | 1.8 | 9 | 0% | 1200 | 2.8 s |
| 12 | I Got Your Back | 25.5 | 18.5 | 61 | 0% | 5100 | 12.4 s |
| 13 | The Art Of The Lever | 2.8 | 0.6 | 4 | 0% | 560 | 1.3 s |
| 14 | Change Of Scenery | 16.0 | 15.0 | 38 | 0% | 3200 | 8.1 s |
| 15 | Gathering No Moss | 7.7 | 3.5 | 13 | 0% | 1540 | 4.0 s |
| 16 | An Architect's First Design | 13.9 | 6.8 | 25 | 0% | 2780 | 6.8 s |
| 17 | Loops Abound When Gates Are Found | 233.6 | 620.9 | 2000 | 10% | 9440 | 22.5 s |
| 18 | Taking Things In Pieces | 607.6 | 960.9 | 2000 | 30% | 8400 | 22.0 s |
| 20 | Keep Your Eyes On The Prize | 8.5 | 4.2 | 20 | 0% | 1700 | 4.1 s |
| 21 | Working In Reverse | 1616.5 | 808.5 | 2000 | 80% | 19000 | 58.2 s |
| 23 | Who Does The Dirty Work? | 824.5 | 1012.0 | 2000 | 40% | 14560 | 36.2 s |
| 24 | Remember Where You Put It | 11.0 | 7.4 | 29 | 0% | 2200 | 5.2 s |
| 26 | How Many Ways To Skin An Ogre? | 25.1 | 22.1 | 68 | 0% | 5020 | 12.5 s |
| 27 | Boulders Care Nothing For Loot | 2000.0 | 0.0 | 2000 | 100% | 26620 | 60.2 s |
| 28 | Line 'Em Up! | 1420.7 | 932.9 | 2000 | 70% | 20120 | 51.2 s |
| 29 | The Room That Looks Like EG | 236.0 | 620.5 | 2000 | 10% | 9320 | 23.2 s |
| 31 | Those Pesky Arrow Traps | 21.6 | 25.4 | 93 | 0% | 4320 | 10.9 s |

**Moyenne des moyennes : 262.7 générations.**

Générations identiques à R0 sur les 236 essais résolus des deux côtés ; les essais qui passent sous
la barre des 60 s sont dans les niveaux 21 et 28. La trajectoire peut différer quand des parties
bouclent (niveau 27, essai 8 sans limite : 96 → 262 générations, via la signature de nouveauté). Moyenne **283,8 → 262,7** ; pire cas inchangé : **niveau 27, 2000 générations (σ 0),
100 % d'échecs**.

### M2 — distance par les couloirs (§4) : testé, rejeté pour l'instant

Remplacer la distance de Manhattan finale par la plus petite distance BFS à la sortie atteinte
pendant la partie (portes ouvertes, fosses exclues), timeouts compris. Hypothèse : au niveau 27, la
fosse (5,2) est « à 6 cases » de la sortie à vol d'oiseau mais à 14 par les couloirs, alors que la
porte utile (5,6) est à 10. Mesure sur le niveau 27 (10 essais, 60 s CPU) : 100 % d'échecs avec le
poids 5 comme avec le poids 50 (~90 générations par essai). Pas d'effet mesurable dans ce budget ;
code conservé, désactivé par défaut (`GA_DISTANCE_MODE=bfs` pour l'activer).

### M3 — copies rapides (§3)

`bench_results/m3_fastcopy.json` — 10 essais par niveau, limite 60 s CPU.

| Niv. | Nom | Moy. | σ | Max | Échecs | Simulations | CPU |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | The Adventure Begins... | 1.0 | 0.0 | 1 | 0% | 200 | 0.1 s |
| 2 | Loot Bag Junkie | 1.0 | 0.0 | 1 | 0% | 200 | 0.1 s |
| 3 | One Way Ticket To Treasure | 1.0 | 0.0 | 1 | 0% | 200 | 0.1 s |
| 4 | Meet The Directional Arrow | 1.0 | 0.0 | 1 | 0% | 200 | 0.1 s |
| 5 | A Determined Adventurer | 1.0 | 0.0 | 1 | 0% | 200 | 0.1 s |
| 6 | Questy's First Decision | 1.3 | 0.5 | 2 | 0% | 260 | 0.2 s |
| 7 | The Lots Of Help Room | 1.1 | 0.3 | 2 | 0% | 220 | 0.1 s |
| 8 | Lever Doors Have No Peepholes | 1.6 | 0.5 | 2 | 0% | 320 | 0.3 s |
| 9 | One Circle Is Enough | 1.5 | 0.7 | 3 | 0% | 300 | 0.2 s |
| 10 | The Room 'O Many Pits | 5.4 | 2.1 | 8 | 0% | 1080 | 0.6 s |
| 11 | Questy's Cat-like Reflexes Are Key | 6.0 | 1.8 | 9 | 0% | 1200 | 0.9 s |
| 12 | I Got Your Back | 25.5 | 18.5 | 61 | 0% | 5100 | 3.8 s |
| 13 | The Art Of The Lever | 2.8 | 0.6 | 4 | 0% | 560 | 0.4 s |
| 14 | Change Of Scenery | 16.0 | 15.0 | 38 | 0% | 3200 | 2.3 s |
| 15 | Gathering No Moss | 7.7 | 3.5 | 13 | 0% | 1540 | 1.3 s |
| 16 | An Architect's First Design | 13.9 | 6.8 | 25 | 0% | 2780 | 2.3 s |
| 17 | Loops Abound When Gates Are Found | 68.5 | 100.4 | 349 | 0% | 13700 | 11.1 s |
| 18 | Taking Things In Pieces | 235.8 | 622.2 | 2000 | 10% | 13440 | 13.4 s |
| 20 | Keep Your Eyes On The Prize | 8.5 | 4.2 | 20 | 0% | 1700 | 1.3 s |
| 21 | Working In Reverse | 1063.5 | 987.6 | 2000 | 50% | 30240 | 52.8 s |
| 23 | Who Does The Dirty Work? | 105.5 | 91.0 | 268 | 0% | 21100 | 18.4 s |
| 24 | Remember Where You Put It | 11.0 | 7.4 | 29 | 0% | 2200 | 1.8 s |
| 26 | How Many Ways To Skin An Ogre? | 25.1 | 22.1 | 68 | 0% | 5020 | 5.3 s |
| 27 | Boulders Care Nothing For Loot | 1466.9 | 858.6 | 2000 | 70% | 50840 | 57.3 s |
| 28 | Line 'Em Up! | 1420.7 | 932.9 | 2000 | 70% | 40040 | 45.9 s |
| 29 | The Room That Looks Like EG | 54.4 | 54.2 | 184 | 0% | 10880 | 9.9 s |
| 31 | Those Pesky Arrow Traps | 21.6 | 25.4 | 93 | 0% | 4320 | 4.4 s |

Moyenne **262,7 → 169,2** générations. Pire cas : **niveau 27 « Boulders Care
Nothing For Loot », 1466,9 générations (σ 858,6), 70 % d'échecs**. Suivent le 28 (1420,7, 70 %) et le 21
(1063,5, 50 %).

### M4 — timeout traité comme une mort ordinaire (§4) : testé, rejeté

Retirer la pénalité de −10 000 et rendre aux timeouts leurs bonus d'événements et de distance.
Hypothèse : au niveau 27, la boucle d'attente (Questy tourne près de la clé jusqu'à ce que le rocher
actionne le levier) est une étape indispensable, mais elle est pénalisée comme timeout tant que la
porte ne s'ouvre pas. Mesure (`bench_results/exp_m4.json`, niveaux 21, 27, 28, 10 essais, 60 s CPU) :

| Niv. | M3 | M4 |
|---:|---|---|
| 21 | 1063,5 (50 % d'échecs) | 1259,4 (60 %) |
| 27 | 1466,9 (70 %) | 1812,7 (90 %) |
| 28 | 1420,7 (70 %) | 1804,4 (90 %) |

Rejeté : la pénalité est utile (voir §4). Code conservé, désactivé (`GA_TIMEOUT_PENALTY=0` pour tester).

### M5 — cache des simulations (§3, §7)

Pendant un run, chaque génome déjà simulé (clé : liste de ses `(type, r, c)`) réutilise son rapport ;
seuls les génomes nouveaux sont simulés (et seuls eux comptent dans « simulations »). Le cache garde
les rapports sans `path_history` (sauf avec M2) et se vide au-delà de 200 000 entrées. Le moteur
étant déterministe et la nouveauté calculée sur le rapport, le comportement est identique.

Mesure (`bench_results/m5_cache_worst3.json`, niveaux 21, 27, 28, 10 essais, 60 s CPU) : générations
identiques sur les 11 essais comparables à M3 ; CPU moyen par essai 52,8 → 45,5 s (21),
57,3 → 50,9 s (27), 45,9 → 44,9 s (28) ; niveau 21 : 1063,5 → **887,1** générations (50 → 40 %
d'échecs) ; 27 et 28 inchangés (1466,9 et 1420,7). Sur les autres niveaux, le comportement est
identique par construction (contrôle : niveau 12, essais 0-2 identiques).

Nouvelle moyenne estimée (M3 avec le niveau 21 de M5) : **162,7** ; pire cas inchangé : **niveau 27,
1466,9 générations (σ 858,6), 70 % d'échecs**.

### Essais d'opérateurs de mutation (§9), niveaux 21, 27, 28 avec M5

| Niv. | M5 (un gène, case uniforme) | Gène par gène (p = taux/2 chacun) | Locale (50 % vers une case à ≤ 2 pas) |
|---:|---|---|---|
| 21 | 887,1 (40 %) | 2000 (100 %) | **700,1 (30 %)** |
| 27 | 1466,9 (70 %) | 990,0 (40 %) | **1106,1 (50 %)** |
| 28 | 1420,7 (70 %) | 849,5 (40 %) | **855,0 (40 %)** |

La mutation gène par gène aide 27 et 28 mais détruit le 21 (10 sacs : ~1,75 gène muté par enfant
casse les combinaisons). La mutation locale améliore les trois : candidate M6, à valider sur tous les
niveaux.

### M6 — mutation locale par défaut (§9)

`bench_results/m6_local.json` — 10 essais par niveau, 60 s CPU, avec M5.

| Niv. | Nom | Moy. | σ | Max | Échecs | Simulations | CPU |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | The Adventure Begins... | 1.0 | 0.0 | 1 | 0% | 1 | 0.0 s |
| 2 | Loot Bag Junkie | 1.0 | 0.0 | 1 | 0% | 20 | 0.0 s |
| 3 | One Way Ticket To Treasure | 1.0 | 0.0 | 1 | 0% | 29 | 0.0 s |
| 4 | Meet The Directional Arrow | 1.0 | 0.0 | 1 | 0% | 26 | 0.0 s |
| 5 | A Determined Adventurer | 1.0 | 0.0 | 1 | 0% | 26 | 0.0 s |
| 6 | Questy's First Decision | 1.4 | 0.7 | 3 | 0% | 217 | 0.1 s |
| 7 | The Lots Of Help Room | 1.1 | 0.3 | 2 | 0% | 180 | 0.1 s |
| 8 | Lever Doors Have No Peepholes | 2.0 | 1.2 | 5 | 0% | 243 | 0.1 s |
| 9 | One Circle Is Enough | 1.4 | 0.5 | 2 | 0% | 211 | 0.1 s |
| 10 | The Room 'O Many Pits | 6.5 | 1.8 | 9 | 0% | 1173 | 0.4 s |
| 11 | Questy's Cat-like Reflexes Are Key | 6.0 | 1.8 | 8 | 0% | 948 | 0.4 s |
| 12 | I Got Your Back | 28.9 | 26.6 | 91 | 0% | 2611 | 1.2 s |
| 13 | The Art Of The Lever | 3.1 | 1.0 | 5 | 0% | 431 | 0.2 s |
| 14 | Change Of Scenery | 18.5 | 22.5 | 61 | 0% | 2749 | 1.6 s |
| 15 | Gathering No Moss | 14.5 | 13.5 | 37 | 0% | 1644 | 0.9 s |
| 16 | An Architect's First Design | 15.3 | 12.6 | 46 | 0% | 1943 | 1.0 s |
| 17 | Loops Abound When Gates Are Found | 62.7 | 43.1 | 165 | 0% | 6446 | 3.3 s |
| 18 | Taking Things In Pieces | 97.2 | 266.3 | 855 | 0% | 10808 | 6.2 s |
| 20 | Keep Your Eyes On The Prize | 7.3 | 2.1 | 11 | 0% | 1136 | 0.6 s |
| 21 | Working In Reverse | 527.2 | 778.9 | 2000 | 20% | 32772 | 32.5 s |
| 23 | Who Does The Dirty Work? | 131.0 | 106.2 | 331 | 0% | 22979 | 13.6 s |
| 24 | Remember Where You Put It | 14.4 | 9.5 | 31 | 0% | 2649 | 1.5 s |
| 26 | How Many Ways To Skin An Ogre? | 26.7 | 14.5 | 51 | 0% | 4150 | 2.6 s |
| 27 | Boulders Care Nothing For Loot | 970.6 | 898.3 | 2000 | 40% | 70212 | 33.5 s |
| 28 | Line 'Em Up! | 855.0 | 985.5 | 2000 | 40% | 37492 | 29.3 s |
| 29 | The Room That Looks Like EG | 122.1 | 73.2 | 262 | 0% | 14644 | 8.4 s |
| 31 | Those Pesky Arrow Traps | 23.6 | 26.2 | 97 | 0% | 3711 | 2.4 s |

Moyenne **169,2 (M3) / 162,7 (M5 estimée) → 108,9**. Pire cas : **niveau 27 « Boulders Care Nothing For
Loot », 970,6 générations (σ 898,3), 40 % d'échecs** ; puis 28 (855,0, 40 %) et 21 (527,2, 20 %).
Bruit : le niveau 27 donnait 1106,1 (50 %) avec le même code et les mêmes graines lors de l'essai sur
21/27/28 — un essai proche de 60 s CPU bascule d'un côté ou de l'autre.

Selon la cible principale : R0 18/27 niveaux, M1 18/27, M3 22/27, M5 22/27, **M6 24/27** (hors cible :
21, 27, 28).

### Essais après M6 (niveaux 21, 27, 28 puis complet)

- Taux de mutation de base 0,5 et 0,7 (au lieu de 0,35) : moyennes sur 21/27/28 de 852,5 et 788,6
  contre 784,3 pour M6 : pas de gain.
- M7, redémarrage complet (élites comprises) après N générations sans progrès. Hypothèse : les
  essais qui réussissent le font vite (niveau 28 : toujours en moins de 114 générations, 21 : moins de
  271), les autres s'enlisent, et le cataclysme ne les sort pas de l'ornière puisque les élites
  survivent. N = 60 sur 21/27/28 : 28 passe à 0 % d'échecs, 27 à 10 %, 21 inchangé (30 %). Benchmark
  complet (`bench_results/m7_restart60.json`) : moyenne 108,9 → 79,0, mais **23/27** niveaux dans la
  cible contre 24 : 28 entre (21,2 s), 29 sort (14,8 → 45,1 s) et 23 sort (24,7 → 30,8 s). Les
  redémarrages coupent les niveaux qui progressent lentement mais régulièrement. Non adopté en l'état.

### M7 — redémarrage après 120 générations sans progrès (§11), adopté

Balayage complet de N : 60 → 23/27 niveaux dans la cible, moyenne 79,0 ; **120 → 24/27, moyenne 75,1** ;
200 → 23/27, moyenne 82,0. À nombre de niveaux égal, N = 120 bat M6 sur le reste : 256 essais sous
25 s CPU sur 270 (M6 : 254), 4 échecs (M6 : 10), niveau 28 dans la cible (21,5 s). Hors cible : 21,
23 (36,3 s), 27 (50,7 s, mais 0 % d'échecs).

`bench_results/m7_restart120.json` :

| Niv. | Nom | 9/10 sous (CPU) | Moy. | σ | Max | Échecs |
|---:|---|---:|---:|---:|---:|---:|
| 1 | The Adventure Begins... | 0.0 s | 1.0 | 0.0 | 1 | 0% |
| 2 | Loot Bag Junkie | 0.0 s | 1.0 | 0.0 | 1 | 0% |
| 3 | One Way Ticket To Treasure | 0.0 s | 1.0 | 0.0 | 1 | 0% |
| 4 | Meet The Directional Arrow | 0.0 s | 1.0 | 0.0 | 1 | 0% |
| 5 | A Determined Adventurer | 0.0 s | 1.0 | 0.0 | 1 | 0% |
| 6 | Questy's First Decision | 0.2 s | 1.4 | 0.7 | 3 | 0% |
| 7 | The Lots Of Help Room | 0.1 s | 1.1 | 0.3 | 2 | 0% |
| 8 | Lever Doors Have No Peepholes | 0.2 s | 2.0 | 1.2 | 5 | 0% |
| 9 | One Circle Is Enough | 0.1 s | 1.4 | 0.5 | 2 | 0% |
| 10 | The Room 'O Many Pits | 0.7 s | 6.5 | 1.8 | 9 | 0% |
| 11 | Questy's Cat-like Reflexes Are Key | 0.8 s | 6.0 | 1.8 | 8 | 0% |
| 12 | I Got Your Back | 2.9 s | 28.9 | 26.6 | 91 | 0% |
| 13 | The Art Of The Lever | 0.4 s | 3.1 | 1.0 | 5 | 0% |
| 14 | Change Of Scenery | 5.7 s | 18.5 | 22.5 | 61 | 0% |
| 15 | Gathering No Moss | 2.1 s | 14.5 | 13.5 | 37 | 0% |
| 16 | An Architect's First Design | 1.7 s | 15.3 | 12.6 | 46 | 0% |
| 17 | Loops Abound When Gates Are Found | 7.2 s | 62.7 | 43.1 | 165 | 0% |
| 18 | Taking Things In Pieces | 2.6 s | 26.6 | 43.4 | 149 | 0% |
| 20 | Keep Your Eyes On The Prize | 0.9 s | 7.3 | 2.1 | 11 | 0% |
| 21 | Working In Reverse | ∞ | 703.1 | 896.4 | 2000 | 30% |
| 23 | Who Does The Dirty Work? | 36.3 s | 140.6 | 121.0 | 367 | 0% |
| 24 | Remember Where You Put It | 3.8 s | 14.4 | 9.5 | 31 | 0% |
| 26 | How Many Ways To Skin An Ogre? | 5.0 s | 26.7 | 14.5 | 51 | 0% |
| 27 | Boulders Care Nothing For Loot | 50.7 s | 435.2 | 277.2 | 876 | 0% |
| 28 | Line 'Em Up! | 21.5 s | 309.4 | 595.7 | 2000 | 10% |
| 29 | The Room That Looks Like EG | 14.7 s | 175.2 | 221.4 | 786 | 0% |
| 31 | Those Pesky Arrow Traps | 3.3 s | 23.6 | 26.2 | 97 | 0% |

Moyenne **108,9 → 75,1** ; **24/27** niveaux dans la cible. Pire cas en générations : **niveau 21
« Working In Reverse », 703,1 (σ 896,4), 30 % d'échecs**.

### M8 — gènes rangés par ordre d'utilisation + croisement en un point (§1, §8) : testé, rejeté

Hypothèse : au niveau 21 (10 sacs ramassés l'un après l'autre, tous utilisés dans les solutions
trouvées), le croisement uniforme mélange des sacs interchangeables et casse le début de trajet qui
fonctionnait. Méthode : après évaluation, chaque génome liste ses sacs (et portes) dans l'ordre où
Questy les a utilisés ; croisement « un point » qui garde les k premiers gènes d'un parent. Clé du
cache rendue indépendante de l'ordre des gènes d'un même type (conservé, sans effet sur le
comportement).

| Variante (21 / 23 / 27 / 28) | 21 | 23 | 27 | 28 |
|---|---|---|---|---|
| M7 | 703,1 (30 %) | 36,3 s | 50,7 s (0 %) | 21,5 s |
| rangés + un point | 889,2 (40 %) | 12,1 s | ∞ (20 %) | 24,2 s |
| rangés + uniforme | 1809,7 (90 %) | 25,8 s | 39,4 s (10 %) | ∞ (30 %) |
| rangés + mélange 50/50 | 1056,3 (50 %) | 18,8 s | 45,6 s (10 %) | 24,9 s |

Benchmark complet de « rangés + un point » (`bench_results/exp_m8_onepoint_full.json`) : 23/27 niveaux
dans la cible (M7 : 24), moyenne 86,3 (M7 : 75,1) ; 14, 16, 17, 26 empirent, 29 sort de la cible.
Rejeté (code conservé, désactivé : `GA_ORDER_GENES=1 GA_CROSSOVER=onepoint|mixed`). L'hypothèse de
départ sur le niveau 21 est infirmée : rien n'y gagne à préserver l'ordre des sacs.

Bruit de mesure : le niveau 28 donne 24,2 s puis 28,3 s avec le même code et les mêmes graines
(temps CPU ±15 % selon le type de cœur, performant ou efficace, et la chauffe). Près du seuil de
25 s, « dans la cible » est en partie aléatoire ; on regarde aussi le total d'essais sous 25 s.

### M9 — simulation plus rapide (§3), adopté

Profil (niveau 21, 60 générations) : 89 % du temps dans `simulate_run`. Trois changements sans effet
sur le comportement : (1) le regard de Questy vers les sacs (4 lancers de rayon par tick) est sauté
quand il ne reste aucun sac ; (2) la signature d'état de M1 lit une liste de cases résolue une fois
par partie au lieu de `get_tile` à chaque tick ; (3) un même moteur est réutilisé d'un génome à
l'autre (placements vidés avant `reset_level`), et en mode GUI le niveau est envoyé une seule fois
à chaque worker du pool (`initializer`) au lieu d'une fois par génome.

Contrôle : rapports identiques sur 1 080 génomes aléatoires (tous niveaux) avant / après.
Benchmark (`bench_results/m9_fastsim.json`) : CPU moyen par essai −25 à −35 % sur les niveaux lents
(27 : 27,6 → 20,4 s ; 23 : 16,9 → 12,3 s ; 28 : 17,8 → 15,1 s) ; **24/27** niveaux dans la cible
(hors cible : 21, 23 à 26,3 s, 27 à 35,9 s) ; moyenne **75,1 → 69,0** (le niveau 21 passe de 30 à
20 % d'échecs, des essais lents tenant désormais dans les 60 s). Pire cas en générations : **niveau
21 « Working In Reverse », 536,4 (σ 775,3), 20 % d'échecs**.

### M10 — réinitialisation partielle de la carte (§3), adopté

Profil du niveau 27 après M9 : la copie de la carte à chaque partie (~14 %) et la réinitialisation
qui parcourt toute la grille dominent encore, plus 26 millions d'appels à `get_tile`. Une partie ne
modifie que des cases connues d'avance : portes, ogres, haches, portes à sens unique de la carte, et
cases où une porte à sens unique est posée (relevé exhaustif des affectations dans `engine.py`).
Dans `simulate_run`, `reset_level(fast=True)` restaure seulement ces cases depuis la carte d'origine
au lieu de recopier toute la carte, et la remise à zéro des portes à sens unique et la liste des
cases dynamiques ne parcourent plus la grille. Les fonctions de déplacement et de vision accèdent
directement à la grille. Le GUI garde la réinitialisation complète.

Contrôle : rapports identiques sur 1 080 génomes, aussi en ordre mélangé (moteur réutilisé entre
niveaux et génomes). Benchmark (`bench_results/m10_fastreset.json`) : **26/27** niveaux dans la
cible (23 : 26,3 → 18,8 s ; 27 : 35,9 → 24,1 s) ; seul le 21 reste hors cible (53,6 s, 0 % d'échecs) ;
plus aucun échec sur les 270 essais ; moyenne **69,0 → 53,3**. Pire cas en générations : **niveau 27
« Boulders Care Nothing For Loot », 435,2 (σ 277,2), 0 % d'échecs**.

### Après M10 : redémarrage plus fréquent (§11), testé, rejeté

Les simulations étant ~2× plus rapides, les niveaux lésés par N = 60 ont de la marge ; nouvel essai
sur tous les niveaux : N = 60 → 25/27 (hors cible 21 à 54,3 s, 29 à 25,2 s), moyenne 60,3 ; N = 80 →
23/27, moyenne 71,2. M10 (N = 120) reste meilleur (26/27). Bruit : le niveau 28 passe de 13,1 s
(N = 60) à 35,9 s (N = 80), au-delà de ce qu'explique le seul paramètre.

### Changement de méthode : 30 essais par niveau pour décider

Population 100 (au lieu de 200), graines 0-9 : 27/27 niveaux dans la cible. Contrôle sur un autre
jeu de graines (`--seed-offset 500`) : population 100 → 24/27, et M10 (population 200) → 24/27 aussi,
alors qu'il donnait 26/27 sur les graines 0-9. Avec 10 essais, « 9 sur 10 sous 25 s » bascule sur un
seul essai lent : trop bruité pour départager des variantes proches. Désormais les décisions se
prennent sur **30 essais par niveau** (au plus 3 essais au-delà de 25 s CPU).

Remesure à 30 essais (`bench_results/m10_t30.json`, `exp_m11_pop100_t30.json`) :

| Version | Niveaux dans la cible | Hors cible | Moyenne (gén.) |
|---|---|---|---|
| M10, population 200 | **24/27** | 21 (17 % d'échecs), 27 (39,6 s), 28 (55,4 s) | 67,3 |
| Population 100 | 24/27 | 27 (13 % d'échecs), 21 (47,0 s), 29 (30,7 s) | 115,0 |

Égalité sur la cible principale : population 200 conservée. La version de référence reste **M10**
(benchmark à 10 essais affiché sur la page) ; la mesure à 30 essais du même code sert de contrôle
pour comparer les essais suivants.

### M11 — derniers essais (30 essais par niveau) : non concluants, M10 reste la version finale

Criblage sur 21, 27, 28 (référence M10 à 30 essais : 21 à 17 % d'échecs, 27 à 39,6 s, 28 à 55,4 s) :

| Variante | 21 | 27 | 28 |
|---|---|---|---|
| Enfants en double remplacés par des mutants | 23 % d'échecs | 47,4 s | 37,4 s |
| Tournoi de 3 au lieu de 5 (§6) | 20 % d'échecs | 16,2 s | 23 % d'échecs |
| Mutation locale 3 fois sur 4 au lieu de 1 sur 2 (§9) | 23 % d'échecs | 19,9 s | 32,5 s |

Mutation locale 0,75 sur tous les niveaux, deux jeux de 30 graines : 25/27 puis 24/27 niveaux dans
la cible (M10 : 24/27 et 24/27) ; essais sous 25 s CPU 781 + 785 contre 782 + 776 sur 2 × 810. Le
niveau 27 entre dans la cible les deux fois (20,9 et 23,6 s contre 39,6 et 34,3 s) et le 28
s'améliore (33,4 et 38,6 s contre 55,4 et 43,6 s), mais le 29 se dégrade (23,1 et 26,0 s contre
17,6 et 12,8 s) et la moyenne monte (78,2 et 81,5 contre 67,3 et 69,1). La difficulté se déplace
plus qu'elle ne baisse : non concluant, non adopté (`GA_LOCAL_PROB`, `GA_DEDUP`,
`GA_TOURNAMENT_SIZE=3` pour réessayer).

## Bilan

| Version | Niveaux dans la cible | Moyenne (gén.) | Pire cas en générations |
|---|---|---|---|
| R0, sans limite de temps | 18/27 | 118,5 | 28 : 1407,5 (σ 924,7), 60 % d'échecs |
| R0, règle des 60 s | 18/27 | 283,8 | 27 : 2000, 100 % d'échecs |
| **M10** (10 essais) | **26/27** | **53,3** | 27 : 435,2 (σ 277,2), 0 % d'échecs |
| M10 (30 essais, deux jeux de graines) | 24/27 | 67,3 / 69,1 | 21 : 457,6 (σ 707,9), 17 % d'échecs |

Ce qui a compté : les gains de coût (M1, M3, M5, M9, M10 : chaque génération ~10× moins chère que
dans R0) et deux changements d'algorithme (M6 mutation locale, M7 redémarrage complet). Restent
au-dessus de 5 s dans le GUI, en mesure sévère : niveau 21 (~10 s, et quelques essais au-delà de la
minute), 27 (~7-8 s), 28 (~9-11 s).

## Changement de règles du moteur (après M10)

Deux règles étaient mal reproduites par rapport à l'ActionScript (`AnimatedTileData.as`) :
- flèche contre rocher : la flèche est perdue, le rocher continue (il était détruit) ;
- sacs à égale distance : Questy continue tout droit si l'un d'eux est devant lui, sinon il suit la
  flèche de la case, sinon mouvement normal (c'était l'ordre fixe haut, droite, bas, gauche).

Effet : 13 des 268 solutions trouvées avec l'ancien moteur échouent avec les règles corrigées
(niveaux 10, 21, 23, 24, 28). Les mesures R0 à M11 portent sur les anciennes règles.
Nouvelle mesure de l'algorithme M10, inchangé (`bench_results/rules_fix_t30.json`, 30 essais) :
24/27 niveaux dans la cible (hors cible : 21, 27, 28), moyenne 69,8 (67,3 avant). C'est la référence
à utiliser pour les prochaines comparaisons.

### Règle des croisements (même origine)

Le mouvement suit maintenant `GoForward` de l'original : tout droit ; face à un mur avec gauche et
droite ouvertes, la flèche de la case ; sinon droite, gauche, demi-tour. Trois différences corrigées :
- la flèche « 4 directions » (niveau 26) tourne à droite par rapport au sens de marche, pour Questy
  et pour les rochers ;
- la flèche était ignorée quand le passage derrière Questy venait de se fermer (porte à sens unique) ;
- à un croisement sans flèche, Questy se fige (partie perdue) au lieu de choisir un côté.

Effet : 12 des 267 solutions trouvées juste avant cette correction échouent (niveaux 18, 29, 31).
Algorithme M10 inchangé, 30 essais (`bench_results/junction_fix_t30.json`) : 25/27 niveaux dans la
cible (hors cible : 21, 27), moyenne 71,8. Le 28 passe de 42,6 à 20,3 s CPU et le 27 de 27,5 à
36,7 s, en partie par bruit de mesure. **Nouvelle référence pour les prochaines comparaisons.**

## Voleur (niveaux 22 et 32) et croisements de flèches

Les niveaux 22 et 32 entrent dans les niveaux valides (29 au total). Le voleur se déplace en même
temps que Questy et selon les mêmes règles ; ses actions apparaissent dans le journal d'événements
(`THIEF_…`) et comptent donc pour la nouveauté, sans bonus propre dans la fitness.
Niveau 32, voleur vivant : la gemme est volée au 2e pas quoi qu'on pose (`gem_unreachable`), le
solveur ne vise que la sortie. Voleur mort : aucune solution trouvée, voir « Collisions » dans
`flash_decompress/README.md` ; ce cas n'est pas dans le benchmark.

Deux règles du moteur changent aussi : Questy enfermé attend qu'une porte s'ouvre si quelque chose
bouge encore, et une flèche ne traverse plus un rocher ou un personnage qui avance sur sa case.
Sur 300 parties aléatoires par niveau, seuls 15, 18, 24 et 27 changent. Seuls les niveaux touchés
ont été remesurés (`bench_results/thief_t30.json`, 30 essais) :

| Niv. | 9 essais sur 10 sous (CPU) | Moyenne (gén.) | Échecs | Avant |
|---:|---|---|---|---|
| 15 | 0,9 s | 15,4 | 0 % | 0,9 s |
| 18 | 8,6 s | 97,2 | 0 % | 6,5 s |
| 22 | hors cible | 1048,1 | 40 % | nouveau |
| 24 | 2,5 s | 24,8 | 0 % | 1,9 s |
| 27 | 27,7 s | 568,0 | 3 % | 36,7 s |
| 32 (vivant) | 1,7 s | 19,8 | 0 % | nouveau |

Avec `junction_fix_t30.json` pour les autres niveaux : **26/29 dans la cible** (hors cible : 21, 22,
27).

## Moment d'effet des rochers, flèches et grille

Deux écarts avec le jeu original sont corrigés : un rocher agissait sur leviers, dalles et grilles
à sens unique un tick trop tôt, et une flèche passait la grille principale dès que Questy avait la
clé. Aucun des 17 tireurs ne vise une grille : cette seconde règle ne change aucun niveau actuel.
Contrôle : un second simulateur, image par image, donne le même trajet de Questy sur environ
300 000 parties (l'ancien moteur divergeait dans 290). Sur 5 000 parties aléatoires par niveau, seuls
15, 22, 23, 27 et 32 changent (`bench_results/boulder_timing_t30.json`, 30 essais) :

| Niv. | 9 essais sur 10 sous (CPU) | Moyenne (gén.) | Échecs | Avant |
|---:|---|---|---|---|
| 15 | 0,8 s | 9,6 | 0 % | 0,9 s |
| 22 | hors cible | 1078,4 | 43 % | hors cible, 40 % |
| 23 | 13,7 s | 102,7 | 0 % | 8,6 s |
| 27 | 42,5 s | 565,9 | 7 % | 27,7 s, 3 % |
| 32 (vivant) | 2,2 s | 17,4 | 0 % | 1,7 s |

Une partie coûte environ 40 % de calcul en plus sur les niveaux à rocher ou voleur, rien ailleurs.
Bilan inchangé : **26/29 dans la cible** (hors cible : 21, 22, 27).
