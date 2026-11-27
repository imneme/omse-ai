"""The Spectrum +2A (black: Amstrad's gate array, no disk drive), as omse-ai's model '+2a'.

Its own facts, each from Fuse (machines/specplus3.c, machines_periph.c, spectrum.c, libspectrum's
timings.c): a 128's frame (228 T a line, 311 lines) but a 32-T interrupt; four 16K ROMs (editor,
syntax, +3DOS, 48 BASIC), chosen by 7FFD bit 4 and 1FFD bit 2; 1FFD bit 0 the special all-RAM
modes, bits 2-1 then picking banks 0123, 4567, 4563 or 4763 for the four 16K slots; 7FFD's lock
holding 1FFD too; 7FFD decoded with A14 high as well (A15, A1 low), and no 128-style read quirk;
banks 4-7 contended wherever they're mapped, on memory cycles only (never internal cycles, never
I/O), the delays 1,0,7,6,5,4,3,2 from 14361 T after INT. docs/plus2a.md has the sources.
"""
import ctypes
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import speccy                                           # noqa: E402
from speccy import Speccy, ROMError                     # noqa: E402

OUT = ROOT / 'tests' / 'out'
OUT.mkdir(parents=True, exist_ok=True)
INT_AT = 24
START, TLINE, LINES = 14361, 228, 311
PATTERN = [1, 0, 7, 6, 5, 4, 3, 2]
SPECIAL = {0: (0, 1, 2, 3), 1: (4, 5, 6, 7), 2: (4, 5, 6, 3), 3: (4, 7, 6, 3)}


def have_plus2a():
    try:
        speccy.plus2a_roms()
        return True
    except ROMError:
        return False


def roms():
    return speccy.plus2a_roms()


def program_at_8000(zx, code, also_bank6=False):
    """Run code at 8000h (bank 2): a 128K-layout snapshot of the machine as it stands, with the code and PC put in
    (the +2A loads it as a 128 does, 1FFD 0). also_bank6: the same bytes at the start of bank 6, which the special
    modes 1-3 put at 8000h, so the code runs on through a switch."""
    snap = OUT / 'plus2a.sna'
    zx.save_sna(snap)
    d = bytearray(snap.read_bytes())
    d[27 + 0x4000:27 + 0x4000 + len(code)] = code
    d[49179:49181] = (0x8000).to_bytes(2, 'little')
    snap.write_bytes(bytes(d))
    zx.load_sna(snap)
    if also_bank6:
        ctypes.memmove(zx.lib.zx_bank(zx.z, 6), bytes(code), len(code))


