"""Tests for seul (stdlib unittest). Run: python3 -m unittest discover -s tests"""
import hashlib, json, os, shutil, subprocess, sys, tempfile, time, unittest

SEUL = os.path.join(os.path.dirname(__file__), "..", "seul.py")


def read(path):
    with open(path, "rb") as f:
        return f.read()


def snapshot(root):
    """Paths, sizes, mtimes and hashes of everything under root."""
    out = {}
    for d, _s, files in os.walk(root):
        for f in files:
            p = os.path.join(d, f)
            st = os.stat(p)
            out[p] = (st.st_size, st.st_mtime_ns, hashlib.sha256(read(p)).hexdigest())
    return out


class SeulTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cachedir = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.src, self.other = os.path.join(t, "src"), os.path.join(t, "other")
        os.makedirs(os.path.join(self.src, "photos"))
        os.makedirs(self.other)
        self.write(self.src, "photos/twin.jpg", b"A" * 20000)
        self.write(self.other, "copy-of-twin.jpg", b"A" * 20000)
        self.write(self.src, "photos/alone.jpg", b"B" * 20000)
        self.write(self.src, "same-size-diff.pdf", b"C" * 20000)   # same size as a twin, other content
        self.write(self.src, "tiny.jpg", b"D" * 10)                 # under --min-size
        self.write(self.src, "program.bin", b"E" * 20000)           # not a precious category

    def tearDown(self):
        self.tmp.cleanup()
        self.cachedir.cleanup()

    @staticmethod
    def write(root, rel, data):
        with open(os.path.join(root, rel), "wb") as f:
            f.write(data)

    def run_seul(self, *extra):
        env = dict(os.environ, LANG="C", LC_ALL="C", XDG_CACHE_HOME=self.cachedir.name)
        return subprocess.run([sys.executable, SEUL, self.src, "-e", self.other, "-q", "-f", "json", *extra],
                              capture_output=True, text=True, env=env)

    def test_finds_alone_and_twins(self):
        r = self.run_seul("-t")
        self.assertEqual(r.returncode, 1)
        data = json.loads(r.stdout)
        alone = sorted(os.path.basename(x["path"]) for x in data["alone"])
        twins = sorted(os.path.basename(x["path"]) for x in data["twins"])
        self.assertEqual(alone, ["alone.jpg", "same-size-diff.pdf"])
        self.assertEqual(twins, ["twin.jpg"])

    def test_all_includes_other_files(self):
        data = json.loads(self.run_seul("--all").stdout)
        self.assertIn("program.bin", [os.path.basename(x["path"]) for x in data["alone"]])

    def test_exit_zero_when_nothing_alone(self):
        r = self.run_seul("-c", "image", "-x", os.path.join(self.src, "photos"))
        self.assertEqual(r.returncode, 0)

    def test_never_modifies_anything(self):
        before = snapshot(self.tmp.name)
        self.run_seul("-t", "--all")
        self.assertEqual(before, snapshot(self.tmp.name))

    def test_refuses_to_overwrite_output(self):
        out = os.path.join(self.tmp.name, "report.md")
        self.write(self.tmp.name, "report.md", b"keep me")
        r = self.run_seul("-o", out)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(read(out), b"keep me")

    def test_no_elsewhere_is_an_error(self):
        r = subprocess.run([sys.executable, SEUL, self.src, "-q"], capture_output=True, text=True,
                           env=dict(os.environ, SEUL_ELSEWHERE="", LANG="C", LC_ALL="C"))
        self.assertEqual(r.returncode, 2)


    def test_cache_is_reused_and_invalidated(self):
        first = json.loads(self.run_seul("-t").stdout)
        self.assertTrue(os.path.exists(os.path.join(self.cachedir.name, "seul", "hashes.sqlite")))
        r = self.run_seul("-t")
        second = json.loads(r.stdout)
        self.assertEqual(first["alone"], second["alone"])
        # same size, new content, new mtime: the cached hash must not be trusted
        path = os.path.join(self.src, "photos", "alone.jpg")
        self.write(self.src, "photos/alone.jpg", b"A" * 20000)
        os.utime(path, ns=(os.stat(path).st_atime_ns, os.stat(path).st_mtime_ns + 5_000_000_000))
        third = json.loads(self.run_seul("-t").stdout)
        self.assertIn("alone.jpg", [os.path.basename(x["path"]) for x in third["twins"]])

    def test_big_files_quick_hash(self):
        big = b"X" * 300000
        self.write(self.src, "big.mp4", big)
        self.write(self.other, "big-copy.mp4", big)
        self.write(self.src, "big-diff.mp4", b"X" * 150000 + b"Y" + b"X" * 149999)   # same head and tail
        self.write(self.other, "decoy.mp4", b"Z" * 300000)
        data = json.loads(self.run_seul("-t", "-j", "3").stdout)
        self.assertIn("big.mp4", [os.path.basename(x["path"]) for x in data["twins"]])
        self.assertIn("big-diff.mp4", [os.path.basename(x["path"]) for x in data["alone"]])

    def test_since(self):
        old = time.time() - 30 * 86400
        for d, _s, files in os.walk(self.src):
            for f in files:
                os.utime(os.path.join(d, f), (old, old))
        data = json.loads(self.run_seul("--since", "7d").stdout)
        # ctime counts too: files written by this test just arrived, so they stay
        self.assertTrue(data["alone"])
        r = self.run_seul("--since", "1999-01-01")
        self.assertEqual(r.returncode, 1)
        bad = self.run_seul("--since", "soon")
        self.assertEqual(bad.returncode, 2)

    def test_old_cache_entries_are_read_again(self):
        def computed(*extra):
            r = subprocess.run([sys.executable, SEUL, self.src, "-e", self.other, "-f", "json", "-j", "1", *extra],
                               capture_output=True, text=True,
                               env=dict(os.environ, LANG="C", LC_ALL="C", XDG_CACHE_HOME=self.cachedir.name))
            return int(r.stderr.split("reused, ")[1].split(" computed")[0])
        fresh = computed()
        self.assertGreater(fresh, 0)
        self.assertEqual(computed(), 0)                        # everything comes from the cache
        self.assertEqual(computed("--cache-days", "0"), fresh)  # too old: everything is read again

    @unittest.skipUnless(shutil.which("busybox"), "needs busybox")
    def test_ssh_to_a_busybox_nas(self):
        # A fake ssh that runs the command locally with only BusyBox tools on the PATH,
        # like the firmware of many NAS: find has no -printf there.
        bb = os.path.join(self.cachedir.name, "bin")
        os.makedirs(bb)
        for tool in ("find", "stat", "md5sum", "xargs", "sh"):
            os.symlink(shutil.which("busybox"), os.path.join(bb, tool))
        fake = os.path.join(self.cachedir.name, "fake-ssh")
        with open(fake, "w") as f:
            f.write(f'#!/bin/sh\n# args: -o BatchMode=yes HOST CMD\nexec env PATH={bb} {bb}/sh -c "$4"\n')
        os.chmod(fake, 0o755)
        env = dict(os.environ, LANG="C", LC_ALL="C", XDG_CACHE_HOME=self.cachedir.name, SEUL_SSH=fake)
        r = subprocess.run([sys.executable, SEUL, self.src, "--ssh", "nas:" + self.other, "-q", "-f", "json", "-t"],
                           capture_output=True, text=True, env=env)
        data = json.loads(r.stdout)
        self.assertEqual([os.path.basename(x["path"]) for x in data["twins"]], ["twin.jpg"])
        self.assertEqual(sorted(os.path.basename(x["path"]) for x in data["alone"]),
                         ["alone.jpg", "same-size-diff.pdf"])

    def test_no_cache_writes_nothing(self):
        self.run_seul("--no-cache")
        self.assertFalse(os.path.exists(os.path.join(self.cachedir.name, "seul")))


if __name__ == "__main__":
    unittest.main()
