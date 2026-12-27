"""The asm step with either assembler: pasmo, or sjasmplus with the tape made here. The two tapes are the same bytes."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from zxscript import sjasm_tap                          # noqa: E402

PASMO = os.environ.get('PASMO') or shutil.which('pasmo')
SJASMPLUS = os.environ.get('SJASMPLUS') or shutil.which('sjasmplus')
SOURCES = {
    'a label to start at': ' org 40000\nhere: nop\n ds 3\n ld hl,here\nstart: ret\n end start\n',
    'a number': ' org 8000h\n ret\n END 32768 ; from the top\n',
    'nowhere to start': ' org 40000\n ret\n',
    'more than a line of bytes': ' org 50000\nstart: ret\n defb 1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16\n defs 300,85\n end start\n',
}


@unittest.skipUnless(SJASMPLUS, 'needs sjasmplus on the PATH, or SJASMPLUS')
class Sjasmplus(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d)

    def tape(self, src, loader=True):
        return sjasm_tap(SJASMPLUS, src, self.d / 'x.sym', loader)

    @unittest.skipUnless(PASMO, 'needs pasmo as well, to compare')
    def test_the_same_tape_as_pasmos(self):
        files = sorted(ROOT.glob('examples/*.asm')) + sorted(ROOT.glob('probes/**/*.asm'))
        for k, (name, text) in enumerate(SOURCES.items()):
            files.append(self.d / f'source{k}.asm')
            files[-1].write_text(text)
        self.assertGreater(len(files), len(SOURCES))
        for f in files:
            for mode, loader in (('--tapbas', True), ('--tap', False)):
                with self.subTest(f=f.name, mode=mode):
                    subprocess.run([PASMO, '--name', f.stem[:10], mode, f.name, str(self.d / 'p.tap')], cwd=f.parent,
                                   capture_output=True, check=True)
                    self.assertEqual(self.tape(f, loader), (self.d / 'p.tap').read_bytes())

    def test_what_it_will_not_guess_at(self):
        for text, why in ((' org 40000\n ret\n org 50000\n ret\n', 'one ORG'), (' org 40000\ns: ret\n end s+0\n', 'END'),
                          (' org 40000\n nonsense\n', 'sjasmplus failed')):
            f = self.d / 'no.asm'
            f.write_text(text)
            with self.assertRaisesRegex(RuntimeError, why):
                self.tape(f)

    def test_the_example_runs(self):
        from speccy import ROMError, Speccy
        try:
            zx = Speccy()
        except ROMError as e:
            self.skipTest(str(e).splitlines()[0])
        zx.load_tap(self.tape(ROOT / 'examples' / 'stripes.asm'))
        self.assertIsNotNone(zx.run_until(0x8009, frames=100))
        zx.run(5)
        self.assertGreater(len(set(zx.indices()[0])), 6)        # (the border's in all its colours)


if __name__ == '__main__':
    unittest.main()