@unittest.skipUnless(have_plus2a(), 'needs the +2A ROMs (plus2a-0.rom .. plus2a-3.rom, or the +3s plus3-*.rom)')
class Machine(unittest.TestCase):
    def test_boots_to_its_menu(self):
        zx = Speccy(model='+2a')
        text = zx.screen_text()
        self.assertIn('Amstrad', text)
        self.assertIn('48 BASIC', text)
        self.assertEqual(zx.frame_len, 70908)
        self.assertEqual(zx.lib.zx_paging2(zx.z) & 0x07, 0)

    def test_the_special_modes_put_these_banks_in_the_four_slots(self):
        zx = Speccy(model='+2a')
        code = [0xF3, 0x01, 0xFD, 0x1F]                                # DI; LD BC,1FFDh
        for m in range(4):
            r = 0x9100 + 4 * m
            code += [0x3E, (m << 1) | 1, 0xED, 0x79,                    # special mode m
                     0x3A, 0x00, 0x00, 0x57, 0x3A, 0x00, 0x40, 0x5F,    # D = (0000h), E = (4000h)
                     0x3A, 0x00, 0xB0, 0x67, 0x3A, 0x00, 0xC0, 0x6F,    # H = (B000h), L = (C000h)
                     0x3E, 0x00, 0xED, 0x79,                            # back to normal (bank 2 at 8000h)
                     0xED, 0x53, r & 0xFF, r >> 8, 0x22, (r + 2) & 0xFF, (r + 2) >> 8]
        code += [0x18, 0xFE]
        program_at_8000(zx, bytes(code), also_bank6=True)
        for b in range(8):                                             # each bank says which it is: at its start, or
            off = 0x3000 if b in (2, 6) else 0                         # (2 and 6, only ever at 8000h) at 3000h
            ctypes.memmove(zx.lib.zx_bank(zx.z, b) + off, bytes([0x40 + b]), 1)
        end = 0x8004 + 31 * 4
        self.assertEqual(zx.run_until(end, frames=10), end)
        got = zx.read(0x9100, 16)
        for m, (s0, s1, s2, s3) in SPECIAL.items():
            with self.subTest(mode=m):
                self.assertEqual(list(got[4 * m:4 * m + 4]), [0x40 + s1, 0x40 + s0, 0x40 + s3, 0x40 + s2])

    def test_four_roms(self):
        zx = Speccy(model='+2a')
        code = [0xF3]
        for r in range(4):                                             # ROM r: 7FFD bit 4, 1FFD bit 2
            dst = 0x9200 + 64 * r
            code += [0x01, 0xFD, 0x7F, 0x3E, (r & 1) << 4, 0xED, 0x79,
                     0x01, 0xFD, 0x1F, 0x3E, (r >> 1) << 2, 0xED, 0x79,
                     0x21, 0x00, 0x00, 0x11, dst & 0xFF, dst >> 8, 0x01, 0x40, 0x00, 0xED, 0xB0]
        code += [0x18, 0xFE]
        program_at_8000(zx, bytes(code))
        end = 0x8001 + 25 * 4
        self.assertEqual(zx.run_until(end, frames=10), end)
        want = roms()
        self.assertEqual(len({w[:64] for w in want}), 4, 'the four ROMs should start differently')
        for r in range(4):
            with self.subTest(rom=r):
                self.assertEqual(zx.read(0x9200 + 64 * r, 64), want[r][:64])

    def test_the_lock_holds_1ffd_too(self):
        zx = Speccy(model='+2a')
        code = [0xF3, 0x01, 0xFD, 0x7F, 0x3E, 0x20, 0xED, 0x79,         # 7FFD: ROM 0, locked
                0x01, 0xFD, 0x1F, 0x3E, 0x04, 0xED, 0x79,               # 1FFD: would be ROM 2
                0x3E, 0x01, 0xED, 0x79,                                 # 1FFD: would be special mode 0
                0x21, 0x00, 0x00, 0x11, 0x00, 0x93, 0x01, 0x40, 0x00, 0xED, 0xB0, 0x18, 0xFE]
        program_at_8000(zx, bytes(code))
        self.assertEqual(zx.run_until(0x801E, frames=10), 0x801E)
        self.assertEqual(zx.read(0x9300, 64), roms()[0][:64])
        self.assertEqual(zx.lib.zx_paging2(zx.z), 0)

    def test_7ffd_needs_a14_and_an_in_never_pages(self):
        zx = Speccy(model='+2a')
        code = [0xF3, 0x01, 0xFD, 0x7F, 0x3E, 0x00, 0xED, 0x79,         # 7FFD 00: bank 0, ROM 0, screen 5
                0x01, 0xFD, 0x3F, 0x3E, 0x17, 0xED, 0x79,               # OUT to 3FFD: a 128 would page; a +2A doesn't
                0x01, 0xFD, 0x7F, 0xED, 0x78,                           # IN from 7FFD: no quirk on a +2A
                0x18, 0xFE]
        program_at_8000(zx, bytes(code))
        self.assertEqual(zx.run_until(0x8014, frames=10), 0x8014)
        self.assertEqual(zx.lib.zx_paging(zx.z) & 0x3F, 0x00)

    def test_the_ay(self):
        zx = Speccy(model='+2a')
        code = [0xF3, 0x01, 0xFD, 0xFF, 0x3E, 0x07, 0xED, 0x79,         # select register 7
                0x06, 0xBF, 0x3E, 0x2A, 0xED, 0x79,                     # write 2Ah
                0x06, 0xFF, 0xED, 0x78, 0x32, 0x00, 0x94, 0x18, 0xFE]   # read it back
        program_at_8000(zx, bytes(code))
        self.assertEqual(zx.run_until(0x8015, frames=10), 0x8015)
        self.assertEqual(zx.read(0x9400, 1)[0], 0x2A)
        n = zx.lib.zx_ay_log_len(zx.z)
        buf = (ctypes.c_uint64 * max(n, 1))()
        zx.lib.zx_ay_log_get(zx.z, buf)
        self.assertIn(0x072A, [v & 0xFFFF for v in buf[:n]])         # (T << 16) | (register << 8) | value


