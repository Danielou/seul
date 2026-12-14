#!/usr/bin/env python3
"""seul: find the precious files that exist in only one copy.

"seul" is French for "alone". It walks directories READ-ONLY and, for each
precious file (photos, scans, documents, notes, 3D models, audio, video),
looks for an identical twin "elsewhere": a local folder that is replicated to
other machines, a remote host over ssh, or an rclone remote (Google Drive,
S3...). Files with no twin anywhere are reported. Nothing else happens.

Guarantees: walked files are only ever opened read-only; seul never deletes,
moves, copies, renames or modifies anything and never generates an action
script; the only file it may write is the report asked for with -o, and it
refuses to overwrite an existing file. Over ssh it only runs find and md5sum;
with rclone, only lsjson.

License: MIT. See README.md and man seul.
"""
import argparse, collections, hashlib, json, locale, os, shlex, stat, subprocess, sys, time

__version__ = "0.1.0"
BLOCK = 1 << 20
CATEGORIES = {
    "image": "jpg jpeg png tif tiff bmp gif webp heic heif raw cr2 cr3 nef arw dng xcf kra psd svg",
    "document": "pdf djvu odt ods odp doc docx xls xlsx ppt pptx rtf txt epub ged",
    "note": "md markdown org canvas",
    "3d": "stl obj 3mf step stp scad blend fcstd ply glb gltf dxf gcode",
    "audio": "wav flac mp3 ogg opus m4a aac aif aiff mid midi",
    "video": "mp4 mkv mov avi webm mts m2ts",
    "archive": "zip 7z tar gz tgz bz2 xz rar",
}
EXT = {e: c for c, s in CATEGORIES.items() for e in s.split()}
DEFAULT_EXCLUDES = [".cache", ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv",
                    ".tox", ".local/share/Trash", ".Trash", ".local/share/flatpak", ".var/app",
                    ".cargo", ".rustup", ".npm", ".nvm", "site-packages", ".mozilla",
                    ".config/google-chrome", ".config/chromium", "snap", "lost+found"]

