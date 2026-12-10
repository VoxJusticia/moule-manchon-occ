#!/bin/sh
# Mini installateur Linux, pour l'utilisateur courant (aucun sudo).
#   ./installer.sh          installe ; relancé : met à jour (autre version) ou désinstalle (même version)
#
# Installe dans ~/.local/share/morpheus et ajoute l'appli au menu (~/.local/share/applications).
# La désinstallation n'enlève que ce qu'il a lui-même posé (liste gardée dans .installe-par-installateur) :
# une version lancée depuis les sources et les moules générés (~/Documents/Morpheus) ne sont pas touchés.
set -e
NOM="Morpheus"
ICI="$(cd "$(dirname "$0")" && pwd)"
VERSION="$(cat "$ICI/VERSION" 2>/dev/null || echo 0)"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
DEST="$DATA/morpheus"
MARQUE="$DEST/.installe-par-installateur"
DESKTOP="$DATA/applications/morpheus.desktop"
ICONE="$DATA/icons/hicolor/256x256/apps/morpheus.png"
CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/morpheus"
FICHE="${XDG_CONFIG_HOME:-$HOME/.config}/LiensApplis/morpheus.json"

demander() {   # $1 question, réponses o/n
    printf "%s [o/N] " "$1"; read -r r; case "$r" in o|O|oui|y|Y) return 0;; *) return 1;; esac
}

desinstaller() {
    while IFS= read -r f; do
        [ -n "$f" ] && rm -f "$f"
    done < "$MARQUE"
    rm -rf "$DEST" "$CACHE"
    if [ -f "$FICHE" ] && grep -q "$DEST" "$FICHE"; then rm -f "$FICHE"; fi
    command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$DATA/applications" || true
    echo "$NOM désinstallé."
}

installer() {
    poses=""
    [ -f "$MARQUE" ] && poses="$(cat "$MARQUE")"     # mise à jour : on garde la liste de ce qu'on avait posé
    rm -rf "$DEST"
    mkdir -p "$DEST"
    cp -a "$ICI/$NOM/." "$DEST/"
    chmod +x "$DEST/$NOM" "$DEST/morpheus-cli"
    # entrée de menu et icône : seulement si absentes, ou si c'est nous qui les avions posées
    for f in "$DESKTOP" "$ICONE"; do
        if [ ! -e "$f" ] || printf '%s\n' "$poses" | grep -qx "$f"; then
            mkdir -p "$(dirname "$f")"
            case "$f" in
                *.png) cp "$DEST/_internal/morpheus/icone_main.png" "$f" ;;
                *) cat > "$f" <<EOF
[Desktop Entry]
Type=Application
Name=$NOM
Comment=Liner silicone et moule en CAO à partir d'un scan
Exec="$DEST/$NOM" %F
Icon=morpheus
Terminal=false
Categories=Graphics;Engineering;
MimeType=model/step;model/stl;application/sla;
EOF
                ;;
            esac
            poses="$poses
$f"
        fi
    done
    printf '%s\n' "$poses" | grep -v '^$' | sort -u > "$MARQUE"
    echo "$VERSION" > "$DEST/.version"
    command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$DATA/applications" || true
    echo "$NOM $VERSION installé dans $DEST (menu des applications)."
}

if [ -f "$MARQUE" ]; then
    ANCIENNE="$(cat "$DEST/.version" 2>/dev/null || echo ?)"
    if [ "$ANCIENNE" != "$VERSION" ]; then
        echo "$NOM $ANCIENNE est déjà installé."
        if demander "Mettre à jour vers $VERSION ?"; then installer
        elif demander "Le désinstaller ?"; then desinstaller
        fi
    else
        echo "$NOM $VERSION est déjà installé."
        if demander "Le désinstaller ?"; then desinstaller
        elif demander "Le réinstaller (réparation) ?"; then installer
        fi
    fi
elif [ -e "$DEST" ]; then
    echo "$DEST existe mais n'a pas été posé par cet installateur : rien n'est modifié."
    exit 1
else
    installer
fi