class Ref:
    """The +2A's contention, from Fuse: banks 4-7 wherever they're mapped; MREQ cycles only."""

    def __init__(self, slots):
        self.slots = slots                                             # the RAM bank in each 16K slot, or None (ROM)

    def contended(self, a):
        b = self.slots[a >> 14]
        return b is not None and b >= 4

    def delay(self, t):
        rel = t % (TLINE * LINES) - START
        if rel < 0 or rel // TLINE >= 192 or rel % TLINE >= 128:
            return 0
        return PATTERN[rel % TLINE % 8]

    def run(self, t, events):
        """events: ('m', address, T): a memory cycle, checked; ('i', address, T): internal; ('io', port, T)"""
        for kind, a, n in events:
            if kind == 'm' and self.contended(a):
                t += self.delay(t)
            t += n
        return t


def measure(zx, start, end):
    flen = zx.frame_len
    assert zx.run_until(start, frames=100) == start
    t0 = zx.lib.zx_tstates(zx.z) - 1
    doc0 = (zx.lib.zx_frame_pos(zx.z) - 1 - INT_AT) % flen
    assert zx.run_until(end, frames=1000) == end
    return zx.lib.zx_tstates(zx.z) - 1 - t0, doc0


@unittest.skipUnless(have_plus2a(), 'needs the +2A ROMs (plus2a-0.rom .. plus2a-3.rom, or the +3s plus3-*.rom)')
class Contention(unittest.TestCase):
    REPS = 3000

    def run_body(self, setup, body, reps, bank6=False):
        code = bytes([0xF3] + setup)
        s = 0x8000 + len(code)
        code += bytes(body) * reps
        e = 0x8000 + len(code)
        code += bytes([0x18, 0xFE])
        zx = Speccy(model='+2a')
        program_at_8000(zx, code, also_bank6=bank6)
        return zx, measure(zx, s, e), s

    def paged(self, bank):                                            # LD BC,7FFDh; LD A,bank; OUT (C),A
        return [0x01, 0xFD, 0x7F, 0x3E, bank, 0xED, 0x79]

    def test_banks_4_to_7_at_c000_are_contended(self):
        for bank in range(8):
            with self.subTest(bank=bank):
                zx, (got, doc0), s = self.run_body(self.paged(bank) + [0x21, 0x00, 0xC0], [0x7E], self.REPS)
                ev = [e for i in range(self.REPS) for e in [('m', s + i, 4), ('m', 0xC000, 3)]]
                want = Ref([None, 5, 2, bank]).run(doc0, ev) - doc0
                self.assertEqual(got, want)
                self.assertEqual(got > self.REPS * 7, bank >= 4)

    def test_bank_5_at_4000(self):
        zx, (got, doc0), s = self.run_body(self.paged(0) + [0x21, 0x00, 0x60], [0x7E, 0x00], self.REPS)
        ev = [e for i in range(self.REPS) for e in [('m', s + 2 * i, 4), ('m', 0x6000, 3), ('m', s + 2 * i + 1, 4)]]
        self.assertEqual(got, Ref([None, 5, 2, 0]).run(doc0, ev) - doc0)

    def test_writes(self):
        zx, (got, doc0), s = self.run_body(self.paged(7) + [0x21, 0x00, 0xC0], [0x77], self.REPS)
        ev = [e for i in range(self.REPS) for e in [('m', s + i, 4), ('m', 0xC000, 3)]]
        self.assertEqual(got, Ref([None, 5, 2, 7]).run(doc0, ev) - doc0)

    def test_internal_cycles_are_never_held(self):                   # INC HL with I = 40h: held on a 48K or 128
        zx, (got, doc0), s = self.run_body([0x3E, 0x40, 0xED, 0x47], [0x23], self.REPS)
        self.assertEqual(got, self.REPS * 6)

    def test_io_is_never_held(self):                                 # OUT (n),A to 40FE, 40FF, 80FE, 80FF
        for a, n in ((0x40, 0xFE), (0x40, 0xFF), (0x80, 0xFE), (0x80, 0xFF)):
            with self.subTest(port=f'{a:02X}{n:02X}'):
                zx, (got, doc0), s = self.run_body([0x3E, a], [0xD3, n], 1000)
                self.assertEqual(got, 1000 * 11)

    def test_a_special_mode_contends_its_banks(self):                # mode 1 (4567): reads at 0000h hit bank 4, and
        setup = [0x01, 0xFD, 0x1F, 0x3E, 0x03, 0xED, 0x79, 0x21, 0x00, 0x00]   # the code runs in bank 6 at 8000h
        body = [0x7E, 0x00]
        zx, (got, doc0), s = self.run_body(setup, body, 2000, bank6=True)
        ev = [e for i in range(2000) for e in [('m', s + 2 * i, 4), ('m', 0x0000, 3), ('m', s + 2 * i + 1, 4)]]
        self.assertEqual(got, Ref([4, 5, 6, 7]).run(doc0, ev) - doc0)
        self.assertGreater(got, 2000 * 11)