# --- messages: English by default, French when LANG/LC_ALL starts with "fr" ---
FR = {
    "Find precious files that exist in only one copy.\nRead-only: never deletes, moves or copies anything.":
        "Liste les fichiers précieux qui n'existent qu'en un seul exemplaire.\nLecture seule : n'efface, ne déplace, ne copie rien.",
    "directories to walk (default: ~)": "dossiers à parcourir (défaut : ~)",
    "local folder whose content is replicated elsewhere (synced or backed up off this machine); repeatable":
        "dossier local dont le contenu est répliqué ailleurs (synchronisé ou sauvegardé hors de cette machine) ; répétable",
    "copies on another machine, e.g. nas:/srv/photos; repeatable": "copies sur une autre machine, ex. nas:/srv/photos ; répétable",
    "copies on an rclone remote, e.g. gdrive:; repeatable (can be slow)": "copies sur un remote rclone, ex. gdrive: ; répétable (peut être lent)",
    "only keep these categories; repeatable (default: all)": "ne garder que ces catégories ; répétable (défaut : toutes)",
    "every file, even outside the categories": "tous les fichiers, même hors catégories",
    "skip smaller files (default 10k; suffixes k m g)": "ignorer les fichiers plus petits (défaut 10k ; suffixes k m g)",
    "directory name or absolute path to skip; repeatable": "nom de dossier ou chemin absolu à sauter ; répétable",
    "do not skip caches, venvs, .git…": "ne pas sauter caches, venvs, .git…",
    "follow symbolic links to directories": "suivre les liens symboliques de dossiers",
    "group the report N levels under each walked directory (default 2)": "regrouper le rapport à N niveaux sous chaque dossier parcouru (défaut 2)",
    "files listed per directory (default 10, 0 = all)": "fichiers listés par dossier (défaut 10, 0 = tous)",
    "also list files that have a twin, and where": "lister aussi les fichiers qui ont un jumeau, et où",
    "report format": "format du rapport",
    "write the report to a NEW file": "écrire le rapport dans un fichier NEUF",
    "no progress on stderr": "pas de progression sur stderr",
    "usage: ": "usage : ", "positional arguments": "arguments", "options": "options",
    "show this help message and exit": "affiche cette aide et quitte",
    "show program's version number and exit": "affiche la version et quitte",
    "%(prog)s: error: %(message)s\n": "%(prog)s : erreur : %(message)s\n",
    "invalid choice: %(value)r (choose from %(choices)s)": "choix invalide : %(value)r (au choix : %(choices)s)",
    "unrecognized arguments: %s": "arguments inconnus : %s",
    "EPILOG": None,
    "no 'elsewhere' given (--elsewhere, --ssh, --rclone): nothing to compare against.":
        "aucun « ailleurs » donné (--elsewhere, --ssh, --rclone) : rien à comparer.",
    "{} already exists; seul never overwrites a file.": "{} existe déjà ; seul n'écrase jamais un fichier.",
    "Indexing copies elsewhere:": "Index des copies ailleurs :",
    "  {}: {} files indexed in {:.0f} s": "  {} : {} fichiers indexés en {:.0f} s",
    "Walking:": "Parcours :", "  {} files…": "  {} fichiers…", "  {} files examined.": "  {} fichiers examinés.",
    "! unreadable: {}": "! illisible : {}", "Report: {}": "Rapport : {}",
    "# Files that exist in only one copy": "# Fichiers en un seul exemplaire",
    "- Walked: {}": "- Parcouru : {}", "- Elsewhere: {}": "- Ailleurs : {}",
    "- Examined: {} files; **alone: {} ({})**; already elsewhere: {}":
        "- Examinés : {} fichiers ; **seuls : {} ({})** ; déjà ailleurs : {}",
    "## By category": "## Par catégorie", "| Category | Size alone |": "| Catégorie | Taille seule |",
    "## By directory, heaviest first": "## Par dossier, du plus lourd au plus léger",
    "### {}: {} file(s), {}": "### {} : {} fichier(s), {}",
    "- … and {} more": "- … et {} autres", "## Already elsewhere": "## Déjà ailleurs",
}
EPILOG_EN = ("Examples:\n"
             "  seul ~/Pictures --elsewhere ~/Nextcloud\n"
             "  seul ~ --ssh nas:/srv/backup -o ~/seul-report.md\n"
             "  seul ~/Pictures -c image -m 100k --list 0 --rclone gdrive:Photos\n"
             "Exit status: 0 nothing alone, 1 at least one file alone, 2 error.\n"
             "Full manual: man seul")
EPILOG_FR = ("Exemples :\n"
             "  seul ~/Images --elsewhere ~/Nextcloud\n"
             "  seul ~ --ssh nas:/srv/sauvegarde -o ~/seul-rapport.md\n"
             "  seul ~/Images -c image -m 100k --list 0 --rclone gdrive:Photos\n"
             "Code de retour : 0 rien de seul, 1 au moins un fichier seul, 2 erreur.\n"
             "Manuel complet : man seul")


def _lang_fr():
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        val = os.environ.get(var)
        if val:
            return val.lower().startswith("fr")
    return False


IS_FR = _lang_fr()


def _(s):
    return FR.get(s, s) if IS_FR else s


argparse._ = _          # translate argparse's own strings too
args = None
excludes = []


def say(msg):
    if not args.quiet:
        print(msg, file=sys.stderr, flush=True)


def human(n):
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if n < 1024 or unit == "TiB":
            txt = f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
            return txt.replace(".", ",") if IS_FR else txt
        n /= 1024


def parse_size(s):
    s = s.strip().lower().replace(",", ".")
    mult = {"k": 1024, "m": 1024**2, "g": 1024**3, "t": 1024**4}
    if s.endswith(("b", "o")):
        s = s[:-1]
    if s and s[-1] in mult:
        return int(float(s[:-1]) * mult[s[-1]])
    return int(float(s))


def md5_file(path):
    """Full-content MD5; the file is opened read-only (O_NOATIME when allowed)."""
    flags = os.O_RDONLY | getattr(os, "O_NOATIME", 0)
    try:
        fd = os.open(path, flags)
    except PermissionError:
        fd = os.open(path, os.O_RDONLY)
    h = hashlib.md5(usedforsecurity=False)
    try:
        while True:
            b = os.read(fd, BLOCK)
            if not b:
                break
            h.update(b)
    finally:
        os.close(fd)
    return h.hexdigest()


