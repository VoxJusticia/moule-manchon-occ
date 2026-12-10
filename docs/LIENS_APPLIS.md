# Envoyer des fichiers entre applications / Sending files between apps

## Français

Morpheus peut recevoir un scan d'une autre application, et lui renvoyer les pièces générées
(noyau, demi-moules, liner), sans serveur ni réglage.

**Principe.** À chaque démarrage, chaque application compatible dépose une petite fiche JSON dans un
dossier partagé de l'utilisateur :

| Système | Dossier |
|---|---|
| Windows | `%APPDATA%\LiensApplis\` |
| macOS | `~/Library/Application Support/LiensApplis/` |
| Linux | `~/.config/LiensApplis/` (ou `$XDG_CONFIG_HOME/LiensApplis/`) |

```json
{
  "id": "morpheus",
  "nom": "Morpheus",
  "version": "1.3",
  "commande": ["C:\\...\\Morpheus.exe"],
  "dossier": "C:\\...",
  "ouvre": [".step", ".stp", ".stl", ".json"]
}
```

- `commande` : programme à lancer (et ses premiers arguments) ; les fichiers à ouvrir sont ajoutés à la fin.
- `dossier` (facultatif) : dossier de travail pour lancer la commande.
- `ouvre` : extensions que l'application sait ouvrir.

**Envoyer** = lire la fiche de l'autre application, puis lancer `commande + [fichier1, fichier2…]`.
Une fiche dont le programme n'existe plus (application désinstallée ou déplacée) est ignorée.

**Dans Morpheus :**
- recevoir : `Morpheus scan.step` (ou `python -m morpheus scan.step`) ouvre le scan ;
  un `.json` ouvre un projet ;
- envoyer : bouton **Envoyer les pièces vers…** (actif après un calcul), qui liste les applications
  compatibles déjà lancées une fois sur cet ordinateur.

Le code de référence tient en une centaine de lignes : [`morpheus/liens.py`](../morpheus/liens.py).

## English

Morpheus can receive a scan from another application and send the generated parts back
(core, half-molds, liner), with no server and no setup.

Each compatible application writes a small JSON card to a shared per-user folder at every start
(see the table above). To send files: read the other app's card and run `commande + [file1, file2…]`.
A card whose program no longer exists is ignored. In Morpheus, files given on the command line
are opened, and the **Envoyer les pièces vers…** button (enabled after a run) lists the compatible apps.
Reference implementation: [`morpheus/liens.py`](../morpheus/liens.py).
