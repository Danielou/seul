# seul

**Liste les fichiers précieux qui n'existent qu'en un seul exemplaire.**

Vous avez une sauvegarde, un dossier synchronisé, un NAS, un Google Drive… mais lesquelles de
vos photos, de vos scans et de vos documents n'existent encore **qu'une fois**, sur un seul
disque ? `seul` répond à cette question, et à rien d'autre.

## Lecture seule, par principe

`seul` **n'efface, ne déplace, ne copie, ne renomme et ne modifie rien**, et ne vous fabrique
aucun script d'action. Il n'ouvre les fichiers qu'en lecture. Le seul fichier qu'il peut écrire
est le rapport demandé par `-o`, et il refuse d'écraser un fichier existant. À côté, il garde
son propre cache d'empreintes dans `~/.cache/seul/hashes.sqlite` (`--no-cache` pour s'en passer). Les tests vérifient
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
seul ~ --since 7d --ssh nas:/srv/sauvegarde      # le travail de la semaine est-il à l'abri ?
```

Les empreintes sont gardées en cache (chemin, taille, date) : le passage suivant ne relit que
ce qui a changé. Une empreinte rapide (début et fin du fichier) écarte d'abord les faux
jumeaux, et quatre fichiers sont lus en parallèle (`-j`). Pour un contrôle chaque semaine :
`contrib/` contient un minuteur systemd et un script qui ne notifie que si un fichier récent
n'a aucune copie.

**Linux seulement**, par choix. Côté ssh, la machine distante doit avoir `find`, `md5sum` et `xargs`, version GNU ou BusyBox :
les distributions courantes comme la plupart des NAS (Synology, QNAP…) conviennent.

Messages en français dès que `LANG` commence par `fr`. Manuel : `man/seul.fr.1`.
Le reste (installation, fonctionnement, outils voisins, limites) : voir README.md.

Licence MIT.
