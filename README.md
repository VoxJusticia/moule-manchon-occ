# Moule de manchon : version web (v0)

Version de départ de l'outil, qui tourne entièrement dans le navigateur (rien n'est envoyé sur un serveur :
le scan reste sur votre ordinateur). Utilisable ici : https://voxjusticia.github.io/moule-manchon-occ/

Cette version épaissit la peau en déplaçant ses sommets le long des normales lissées. La version Python
(branche `main`) la remplace par un vrai décalage à épaisseur variable et produit des pièces en CAO native.

- 100 % vibecoding : code écrit par une IA (Claude) à partir de mes consignes.
- Ce n'est pas un dispositif médical ; aucune garantie (voir [LICENSE](LICENSE)).
- Composants tiers et licences : [THIRD_PARTY.md](THIRD_PARTY.md).
- La page charge three.js (jsDelivr) et une police (Google Fonts) depuis internet.
