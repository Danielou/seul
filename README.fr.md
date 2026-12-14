# seul

**Liste les fichiers précieux qui n'existent qu'en un seul exemplaire.**

Vous avez une sauvegarde, un dossier synchronisé, un NAS, un Google Drive… mais lesquelles de
vos photos, de vos scans et de vos documents n'existent encore **qu'une fois**, sur un seul
disque ? `seul` répond à cette question, et à rien d'autre.

## Lecture seule, par principe

`seul` **n'efface, ne déplace, ne copie, ne renomme et ne modifie rien**, et ne vous fabrique
aucun script d'action. Il n'ouvre les fichiers qu'en lecture. Le seul fichier qu'il peut écrire
est le rapport demandé par `-o`, et il refuse d'écraser un fichier existant. Les tests vérifient
qu'un passage laisse chaque fichier identique, octet pour octet, avec la même date.

## Pourquoi

Une sauvegarde **sur la même machine** (second disque, dépôt restic ou Timeshift) rassure, mais
un vol, un incendie ou une surtension emportent les deux. `seul` ne compte une copie que si elle
est **ailleurs** : un dossier répliqué hors de la machine, une autre machine en ssh, un cloud par rclone.

## Exemples

```
seul ~/Images --elsewhere ~/Nextcloud
seul ~ --ssh nas:/srv/sauvegarde -o ~/seul-rapport.md
seul ~/Scans -c document -m 100k --list 0
```

Messages en français dès que `LANG` commence par `fr`. Manuel : `man/seul.fr.1`.
Le reste (installation, fonctionnement, outils voisins, limites) : voir README.md.

Licence MIT.
