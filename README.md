# Moule de manchon : épaississement réel de maillage et moule en CAO native

Outil personnel en Python + OpenCascade. À partir du scan 3D fermé d'un moignon (STEP ou STL), il
génère :

- le **noyau** (le moignon imprimable, avec son support, ses ergots et son drain) ;
- les **deux demi-moules** A et B (coque, plaque de joint, cadre, vis, tube d'injection, trous d'air) ;
- le **liner**, c'est-à-dire la pièce en silicone : le moignon épaissi moins le moignon d'origine.

Le silicone peut avoir une épaisseur variable (épaisseur de base plus des zones plus épaisses tracées sur
la peau). Les pièces sortent en STEP (solides valides) et en STL.

**Sans rien installer : [essayer la version web (v0) dans le navigateur](https://voxjusticia.github.io/moule-manchon-occ/).**
C'est la version de départ : elle épaissit en déplaçant la peau le long de ses normales, sans le vrai
décalage ni la CAO native de la version Python. Le scan reste sur votre ordinateur, rien n'est envoyé.
Son code est sur la branche [`gh-pages`](https://github.com/VoxJusticia/moule-manchon-occ/tree/gh-pages).

C'est un outil qui me manquait pour mon propre travail. Je le partage tel quel, au cas où il serait utile
à quelqu'un.

> **100 % vibecoding.** Tout le code de ce dépôt a été écrit par une IA (Claude Code, d'Anthropic), à
> partir de mes consignes, de mes essais et de mes retours. Je n'en ai écrit aucune ligne à la main.

## Avertissement

- **Ce n'est pas un dispositif médical.** Ce logiciel n'est ni certifié ni validé pour un usage clinique.
  Toute pièce produite doit être contrôlée par une personne qualifiée avant usage.
- Le logiciel est fourni **sans aucune garantie** (voir [LICENSE](LICENSE)). Vous l'utilisez à vos risques.
- Aucun scan ni aucune donnée de patient ne sont fournis dans ce dépôt.
- Projet personnel : je ne m'engage pas à assurer de support. Vous pouvez ouvrir une issue, mais la
  réponse peut prendre longtemps, voire ne jamais venir.

## Installation (Windows)

Python 3.12 ou plus récent.

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

## Interface graphique

Double-cliquer sur **`Lancer l'application.bat`** (ou `.venv\Scripts\python -m moule_manchon.app`).

Pour l'utiliser comme une application de bureau (icône sur le Bureau et dans le menu Démarrer, sans
fenêtre de console), lancer une fois :

```
.venv\Scripts\python -m moule_manchon.raccourci
```

Le raccourci peut ensuite être épinglé à la barre des tâches (clic droit > Épingler).

- Panneau de gauche : fichier et axe vertical, coupe et plan de joint, silicone et zones, point
  d'injection, moule, air, vis, cadre, congés, calcul. Les groupes se replient en cliquant sur leur titre.
- Vue 3D : clic gauche + glisser pour tourner, molette pour zoomer. Pour placer un point (contour d'une
  zone, région à épaissir, point d'injection) : choisir l'action, puis clic gauche **sans glisser** sur la
  peau. La zone sélectionnée dans la liste est entourée en rouge ; son épaisseur se modifie directement.
- Case « Ombres » : assombrit les creux et les angles pour mieux lire le relief.
- Aperçu : plan de coupe, contour de la section, support, ergots (en rouge si le plan de joint les
  coupe), plan de joint, carte des épaisseurs.
- « Générer » : le calcul tourne dans un processus séparé, avec avancement, journal et bouton
  « Annuler ». À la fin : résumé et affichage des pièces.
- Les réglages, zones et point d'injection s'enregistrent dans un projet `.json`.

Un moule complet prend de 7 à 16 minutes selon le scan et la machine.

## Ligne de commande

```
# tracer les zones d'épaisseur (fenêtre 3D) -> zones.json
.venv\Scripts\python -m moule_manchon zones scan.step -o zones.json --base 3 --epaisseur 6

# épaissir seulement -> sortie/epaissi.stl, .step, _rapport.json
.venv\Scripts\python -m moule_manchon epaissir scan.step -o sortie/epaissi --zones zones.json

# moule complet
.venv\Scripts\python -m moule_manchon moule scan.step -o sortie/moule --coupe -250 --air --tube X,Y,Z --zones zones.json
```

`moule` produit `moule_moignon` (noyau), `moule_final_A`, `moule_final_B` et `liner` (STEP et STL), ainsi
que `rapport.json` (validité, dimensions, épaisseurs mesurées, avertissements). Toute valeur par défaut
(voir `DEFAULTS` dans `moule_manchon/moule.py`) se change avec `--param nom=valeur`.

`zones.json` : voir `exemples/zone_exemple.json`. `select` vaut `"haut"`, `"bas"` ou une liste de points
situés dans la région à épaissir ; `falloff: 0` = largeur de transition automatique.

## Principe

### Épaississement réel

Chaque point `p` de la peau porte une épaisseur `t(p)` (base + zones, transition smootherstep C2). Le
volume épaissi est le solide réuni à toutes les boules `B(p, t(p))` :

    g(x) = min_p ( |x - p| - t(p) )      épaissi = solide ∪ { g <= 0 }

Toute la boule `B(p, t(p))` est donc dans le volume : la distance de chaque point de la peau à la surface
extérieure est au moins `t(p)`. Pas de recouvrement dans les creux, pas d'amincissement sur les bosses.
`g` est calculé exactement dans une bande étroite autour de la peau, la surface est extraite par
marching cubes, puis l'épaisseur obtenue est **mesurée** et rapportée.

### Surfaces (`--surfaces`)

- `nurbs` (défaut) : peau du noyau et cavité en vraies surfaces B-spline, ajustées par moindres carrés.
  Après ajustement, l'épaisseur est mesurée et seuls les pôles des régions en déficit sont repoussés : le
  silicone n'est jamais sous la consigne. L'extérieur de la coque reste à facettes.
- `facettes` : toutes les surfaces organiques en petites faces planes.
- `nurbs-integral` (expérimental) : coque aussi en B-spline ; OpenCascade refuse alors la plupart des congés.

### Pièces prismatiques et congés

Cadre, plaques, vis, tube, trous d'air et ergots sont de vraies faces (plans, cylindres) et de vrais
congés OpenCascade. Les congés entre la coque à facettes et les pièces prismatiques sont calculés par
morphologie mathématique (ouverture puis fermeture) dans une grille. Les booléens d'assemblage sont
contrôlés (résultat non vide, valide, d'un seul tenant) avec des stratégies de repli.
`MOULE_DEBUG=dossier` sauvegarde les étapes intermédiaires pour les rejouer.

## Dépendances

| Bibliothèque | Rôle | Licence |
|---|---|---|
| [OpenCascade](https://dev.opencascade.org/) via `cadquery-ocp` | CAO : B-rep, booléens, congés, STEP | LGPL 2.1 (avec exception) |
| [PySide6](https://doc.qt.io/qtforpython-6/) (Qt) | interface graphique | LGPL 3 |
| [PyVista](https://pyvista.org/) / pyvistaqt (VTK) | vue 3D, réduction de maillage | MIT / BSD |
| NumPy, SciPy, scikit-image, Shapely | calcul, marching cubes, géométrie 2D | BSD |

## Licence

[MIT](LICENSE) : vous pouvez réutiliser, modifier et redistribuer ce code, à condition de conserver la
mention de copyright et le texte de la licence.