def is_excluded(path, patterns):
    p = path + "/"
    return any(f"/{m}/" in p or p.startswith(m.rstrip("/") + "/") for m in patterns)


def category(name):
    return EXT.get(os.path.splitext(name)[1].lower().lstrip("."))


def walk(root, patterns, keep, follow):
    """Yield (path, size, dev, inode, category). Reads metadata only."""
    for d, subdirs, files in os.walk(root, followlinks=follow,
                                     onerror=lambda e: say(_("! unreadable: {}").format(e.filename))):
        subdirs[:] = [s for s in subdirs if not is_excluded(os.path.join(d, s), patterns)]
        for f in files:
            path = os.path.join(d, f)
            cat = category(f)
            if not keep(cat):
                continue
            try:
                st = os.lstat(path)
            except OSError as e:
                say(f"! {path}: {e.strerror}")
                continue
            if stat.S_ISREG(st.st_mode):
                yield path, st.st_size, st.st_dev, st.st_ino, cat or "other"


class Elsewhere:
    """A place where a twin counts as a second copy."""

    def __init__(self, kind, target):
        self.kind, self.target = kind, target
        self.by_size = collections.defaultdict(list)
        self.md5 = {}
        self.name = f"{kind}:{target}"

    def index(self, min_size):
        t0 = time.time()
        if self.kind == "local":
            for path, size, *_rest in walk(self.target, excludes, lambda c: True, False):
                if size >= min_size:
                    self.by_size[size].append(path)
        elif self.kind == "ssh":
            host, rpath = self.target.split(":", 1)
            cmd = f"find {shlex.quote(rpath or '.')} -type f -size +{max(min_size - 1, 0)}c -printf '%s\\t%p\\0'"
            r = subprocess.run(["ssh", "-o", "BatchMode=yes", host, cmd], capture_output=True, timeout=3600)
            if r.returncode not in (0, 1):
                raise RuntimeError(f"ssh {host}: {r.stderr.decode(errors='replace')[-300:]}")
            for line in r.stdout.split(b"\0"):
                if line:
                    size, path = line.decode(errors="surrogateescape").split("\t", 1)
                    self.by_size[int(size)].append(path)
        elif self.kind == "rclone":
            r = subprocess.run(["rclone", "lsjson", "-R", "--files-only", "--hash", "--hash-type", "md5",
                                self.target], capture_output=True, text=True, timeout=7200)
            if r.returncode != 0:
                raise RuntimeError(f"rclone {self.target}: {r.stderr[-300:]}")
            for o in json.loads(r.stdout or "[]"):
                size = o.get("Size", -1)
                if size >= min_size:
                    self.by_size[size].append(o["Path"])
                    h = (o.get("Hashes") or {}).get("md5")
                    if h:
                        self.md5[o["Path"]] = h
        n = sum(len(v) for v in self.by_size.values())
        say(_("  {}: {} files indexed in {:.0f} s").format(self.name, n, time.time() - t0))

    def prefetch(self, sizes):
        """Hash every candidate of these sizes at once (one ssh call instead of one per size)."""
        if self.kind == "ssh":
            self._hash_missing([p for s in sizes for p in self.by_size.get(s, [])])

    def hashes(self, size):
        """Hashes of the files of this size, computed on demand."""
        self._hash_missing(self.by_size.get(size, []))
        return {self.md5.get(p) for p in self.by_size.get(size, [])} - {None}

    def _hash_missing(self, paths):
        missing = [p for p in paths if p not in self.md5]
        if missing and self.kind == "local":
            for p in missing:
                try:
                    self.md5[p] = md5_file(p)
                except OSError:
                    self.md5[p] = None
        elif missing and self.kind == "ssh":
            host = self.target.split(":", 1)[0]
            r = subprocess.run(["ssh", "-o", "BatchMode=yes", host, "xargs -0 md5sum --"],
                               input=b"\0".join(p.encode(errors="surrogateescape") for p in missing),
                               capture_output=True, timeout=7200)
            for line in r.stdout.decode(errors="surrogateescape").splitlines():
                h, _sep, p = line.partition("  ")
                self.md5[p.lstrip("*")] = h.lstrip("\\")
            for p in missing:
                self.md5.setdefault(p, None)


