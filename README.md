# seul

**Find the precious files that exist in only one copy.**

*seul* is French for *alone*. You have a backup, a synced folder, a NAS, a Google Drive…
but which of your photos, scans and documents are still in **one single copy**, on one
single disk? `seul` answers that question, and nothing else.

```
$ seul ~/Pictures --ssh nas:/srv/backup --elsewhere ~/Nextcloud
# Files that exist in only one copy
- Examined: 1494 files; **alone: 921 (1.4 GiB)**; already elsewhere: 573
### /home/me/Pictures/2012/finished-pieces: 161 file(s), 562.6 MiB
- 15.8 MiB · siamese-1/SAM_0605.png
...
```

## Read-only, by design

`seul` **never deletes, moves, copies, renames or modifies anything**, and never writes an
action script for you to run. Walked files are opened `O_RDONLY` only. The single file it
can write is the report you ask for with `-o`, and it refuses to overwrite an existing file.
Besides that, it keeps its own hash cache in `~/.cache/seul/hashes.sqlite` (`--no-cache` to
turn it off). Over ssh it only runs `find` and `md5sum`; with rclone, only `lsjson`.
The test suite checks that a run leaves every file byte-identical, with the same mtime.

## Why

Many people have a backup **on the same machine** (a second disk, a restic or Timeshift
repository) and feel safe. A theft, a fire or a power surge takes both. `seul` only counts a
copy as a copy if it lives **elsewhere**: a folder you know is replicated off the machine,
another host over ssh, or a cloud remote through rclone.

## How it works

1. Index the places *elsewhere* (local folders, `ssh host find`, `rclone lsjson --hash`).
2. Walk your directories, keeping precious categories (image, document, note, 3d, audio,
   video, archive) and skipping caches, `.git`, virtualenvs, trash…
3. For each file, look for twins of the same size elsewhere; if there are any, compare a
   **quick hash** (first and last 64 KiB) first, then the **full-content MD5** (computed
   remotely with `md5sum` over ssh, read from rclone's hash). Four files are read in parallel
   (`-j`).
4. Hashes are **cached** by path, size and modification time: the next run only reads what
   changed. Against an ssh host, a second run over 1,500 files went from 12 s to 0.75 s.
5. Report the files with no twin, grouped by directory, heaviest first (Markdown, TSV or JSON).
6. Exit status: `0` nothing alone, `1` something alone, `2` error. Usable in scripts and timers.

## Install

**Linux only**, by choice. Python ≥ 3.9, standard library only. `ssh` and `rclone` are needed only
for those options. Over ssh, the remote host needs `find`, `md5sum` and `xargs`: GNU or BusyBox, so ordinary
distributions and most NAS firmwares (Synology, QNAP…) both work. On a BusyBox host, `seul`
falls back to `stat`; there, a file name containing a newline would be misread.

```
pipx install git+https://github.com/Danielou/seul      # or simply:
curl -LO https://raw.githubusercontent.com/Danielou/seul/main/seul.py && chmod +x seul.py
```

Manual page: copy `man/seul.1` to `~/.local/share/man/man1/` (French: `man/seul.fr.1`).

## Examples

```
seul ~/Pictures --elsewhere ~/Nextcloud              # what is not in the synced folder
seul ~ --ssh nas:/srv/backup -o ~/seul-report.md      # whole home against a NAS
seul ~/Scans -c document -m 100k --list 0             # every scan over 100 KiB, all listed
seul ~ --rclone gdrive: -f tsv | sort -t$'\t' -k2 -nr | head   # biggest lonely files
SEUL_ELSEWHERE=~/Nextcloud:~/Sync seul ~/Documents    # default places from the environment
seul ~ --since 7d --ssh nas:/srv/backup               # is this week's work safe?
```

## Weekly check

`--since` only looks at files modified or arrived lately (mtime or ctime), so a weekly run
is quick. `contrib/` holds a systemd user timer and a small script that runs `seul ~ --since 8d`,
keeps the report, and sends a desktop notification only when a recent file has no copy:

```
cp contrib/seul-weekly.sh ~/.local/bin/ && cp contrib/seul-weekly.{service,timer} ~/.config/systemd/user/
# edit the seul options in seul-weekly.sh (your --elsewhere / --ssh / --rclone), then:
systemctl --user enable --now seul-weekly.timer
```

Messages are in English, or in French when `LANG` starts with `fr`.

## Related tools

- **fclones** (`--unique`), **rmlint**, **fdupes**, **jdupes**, **czkawka** find duplicates or
  unique files *among the directories you give them*, on one machine. `seul` asks a different
  question: does this file exist **somewhere else**, including other hosts and cloud remotes?
  And it never offers to delete anything.
- **git-annex** (`numcopies`, `whereis`) tracks copies across machines very well, but your
  files must first live in an annex. `seul` works on ordinary folders, with nothing to set up.

## Limits

- A slightly edited file (retouched photo, edited note) has no twin anymore: it shows as alone.
- An rclone remote without MD5 hashes cannot confirm twins.
- The cache trusts size + modification time: a copy corrupted in place without its mtime
  changing (an ageing SD card, say) would keep its old hash. So a cached hash is only trusted
  for 180 days (`--cache-days`), then the file is read again; `--no-cache` re-reads everything now.
- Twins are found by content, not by name: a renamed copy still counts as a copy.

## License

MIT. Idea from a cross-review between AI assistants (Grok, ChatGPT); written with Claude
(Anthropic) for, and reviewed by, DanielDesAlpes.
