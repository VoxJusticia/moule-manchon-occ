# Morpheus : épaississement réel de maillage et moule en CAO native

*English summary: [see below](#english).*

Outil personnel en Python + OpenCascade. À partir du scan 3D fermé d'un moignon (STEP ou STL), il
génère :

- le **noyau** (le moignon imprimable, avec son support, ses ergots et son drain) ;
- les **deux demi-moules** A et B (coque, plaque de joint, cadre, vis, tube d'injection, trous d'air) ;
- le **liner**, c'est-à-dire la pièce en silicone : le moignon épaissi moins le moignon d'origine.

Le silicone peut avoir une épaisseur variable (épaisseur de base plus des zones plus épaisses tracées sur
la peau). Les pièces sortent en STEP (solides valides) et en STL.

**Application à télécharger (Windows, macOS, Linux) : [page de téléchargement](https://voxjusticia.github.io/morpheus/telecharger/).**
Tout est inclus (Python, OpenCascade, calcul sur carte graphique NVIDIA), rien d'autre à installer.
Sous Windows, le mini installateur pose l'appli pour votre compte seulement (sans droits administrateur) ;
relancé, il propose de la mettre à jour ou de la désinstaller, et n'enlève que ce qu'il a lui-même posé.

**Sans rien installer : [essayer la version web (v0) dans le navigateur](https://voxjusticia.github.io/morpheus/).**
C'est la version de départ : elle épaissit en déplaçant la peau le long de ses normales, sans le vrai
décalage ni la CAO native de la version Python. Le scan reste sur votre ordinateur, rien n'est envoyé.
Son code est sur la branche [`gh-pages`](https://github.com/VoxJusticia/morpheus/tree/gh-pages).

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

### Accélération par carte graphique (facultatif)

Avec une carte graphique NVIDIA (pilote récent), les calculs de distance (congés, épaisseurs, surfaces
lisses) passent sur la carte graphique :

```
.venv\Scripts\python -m pip install -r requirements-gpu.txt
```

Sans carte NVIDIA, ou sans cette installation, le calcul se fait sur tous les cœurs du processeur, avec
exactement les mêmes résultats. Le moteur utilisé est indiqué au début du journal (« Calcul : GPU … » ou
« Calcul : CPU … ») et dans le groupe « Calcul » de l'interface, où une case permet de s'en passer
(`MORPHEUS_GPU=0` en ligne de commande). Sur un portable, brancher le chargeur : sur batterie, Windows
bride fortement le processeur et la carte graphique.

## Interface graphique

Double-cliquer sur **`Lancer l'application.bat`** (ou `.venv\Scripts\python -m morpheus`, suivi
éventuellement d'un scan ou d'un projet à ouvrir). Un écran de démarrage suit le chargement.

Pour l'utiliser comme une application de bureau (icône sur le Bureau et dans le menu Démarrer, sans
fenêtre de console), lancer une fois :

```
.venv\Scripts\python -m morpheus.raccourci
```

Le raccourci peut ensuite être épinglé à la barre des tâches (clic droit > Épingler).

- Panneau de gauche : fichier et axe vertical, coupe et plan de joint, silicone et zones, support,
  moule, injection, air, vis, cadre, congés, calcul. La flèche replie un groupe. La case dans le titre
  active ou retire cette partie du moule : support et cadre sont indispensables ; injection, vis et congés
  sont cochés par défaut, l'air sous pression non. « Générer » reste grisé tant qu'il manque quelque
  chose (la raison est affichée dessous).
- Bouton **?** à côté de chaque réglage : schéma coté et explication. Les mêmes pages sont dans
  [docs/PARAMETRES.md](docs/PARAMETRES.md).
- Bouton **Envoyer les pièces vers…** : ouvre les pièces générées dans une autre application compatible
  (et inversement, une autre application peut envoyer un scan ici). Voir [docs/LIENS_APPLIS.md](docs/LIENS_APPLIS.md).
- Vue 3D : clic gauche + glisser pour tourner, molette pour zoomer. Pour placer un point (contour d'une
  zone, région à épaissir, point d'injection) : choisir l'action, puis clic gauche **sans glisser** sur la
  peau. La zone sélectionnée dans la liste est entourée en rouge ; son épaisseur se modifie directement.
- Zone : les points du contour sont reliés chacun à leurs plus proches voisins sur la peau, quel que soit
  l'ordre des clics. Après « Fermer le tracé », les régions séparées par le contour sont colorées : un clic
  dans l'une d'elles choisit celle à épaissir.
- Case « Ombres » : assombrit les creux et les angles pour mieux lire le relief.
- Aperçu : plan de coupe, contour de la section, support, ergots (en rouge si le plan de joint les
  coupe), plan de joint, carte des épaisseurs.
- « Générer » : le calcul tourne dans un processus séparé, avec avancement, journal et bouton
  « Annuler ». À la fin : résumé et affichage des pièces.
- Les réglages, zones et point d'injection s'enregistrent dans un projet `.json`.

Un moule complet prend environ 8 à 15 minutes selon le scan et la machine (la partie CAO, la plus
longue, n'utilise qu'un cœur du processeur).

## Ligne de commande

```
# tracer les zones d'épaisseur (fenêtre 3D) -> zones.json
.venv\Scripts\python -m morpheus zones scan.step -o zones.json --base 3 --epaisseur 6

# épaissir seulement -> sortie/epaissi.stl, .step, _rapport.json
.venv\Scripts\python -m morpheus epaissir scan.step -o sortie/epaissi --zones zones.json

# moule complet
.venv\Scripts\python -m morpheus moule scan.step -o sortie/moule --coupe -250 --air --tube X,Y,Z --zones zones.json
```

`moule` produit `moule_moignon` (noyau), `moule_final_A`, `moule_final_B` et `liner` (STEP et STL), ainsi
que `rapport.json` (validité, dimensions, épaisseurs mesurées, avertissements). Toute valeur par défaut
(voir `DEFAULTS` dans `morpheus/moule.py`) se change avec `--param nom=valeur`.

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
`MORPHEUS_DEBUG=dossier` sauvegarde les étapes intermédiaires pour les rejouer.

## Dépendances

| Bibliothèque | Rôle | Licence |
|---|---|---|
| [OpenCascade](https://dev.opencascade.org/) via `cadquery-ocp` | CAO : B-rep, booléens, congés, STEP | LGPL 2.1 (avec exception) |
| [PySide6](https://doc.qt.io/qtforpython-6/) (Qt) | interface graphique | LGPL 3 |
| [PyVista](https://pyvista.org/) / pyvistaqt (VTK) | vue 3D, réduction de maillage | MIT / BSD |
| NumPy, SciPy, scikit-image, Shapely | calcul, marching cubes, géométrie 2D | BSD |
| [pyacvd](https://github.com/pyvista/pyacvd) | option : coque en triangles réguliers | MIT |
| [CuPy](https://cupy.dev/) (facultatif) | calcul sur carte graphique NVIDIA | MIT |
| Bibliothèques CUDA d'NVIDIA (exécutables Windows et Linux) | compilateur de noyaux, BLAS | redistribuables NVIDIA |
| [PyInstaller](https://pyinstaller.org/), [Inno Setup](https://jrsoftware.org/isinfo.php) | construction des exécutables et de l'installateur | GPL avec exception / libre |

## Licence

[MIT](LICENSE) : vous pouvez réutiliser, modifier et redistribuer ce code, à condition de conserver la
mention de copyright et le texte de la licence.

---

## English

*Morpheus* ("liner mold") is a personal tool written in Python + OpenCascade. From a closed 3D
scan of a residual limb (STEP or STL), it generates:

- the **core** (the printable limb, with its support, locating pins and drain);
- the **two mold halves** A and B (shell, parting plate, frame, screws, injection tube, air vents);
- the **liner**, i.e. the silicone part: the thickened limb minus the original limb.

The silicone can have a variable thickness (a base thickness plus thicker zones drawn on the skin). The
thickening is a true offset: every point of the skin is at least at its target distance from the outer
surface, and the resulting thickness is measured and reported. Parts are exported as STEP (valid solids)
and STL.

**Nothing to install: [try the web version (v0) in your browser](https://voxjusticia.github.io/morpheus/).**
It is the early version: it thickens by moving the skin along its normals, without the true offset or the
native CAD of the Python version. Your scan stays on your computer, nothing is uploaded.

This is a tool I was missing for my own work. I share it as is, in case it helps someone.

> **100 % vibecoding.** All the code in this repository was written by an AI (Claude Code, by
> Anthropic), from my instructions, tests and feedback. I did not write a single line of it by hand.

The interface, the messages and the code comments are in French.

**Download the app (Windows, macOS, Linux): [download page](https://voxjusticia.github.io/morpheus/telecharger/).**
Everything is included (Python, OpenCascade, NVIDIA GPU acceleration). On Windows, the small installer
installs for your account only (no admin rights); run it again to update or uninstall, it only removes
what it installed itself.

### Disclaimer

- **This is not a medical device.** This software is neither certified nor validated for clinical use.
  Any part it produces must be checked by a qualified person before use.
- The software is provided **without any warranty** (see [LICENSE](LICENSE)). Use it at your own risk.
- No scan and no patient data are included in this repository.
- Personal project: no support is guaranteed. You may open an issue, but an answer may take a long time,
  or never come.

### Installation (Windows)

Python 3.12 or newer.

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

Optional, with an NVIDIA graphics card (recent driver): `.venv\Scripts\python -m pip install -r requirements-gpu.txt`.
Distance computations then run on the GPU. Without it, everything runs on all CPU cores with exactly
the same results (`MORPHEUS_GPU=0` forces the CPU). On a laptop, plug in the charger: on battery, Windows
throttles the CPU and GPU heavily.

### Usage

- Graphical interface: double-click **`Lancer l'application.bat`** (or `.venv\Scripts\python -m morpheus`,
  optionally followed by a scan or project file to open).
  To get a desktop and Start menu shortcut, run once `.venv\Scripts\python -m morpheus.raccourci`.
- Each setting has a **?** button showing a dimensioned diagram; the same pages are in
  [docs/PARAMETRES.md](docs/PARAMETRES.md) (French and English). The check box in a group title adds or
  removes that part of the mold; "Générer" (generate) stays greyed out while something required is missing.
- In the 3D view: left click + drag to rotate, wheel to zoom; to place a point (zone outline, injection
  point), choose the action, then left click **without dragging** on the skin.
- Zones: outline points are joined to their nearest neighbours on the skin, whatever the click order. After
  closing the outline, the regions it separates are coloured; click the one to thicken.
- Command line: see [Ligne de commande](#ligne-de-commande) above (`zones`, `epaissir` = thicken,
  `moule` = full mold). Any default value (`DEFAULTS` in `morpheus/moule.py`) can be changed with
  `--param name=value`.

A full mold takes about 8 to 15 minutes depending on the scan and the machine (the CAD part, the longest
one, runs on a single CPU core).

### License

[MIT](LICENSE): you may reuse, modify and redistribute this code, provided you keep the copyright notice
and the license text.