def analyse():
    places = [Elsewhere("local", os.path.realpath(os.path.expanduser(d))) for d in args.elsewhere]
    places += [Elsewhere("ssh", s) for s in args.ssh]
    places += [Elsewhere("rclone", r) for r in args.rclone]
    if not places:
        print("seul: " + _("no 'elsewhere' given (--elsewhere, --ssh, --rclone): nothing to compare against."),
              file=sys.stderr)
        sys.exit(2)
    say(_("Indexing copies elsewhere:"))
    for pl in places:
        pl.index(args.min_size)
    local_roots = [pl.target for pl in places if pl.kind == "local"]
    cats = set(args.category or CATEGORIES)
    keep = (lambda c: True) if args.all else (lambda c: c in cats)
    results, seen, n = [], set(), 0
    say(_("Walking:"))
    found = []
    for root in args.dirs:
        root = os.path.realpath(os.path.expanduser(root))
        patterns = excludes + [r for r in local_roots if r != root]
        for path, size, dev, ino, cat in walk(root, patterns, keep, args.follow_links):
            if size < args.min_size or (dev, ino) in seen:
                continue
            seen.add((dev, ino))
            found.append((root, path, size, cat))
    sizes = {f[2] for f in found}
    for pl in places:
        pl.prefetch(sizes & pl.by_size.keys())
    for root, path, size, cat in found:
        n += 1
        if n % 5000 == 0:
            say(_("  {} files…").format(n))
        where = []
        if any(size in pl.by_size for pl in places):
            try:
                h = md5_file(path)
            except OSError as e:
                say(f"! {path}: {e.strerror}")
                continue
            where = [pl.name for pl in places if size in pl.by_size and h in pl.hashes(size)]
        results.append({"path": path, "size": size, "category": cat, "elsewhere": where, "root": root})
    say(_("  {} files examined.").format(n))
    return results, places


def group_dir(r):
    rel = os.path.relpath(os.path.dirname(r["path"]), r["root"])
    parts = [] if rel == "." else rel.split(os.sep)
    return os.path.join(r["root"], *parts[:args.depth])


def report(results, places):
    alone = [r for r in results if not r["elsewhere"]]
    twins = [r for r in results if r["elsewhere"]]
    if args.format == "json":
        return json.dumps({"version": __version__, "elsewhere": [p.name for p in places],
                           "alone": alone, "twins": twins if args.twins else len(twins)},
                          ensure_ascii=False, indent=1) + "\n"
    if args.format == "tsv":
        lines = ["state\tsize\tcategory\tpath\telsewhere"]
        for r in alone + (twins if args.twins else []):
            lines.append(f"{'alone' if not r['elsewhere'] else 'twin'}\t{r['size']}\t{r['category']}\t"
                         f"{r['path']}\t{','.join(r['elsewhere'])}")
        return "\n".join(lines) + "\n"
    by_dir = collections.defaultdict(list)
    for r in alone:
        by_dir[group_dir(r)].append(r)
    per_cat = collections.Counter()
    for r in alone:
        per_cat[r["category"]] += r["size"]
    total = sum(r["size"] for r in alone)
    out = [_("# Files that exist in only one copy") + "\n",
           f"{time.strftime('%Y-%m-%d %H:%M')} · seul {__version__}\n",
           _("- Walked: {}").format(", ".join(args.dirs)),
           _("- Elsewhere: {}").format(", ".join(p.name for p in places)),
           _("- Examined: {} files; **alone: {} ({})**; already elsewhere: {}").format(
               len(results), len(alone), human(total), len(twins)) + "\n",
           _("## By category") + "\n", _("| Category | Size alone |"), "|---|---|"]
    out += [f"| {c} | {human(t)} |" for c, t in per_cat.most_common()]
    out += ["", _("## By directory, heaviest first") + "\n"]
    for d, rs in sorted(by_dir.items(), key=lambda kv: -sum(r["size"] for r in kv[1])):
        out.append(_("### {}: {} file(s), {}").format(d, len(rs), human(sum(r["size"] for r in rs))))
        rs.sort(key=lambda r: -r["size"])
        shown = rs if args.list == 0 else rs[:args.list]
        out += [f"- {human(r['size'])} · {os.path.relpath(r['path'], d)}" for r in shown]
        if len(shown) < len(rs):
            out.append(_("- … and {} more").format(len(rs) - len(shown)))
        out.append("")
    if args.twins:
        out += [_("## Already elsewhere") + "\n"] + [f"- {r['path']} → {', '.join(r['elsewhere'])}" for r in twins]
    return "\n".join(out) + "\n"


