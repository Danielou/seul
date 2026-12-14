"""Tests for seul (stdlib unittest). Run: python3 -m unittest discover -s tests"""
import hashlib, json, os, subprocess, sys, tempfile, unittest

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

    @staticmethod
    def write(root, rel, data):
        with open(os.path.join(root, rel), "wb") as f:
            f.write(data)

    def run_seul(self, *extra):
        env = dict(os.environ, LANG="C", LC_ALL="C")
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


if __name__ == "__main__":
    unittest.main()
