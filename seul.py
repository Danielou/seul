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
refuses to overwrite an existing file. Besides that report, seul keeps one
file of its own: a cache of the hashes it computed ($XDG_CACHE_HOME/seul/
hashes.sqlite, disable with --no-cache), so the next run only reads what
changed. Over ssh it only runs find, stat (BusyBox hosts) and md5sum; with rclone, only lsjson.

License: MIT. See README.md and man seul.
"""
import argparse, collections, concurrent.futures, hashlib, json, os, re, shlex, sqlite3, stat
import subprocess, sys, threading, time

__version__ = "0.2.0"
BLOCK = 1 << 20
QUICK = 64 << 10          # quick hash: first and last 64 KiB
CACHE_DAYS = 180          # a cached hash older than this is read again (catches silent bit rot)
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
    "only files modified or arrived since then: 7d, 12h, 2w or YYYY-MM-DD":
        "seulement les fichiers modifiés ou arrivés depuis : 7d, 12h, 2w ou AAAA-MM-JJ",
    "files hashed in parallel (default 4)": "fichiers lus en parallèle (défaut 4)",
    "do not read or write the hash cache": "ne pas lire ni écrire le cache des empreintes",
    "re-read files whose cached hash is older than N days (default 180)":
        "relire les fichiers dont l'empreinte en cache a plus de N jours (défaut 180)",
    "invalid duration: {}": "durée invalide : {}",
    "- Since: {}": "- Depuis : {}",
    "  hash cache: {} reused, {} computed": "  cache des empreintes : {} reprises, {} calculées",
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


def parse_since(s):
    """'7d', '12h', '2w' or 'YYYY-MM-DD' -> epoch seconds."""
    m = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*([hdwj]|sem)\s*", s.lower())
    if m:
        unit = {"h": 3600, "d": 86400, "j": 86400, "w": 604800, "sem": 604800}[m.group(2)]
        return time.time() - float(m.group(1).replace(",", ".")) * unit
    try:
        return time.mktime(time.strptime(s.strip(), "%Y-%m-%d"))
    except ValueError:
        raise argparse.ArgumentTypeError(_("invalid duration: {}").format(s))


def _open_ro(path):
    try:
        return os.open(path, os.O_RDONLY | getattr(os, "O_NOATIME", 0))
    except PermissionError:
        return os.open(path, os.O_RDONLY)


def quick_md5(path, size):
    """MD5 of the first and last 64 KiB: tells most different files apart without reading them."""
    fd = _open_ro(path)
    try:
        h = hashlib.md5(usedforsecurity=False)
        h.update(os.pread(fd, QUICK, 0))
        if size > QUICK:
            h.update(os.pread(fd, QUICK, max(QUICK, size - QUICK)))
        return h.hexdigest()
    finally:
        os.close(fd)


def md5_file(path):
    """Full-content MD5; the file is opened read-only (O_NOATIME when allowed)."""
    fd = _open_ro(path)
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


class HashCache:
    """Hashes kept between runs. An entry is trusted while size and mtime are unchanged."""

    def __init__(self, path):
        self.path, self.data, self.dirty, self.lock = path, {}, set(), threading.Lock()
        self.hits = self.misses = 0
        if path and os.path.exists(path):
            with sqlite3.connect(path) as db:
                old = time.time() - args.cache_days * 86400
                try:
                    rows = db.execute("SELECT place, path, size, mtime, quick, full FROM h2 WHERE checked > ?",
                                      (old,)).fetchall()
                except sqlite3.OperationalError:     # first run, or cache from 0.1
                    rows = []
                for place, p, size, mtime, quick, full in rows:
                    self.data[(place, p)] = (size, mtime, quick, full)

    def get(self, place, path, size, mtime):
        e = self.data.get((place, path))
        if e and e[0] == size and e[1] == mtime:
            return e[2], e[3]
        return None, None

    def put(self, place, path, size, mtime, quick=None, full=None):
        with self.lock:
            old = self.data.get((place, path))
            if old and old[0] == size and old[1] == mtime:
                quick, full = quick or old[2], full or old[3]
            self.data[(place, path)] = (size, mtime, quick, full)
            self.dirty.add((place, path))

    def save(self):
        if not self.path or not self.dirty:
            return
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS h2 (place TEXT, path TEXT, size INT, mtime INT,"
                       " quick TEXT, full TEXT, checked REAL, PRIMARY KEY (place, path))")
            now = time.time()
            db.executemany("INSERT OR REPLACE INTO h2 VALUES (?,?,?,?,?,?,?)",
                           [(k[0], k[1], *self.data[k], now) for k in self.dirty])


cache = HashCache(None)


def local_hash(path, size, mtime, full):
    """Quick hash, and full hash when asked, of a local file, through the cache."""
    q, f = cache.get("local", path, size, mtime)
    if q and (f or not full):
        cache.hits += 1
        return q, f
    cache.misses += 1
    if size <= 2 * QUICK:              # small file: the full hash is as cheap as the quick one
        f = f or md5_file(path)
        q = f
    else:
        q = q or quick_md5(path, size)
        if full and not f:
            f = md5_file(path)
    cache.put("local", path, size, mtime, q, f)
    return q, f


def is_excluded(path, patterns):
    p = path + "/"
    return any(f"/{m}/" in p or p.startswith(m.rstrip("/") + "/") for m in patterns)


def category(name):
    return EXT.get(os.path.splitext(name)[1].lower().lstrip("."))


def walk(root, patterns, keep, follow):
    """Yield (path, size, dev, inode, category, mtime_ns, changed_s). Reads metadata only."""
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
                yield (path, st.st_size, st.st_dev, st.st_ino, cat or "other", st.st_mtime_ns,
                       max(st.st_mtime, st.st_ctime))


def run_ssh(host, cmd, input=None):
    """ssh in batch mode (keys, never a password prompt). SEUL_SSH replaces the ssh command (tests)."""
    return subprocess.run([*shlex.split(os.environ.get("SEUL_SSH", "ssh")), "-o", "BatchMode=yes", host, cmd],
                          input=input, capture_output=True, timeout=7200)


class Elsewhere:
    """A place where a twin counts as a second copy."""

    def __init__(self, kind, target):
        self.kind, self.target = kind, target
        self.by_size = collections.defaultdict(list)    # size -> [(path, mtime)]
        self.md5 = {}                                   # path -> full md5 (ssh, rclone)
        self.cache_place = f"ssh:{target.split(':', 1)[0]}" if kind == "ssh" else kind
        self.name = f"{kind}:{target}"

    def index(self, min_size):
        t0 = time.time()
        if self.kind == "local":
            for path, size, _d, _i, _c, mtime, _ch in walk(self.target, excludes, lambda c: True, False):
                if size >= min_size:
                    self.by_size[size].append((path, mtime))
        elif self.kind == "ssh":
            host, rpath = self.target.split(":", 1)
            where = f"find {shlex.quote(rpath or '.')} -type f -size +{max(min_size - 1, 0)}c"
            r = run_ssh(host, where + " -printf '%s\\t%T@\\t%p\\0'")
            if not r.stdout and b"printf" in r.stderr:
                # BusyBox find (many NAS firmwares) has no -printf: ask stat instead.
                # One line per file, so a file name containing a newline would be misread.
                r = run_ssh(host, where + " -exec stat -c '%s %Y %n' {} +")
                if r.returncode not in (0, 1):
                    raise RuntimeError(f"ssh {host}: {r.stderr.decode(errors='replace')[-300:]}")
                for line in r.stdout.decode(errors="surrogateescape").splitlines():
                    size, mtime, path = line.split(" ", 2)
                    self.by_size[int(size)].append((path, int(mtime) * 1000))
            elif r.returncode not in (0, 1):
                raise RuntimeError(f"ssh {host}: {r.stderr.decode(errors='replace')[-300:]}")
            else:
                for line in r.stdout.split(b"\0"):
                    if line:
                        size, mtime, path = line.decode(errors="surrogateescape").split("\t", 2)
                        self.by_size[int(size)].append((path, int(float(mtime) * 1000)))
        elif self.kind == "rclone":
            r = subprocess.run(["rclone", "lsjson", "-R", "--files-only", "--hash", "--hash-type", "md5",
                                self.target], capture_output=True, text=True, timeout=7200)
            if r.returncode != 0:
                raise RuntimeError(f"rclone {self.target}: {r.stderr[-300:]}")
            for o in json.loads(r.stdout or "[]"):
                size = o.get("Size", -1)
                if size >= min_size:
                    self.by_size[size].append((o["Path"], 0))
                    h = (o.get("Hashes") or {}).get("md5")
                    if h:
                        self.md5[o["Path"]] = h
        n = sum(len(v) for v in self.by_size.values())
        say(_("  {}: {} files indexed in {:.0f} s").format(self.name, n, time.time() - t0))

    def prefetch(self, sizes):
        """Hash every candidate of these sizes at once (one ssh call instead of one per size)."""
        if self.kind == "ssh":
            self._hash_missing([e for s in sizes for e in self.by_size.get(s, [])])

    def has_twin(self, size, quick, full_of_source):
        """True if a file of this place has the same content. full_of_source() hashes the source lazily."""
        cands = self.by_size.get(size, [])
        if self.kind == "local":
            for path, mtime in cands:
                try:
                    q, _f = local_hash(path, size, mtime, False)
                    if q == quick and local_hash(path, size, mtime, True)[1] == full_of_source():
                        return True
                except OSError:
                    continue
            return False
        self._hash_missing(cands)
        full = full_of_source()
        return any(self.md5.get(p) == full for p, _m in cands)

    def _hash_missing(self, entries):
        missing = []
        for p, mtime in entries:
            if p in self.md5:
                continue
            if self.kind == "ssh":
                e = cache.data.get((self.cache_place, p))
                if e and e[1] == mtime and e[3]:
                    self.md5[p] = e[3]
                    cache.hits += 1
                    continue
            missing.append((p, mtime))
        if missing and self.kind == "ssh":
            cache.misses += len(missing)
            mtimes = dict(missing)
            missing = [p for p, _m in missing]
            host = self.target.split(":", 1)[0]
            r = run_ssh(host, "xargs -0 md5sum", input=b"\0".join(p.encode(errors="surrogateescape") for p in missing))
            for line in r.stdout.decode(errors="surrogateescape").splitlines():
                h, _sep, p = line.partition("  ")
                p, h = p.lstrip("*"), h.lstrip("\\")
                self.md5[p] = h
                if p in mtimes:
                    cache.put(self.cache_place, p, None, mtimes[p], None, h)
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
        for path, size, dev, ino, cat, mtime, changed in walk(root, patterns, keep, args.follow_links):
            if size < args.min_size or (dev, ino) in seen:
                continue
            if args.since is not None and changed < args.since:
                continue
            seen.add((dev, ino))
            found.append((root, path, size, cat, mtime))
    sizes = {f[2] for f in found}
    for pl in places:
        pl.prefetch(sizes & pl.by_size.keys())

    def check(item):
        root, path, size, cat, mtime = item
        where = []
        if any(size in pl.by_size for pl in places):
            quick, full = local_hash(path, size, mtime, False)
            memo = [full]

            def full_of_source():
                if memo[0] is None:
                    memo[0] = local_hash(path, size, mtime, True)[1]
                return memo[0]
            where = [pl.name for pl in places if size in pl.by_size and pl.has_twin(size, quick, full_of_source)]
        return {"path": path, "size": size, "category": cat, "elsewhere": where, "root": root}

    with concurrent.futures.ThreadPoolExecutor(max(1, args.jobs)) as pool:
        futures = {pool.submit(check, item): item for item in found}
        for fut in concurrent.futures.as_completed(futures):
            n += 1
            if n % 5000 == 0:
                say(_("  {} files…").format(n))
            try:
                results.append(fut.result())
            except OSError as e:
                say(f"! {futures[fut][1]}: {e.strerror}")
    results.sort(key=lambda r: r["path"])
    say(_("  {} files examined.").format(n))
    say(_("  hash cache: {} reused, {} computed").format(cache.hits, cache.misses))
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
           *([_("- Since: {}").format(time.strftime("%Y-%m-%d %H:%M", time.localtime(args.since)))]
             if args.since is not None else []),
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
    ap.add_argument("--since", type=parse_since, metavar="WHEN",
                    help=_("only files modified or arrived since then: 7d, 12h, 2w or YYYY-MM-DD"))
    ap.add_argument("-j", "--jobs", type=int, default=4, metavar="N", help=_("files hashed in parallel (default 4)"))
    ap.add_argument("--no-cache", action="store_true", help=_("do not read or write the hash cache"))
    ap.add_argument("--cache-days", type=int, default=CACHE_DAYS, metavar="N",
                    help=_("re-read files whose cached hash is older than N days (default 180)"))
    ap.add_argument("-o", "--output", metavar="FILE", help=_("write the report to a NEW file"))
    ap.add_argument("-q", "--quiet", action="store_true", help=_("no progress on stderr"))
    ap.add_argument("-V", "--version", action="version", version=f"seul {__version__}")
    return ap


def main():
    global args, excludes, cache
    args = build_parser().parse_args()
    if not args.no_cache:
        base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
        cache = HashCache(os.path.join(base, "seul", "hashes.sqlite"))
    excludes = ([] if args.no_default_excludes else list(DEFAULT_EXCLUDES)) + args.exclude
    if args.output and os.path.exists(args.output):
        print("seul: " + _("{} already exists; seul never overwrites a file.").format(args.output), file=sys.stderr)
        return 2
    try:
        results, places = analyse()
    except (RuntimeError, subprocess.TimeoutExpired) as e:
        print(f"seul: {e}", file=sys.stderr)
        return 2
    finally:
        cache.save()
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