def build_parser():
    env_else = [p for p in os.environ.get("SEUL_ELSEWHERE", "").split(os.pathsep) if p]
    ap = argparse.ArgumentParser(
        prog="seul", formatter_class=argparse.RawDescriptionHelpFormatter,
        description=_("Find precious files that exist in only one copy.\nRead-only: never deletes, moves or copies anything."),
        epilog=EPILOG_FR if IS_FR else EPILOG_EN)
    ap.add_argument("dirs", nargs="*", default=[os.path.expanduser("~")], metavar="DIR",
                    help=_("directories to walk (default: ~)"))
    ap.add_argument("-e", "--elsewhere", action="append", default=env_else, metavar="DIR",
                    help=_("local folder whose content is replicated elsewhere (synced or backed up off this machine); repeatable"))
    ap.add_argument("-s", "--ssh", action="append", default=[], metavar="HOST:PATH",
                    help=_("copies on another machine, e.g. nas:/srv/photos; repeatable"))
    ap.add_argument("-r", "--rclone", action="append", default=[], metavar="REMOTE:PATH",
                    help=_("copies on an rclone remote, e.g. gdrive:; repeatable (can be slow)"))
    ap.add_argument("-c", "--category", action="append", choices=sorted(CATEGORIES),
                    help=_("only keep these categories; repeatable (default: all)"))
    ap.add_argument("-a", "--all", action="store_true", help=_("every file, even outside the categories"))
    ap.add_argument("-m", "--min-size", type=parse_size, default=parse_size("10k"), metavar="SIZE",
                    help=_("skip smaller files (default 10k; suffixes k m g)"))
    ap.add_argument("-x", "--exclude", action="append", default=[], metavar="PATTERN",
                    help=_("directory name or absolute path to skip; repeatable"))
    ap.add_argument("--no-default-excludes", action="store_true", help=_("do not skip caches, venvs, .git…"))
    ap.add_argument("-L", "--follow-links", action="store_true", help=_("follow symbolic links to directories"))
    ap.add_argument("-d", "--depth", type=int, default=2, metavar="N",
                    help=_("group the report N levels under each walked directory (default 2)"))
    ap.add_argument("-l", "--list", type=int, default=10, metavar="N",
                    help=_("files listed per directory (default 10, 0 = all)"))
    ap.add_argument("-t", "--twins", action="store_true", help=_("also list files that have a twin, and where"))
    ap.add_argument("-f", "--format", choices=["md", "tsv", "json"], default="md", help=_("report format"))
    ap.add_argument("-o", "--output", metavar="FILE", help=_("write the report to a NEW file"))
    ap.add_argument("-q", "--quiet", action="store_true", help=_("no progress on stderr"))
    ap.add_argument("-V", "--version", action="version", version=f"seul {__version__}")
    return ap


def main():
    global args, excludes
    args = build_parser().parse_args()
    excludes = ([] if args.no_default_excludes else list(DEFAULT_EXCLUDES)) + args.exclude
    if args.output and os.path.exists(args.output):
        print("seul: " + _("{} already exists; seul never overwrites a file.").format(args.output), file=sys.stderr)
        return 2
    try:
        results, places = analyse()
    except (RuntimeError, subprocess.TimeoutExpired) as e:
        print(f"seul: {e}", file=sys.stderr)
        return 2
    text = report(results, places)
    if args.output:
        with open(args.output, "x", encoding="utf-8") as f:   # "x": fails if the file exists
            f.write(text)
        say(_("Report: {}").format(args.output))
    else:
        sys.stdout.write(text)
    return 1 if any(not r["elsewhere"] for r in results) else 0


def entry():
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except BrokenPipeError:
        sys.exit(0)


if __name__ == "__main__":
    entry()
