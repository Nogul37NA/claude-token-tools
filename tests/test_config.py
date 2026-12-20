import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from ctt import config

REPO = Path(__file__).resolve().parent.parent


class WriteAtomicTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name)

    def test_writes_whole_file_and_leaves_no_temp(self):
        target = self.root / "sub" / "state.json"
        config.write_atomic(target, '{"a": 1}')
        config.write_atomic(target, '{"a": 2}')
        self.assertEqual(target.read_text(encoding="utf-8"), '{"a": 2}')
        self.assertEqual(sorted(p.name for p in target.parent.iterdir()), ["state.json"])

    @unittest.skipIf(os.name == "nt", "symlinks need extra rights on Windows")
    def test_symlink_stays_a_link_and_permissions_kept(self):
        real = self.root / "real.json"
        real.write_text("{}", encoding="utf-8")
        os.chmod(real, 0o644)
        link = self.root / "settings.json"
        link.symlink_to(real)
        config.write_atomic(link, '{"model": "opus"}')
        self.assertTrue(link.is_symlink())
        self.assertEqual(real.read_text(encoding="utf-8"), '{"model": "opus"}')
        self.assertEqual(real.stat().st_mode & 0o777, 0o644)


class FileLockTest(unittest.TestCase):
    def test_reentrant_in_one_process(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder, "run.json")
            with config.file_lock(target):
                with config.file_lock(target):
                    pass
            with config.file_lock(target, timeout=1):
                pass

    def test_other_process_waits_then_times_out(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder, "run.json")
            script = textwrap.dedent(f"""
                import sys; sys.path.insert(0, {str(REPO)!r})
                from ctt import config
                try:
                    with config.file_lock({str(target)!r}, timeout=0.3):
                        print("got")
                except TimeoutError:
                    print("timeout")
            """)
            with config.file_lock(target):
                held = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, text=True)
            free = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, text=True)
            self.assertEqual(held.stdout.strip(), "timeout")
            self.assertEqual(free.stdout.strip(), "got")


if __name__ == "__main__":
    unittest.main()