if __name__ == '__main__':
    unittest.main()


# Garry Lancaster's +3e ROMs (v1.43, the DivMMC build: dvmen3e*), on the +2A with a divMMC used his way: its EEPROM's
# write-enable jumper on (write_protect=False), so it never automaps, and the +3e drives the card through ports E7
# and EB itself. They're his, and not included: set OMSE_AI_P3E to the folder holding dvmen3eE.rom (the 64K image)
# or dvmen3e0.rom .. dvmen3e3.rom, from his p3eroms.zip.
P3E = os.environ.get('OMSE_AI_P3E')


def p3e_roms():
    d = Path(P3E)
    if (d / 'dvmen3eE.rom').exists():
        return d / 'dvmen3eE.rom'
    return [d / f'dvmen3e{k}.rom' for k in range(4)]


KEYS = {' ': 'SPACE', '"': 'SS+P', ',': 'SS+N', ':': 'SS+Z', '.': 'SS+M', '+': 'SS+K', '-': 'SS+J'}


def say(zx, text):
    """type a line into +3 BASIC's editor, a character at a time (it takes keywords spelt out), and ENTER"""
    for c in text:
        assert zx.keystroke(KEYS.get(c, 'CS+' + c if c.isupper() else c.upper())), c
    zx.keystroke('ENTER')


def quiet(zx, frames=25, most=4000):
    """run until the card has had nothing to do for `frames` frames; how long that took"""
    last, n0 = 0, len(zx.sd_log())
    for f in range(1, most + 1):
        zx.run(1)
        n = len(zx.sd_log())
        if n != n0:
            n0, last = n, f
        elif f - last >= frames:
            return f
    return None


@unittest.skipUnless(P3E and have_plus2a(), 'set OMSE_AI_P3E to a folder holding Garry Lancaster\'s dvmen3e ROMs')
class Plus3e(unittest.TestCase):
    def setUp(self):
        self.card = OUT / 'p3e-card.img'
        with open(self.card, 'wb') as f:
            f.truncate(64 * 1024 * 1024)                              # blank: the +3e formats it

    def boot(self, zx=None):
        if zx is None:
            zx = Speccy(model='+2a', roms_plus2a=p3e_roms(), boot_frames=0)
            zx.fit_divmmc(None, card=self.card, write_protect=False, boot_frames=0)
        zx.run(300)
        return zx

    def basic(self, zx):                                              # the menu's second item, +3 BASIC
        zx.hold('DOWN', 3)
        zx.run(10)
        zx.hold('ENTER', 3)
        zx.run(60)

    def test_it_boots_and_finds_the_card(self):
        zx = self.boot()
        text = zx.screen_text()
        self.assertIn('Garry Lancaster v1.43', text)
        self.assertIn('Physical drives: 0 floppy, 1 MMC', text)
        self.assertFalse(zx.divmmc_state()['mapped'])
        self.assertEqual([n for n, a, r in zx.sd_log()][:4], ['CMD0', 'CMD8', 'CMD55', 'ACMD41'])

    def test_format_a_partition_save_and_find_it_after_a_power_cycle(self):
        zx = self.boot()
        self.basic(zx)
        say(zx, 'format to 0,15')
        zx.run(30)
        self.assertIn('Really format hard disk (Y/N)?', zx.screen_text())
        zx.keystroke('Y')
        self.assertIsNotNone(quiet(zx))
        for line in ('new data "fern",4', 'move "c:" in "fern"', '10 print "Hello from the +3e on omse-ai"',
                     'save "c:hello"', 'cat "c:"'):
            say(zx, line)
            self.assertIsNotNone(quiet(zx), line)
        text = zx.screen_text()
        self.assertIn('HELLO', text)
        self.assertIn('0 OK, 0:1', text)
        self.assertGreater(sum(n == 'CMD24' for n, a, r in zx.sd_log()), 100, 'the format and the save wrote the card')
        zx.lib.zx_reset(zx.z)                                         # off and on: the card keeps what was written
        zx.sd_log(clear=True)
        self.boot(zx)
        self.basic(zx)
        for line in ('move "c:" in "fern"', 'cat "c:"'):
            say(zx, line)
            self.assertIsNotNone(quiet(zx), line)
        self.assertIn('HELLO', zx.screen_text())
