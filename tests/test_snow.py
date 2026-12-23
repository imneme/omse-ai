"""Snow: the picture a real 48K or 128 shows while I points at contended memory.

A reference written from the documented rule (docs/snow.md), and knowing nothing
of the core's code, follows a program fetch by fetch: when each one's fourth
T-state falls, and what R holds. From that it predicts every pixel of the screen,
and every pixel must match. The programs set R themselves, and between them put a
fetch's end at every one of the ULA's eight T-states.
"""
import ctypes
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
import speccy                                            # noqa: E402
from speccy import Speccy, ROMError                      # noqa: E402
from test_contention import measure, have_128, OUT, Ref     # noqa: E402

TIMING = {48: (14335, 224), 128: (14361, 228)}           # contention's start, T a line


def have_plus2a():
    try:
        return bool(speccy.plus2a_roms(None))
    except ROMError:
        return False


def noise(seed):
    """A display file: any bitmap, no FLASH, and never ink on its own colour, so that
    a wrong byte is a wrong pixel."""
    r = random.Random(seed)
    attrs = []
    while len(attrs) < 0x300:
        a = r.randrange(128)
        if a & 7 != a >> 3 & 7:
            attrs.append(a)
    return bytes(r.randrange(256) for _ in range(0x1800)) + bytes(attrs)


# An instruction, for the reference: its bytes, and its bus cycles as (what, T-states):
# 'fetch' is an opcode fetch from uncontended memory, 'ir' an internal T-state that leaves
# IR on the bus (so it's held if I is contended), 'free' anything the ULA doesn't mind.
NOP = (b'\x00', [('fetch', 4)])
LD_B_N = (b'\x06\x00', [('fetch', 4), ('free', 3)])
BIT_0_A = (b'\xCB\x47', [('fetch', 4), ('fetch', 4)])
INC_HL = (b'\x23', [('fetch', 4), ('ir', 1), ('ir', 1)])


def predict(model, t, body, reps, i, screen, snow_from, bank=0):
    """The pixels (as indices() gives them) after `body` * `reps` from T-state t, R starting at 80h; and how many
    fetches spoiled something. `screen` is the display file showing, `snow_from` where snowed bytes come from."""
    start, tline = TIMING[model]
    ref = Ref(model, bank)
    held = ref.contended(i << 8)
    spoiled, r = {}, 0
    for what, n in [c for _, cycles in body for c in cycles] * reps:
        if what == 'fetch':
            u = t + 3 - start                            # where its fourth T-state falls
            if held and 0 <= u < 192 * tline and u % tline < 128:
                line, col = divmod(u, tline)
                pair = col // 8 * 2
                if col % 8 == 2:
                    spoiled[line, pair] = ('snow', r)
                elif col % 8 == 4:
                    spoiled[line, pair + 1] = ('double', None)
            r = (r + 1) & 0x7F
        elif what == 'ir' and held:
            t += ref.delay(t)
        t += n
    px = bytearray()
    for y in range(192):
        rows = []
        for x in range(32):
            kind, low = spoiled.get((y, x), (None, None))
            f, c = (snow_from, None) if kind == 'snow' else (screen, x - 1 if kind == 'double' else x)
            b = (y & 0xC0) << 5 | (y & 7) << 8 | (y & 0x38) << 2 | (c or 0)
            a = 0x1800 + (y >> 3) * 32 + (c or 0)
            if kind == 'snow':
                b, a = b & ~0x7F | low, a & ~0x7F | low
            bits, attr = f[b], f[a]
            bright = attr >> 3 & 8
            rows += [(attr & 7 if bits & 0x80 >> k else attr >> 3 & 7) | bright for k in range(8)]
        px += bytes(rows)
    return bytes(px), len(spoiled)


def program(i, body, reps, pad, setup=b''):
    """I set, a HALT to the interrupt, `pad`, R = 80h (its top bit set, to show that it doesn't matter), then
    `body` * `reps`. (code, its start, its end)"""
    head = bytes(setup) + bytes([0x3E, i, 0xED, 0x47, 0xFB, 0x76, 0xF3]) + pad + bytes([0x3E, 0x80, 0xED, 0x4F])
    s = 0x8000 + len(head)
    code = head + b''.join(b for b, _ in body) * reps
    return code + b'\x18\xFE', s, 0x8000 + len(code)


PADS = [b'', b'\x3E\x00', b'\x23', b'\x3E\x00\x23']      # 0, 7, 6 and 13 T: every phase of 4


class Exact:
    """What both machines must do; each says how it runs a program."""

    def compare(self, body, reps, pad, i, **kw):
        zx, doc0, screen, snow_from, bank = self.start(program(i, body, reps, pad, self.setup(**kw)), i, **kw)
        got = zx.indices(border=False)[0]
        want, n = predict(self.MODEL, doc0, body, reps, i, screen, snow_from, bank)
        bad = [(k // 256, k % 256 // 8) for k in range(0, 49152, 8) if got[k:k + 8] != want[k:k + 8]]
        self.assertEqual(bad[:5], [], f'{len(bad)} cells of 6144 differ (line, column), {n} spoiled')
        return n

    def test_every_phase(self):
        # NOPs: 4 T each, so each pad puts every fetch's end at the same two places, 4 apart
        counts = sorted(self.compare([NOP], 14600, pad, 0x40) for pad in PADS)
        self.assertEqual(counts[:2], [0, 0])             # two pads are clean...
        self.assertGreater(counts[2], 3000)              # ...one snows in every pair, one doubles
        self.assertGreater(counts[3], 3000)

    def test_mixed_instructions(self):
        # a prefix is a fetch of its own, and INC HL is held by contention with I there
        body = [LD_B_N, BIT_0_A, INC_HL, NOP]            # 25 T or more, so the phases all come round
        self.assertGreater(self.compare(body, 2450, b'', 0x7F), 500)


class Snow48(Exact, unittest.TestCase):
    MODEL = 48

    def setup(self):
        return b''

    def start(self, prog, i):
        code, s, e = prog
        zx = Speccy()
        zx.type('RANDOMIZE USR 32768')
        screen = noise(48)
        zx.write(0x8000, code)
        zx.write(0x4000, screen)
        zx.press('ENTER')
        _, doc0 = self.measured(zx, s, e, screen)
        return zx, doc0, screen, screen, 0

    def measured(self, zx, s, e, screen):
        # (ENTER clears the lower screen, so the picture goes back once the program has begun)
        assert zx.run_until(0x8000, frames=50) == 0x8000
        zx.release('ENTER')
        zx.write(0x4000, screen)
        return measure(zx, s, e)

    def run_nops(self, i, tweak=lambda zx: None):
        """How many were spoiled, over one frame at each phase."""
        total = 0
        for pad in PADS:
            code, s, e = program(i, [NOP], 14600, pad)
            zx = Speccy()
            tweak(zx)
            zx.write(0x8000, code)
            zx.type('RANDOMIZE USR 32768')
            zx.press('ENTER')
            measure(zx, s, e)
            total += zx.snowed
        return total

    def test_only_where_i_is_contended(self):
        for i in (0x3F, 0x80, 0xC0, 0xFF):
            self.assertEqual(self.run_nops(i), 0, f'I = {i:02X}h')
        for i in (0x40, 0x7F):
            self.assertGreater(self.run_nops(i), 6000, f'I = {i:02X}h')

    def test_off(self):
        self.assertEqual(self.run_nops(0x40, lambda zx: zx.snow(False)), 0)

    def test_not_with_a_newer_ulas_modes(self):
        self.assertEqual(self.run_nops(0x40, lambda zx: zx.timex()), 0)
        self.assertEqual(self.run_nops(0x40, lambda zx: zx.ulaplus()), 0)

    def test_it_stops_when_i_moves_away(self):
        # I at 40h until half way down the screen, then 3Fh, where the ROM keeps it. The next frame must be clean,
        # down to the last column spoiled in this one.
        for pad in PADS:
            code, s, _ = program(0x40, [NOP], 8000, pad)
            code = code[:-2] + bytes([0x3E, 0x3F, 0xED, 0x47, 0xFB]) + b'\x76' * 3 + b'\x18\xFE'
            zx = Speccy()
            zx.write(0x8000, code)
            zx.type('RANDOMIZE USR 32768')
            zx.press('ENTER')
            screen = noise(2)
            self.measured(zx, s, 0x8000 + len(code) - 2, screen)
            self.assertEqual(zx.read(0x4000, 0x1B00), screen)
            clean, _ = predict(48, 0, [NOP], 0, 0x3F, screen, screen)
            got = zx.indices(border=False)[0]
            bad = [(k // 256, k % 256 // 8) for k in range(0, 49152, 8) if got[k:k + 8] != clean[k:k + 8]]
            self.assertEqual(bad, [], 'still snowing (line, column)')

    def test_only_the_picture(self):
        # The screen's memory is untouched, and an IN from the floating bus never catches a wrong byte: IN A,(C)
        # from port 00FF; LD (HL),A; INC HL. An odd number of T-states or a held one, so every phase comes round.
        n = 2600
        code, s, e = program(0x40, [(b'\xED\x78\x77\x23', [])], n, b'', b'\x01\xFF\x00\x21\x00\xC0')
        screen, seen = noise(1), []
        for on in (True, False):
            zx = Speccy()
            zx.snow(on)
            zx.write(0x8000, code)
            zx.type('RANDOMIZE USR 32768')
            zx.press('ENTER')
            self.measured(zx, s, e, screen)
            seen.append((zx.read(0x4000, 0x1B00), zx.read(0xC000, n)))
            self.assertEqual(zx.snowed > 200, on)
        self.assertEqual(seen[0], seen[1])
        self.assertEqual(seen[0][0], screen)
        self.assertGreater(sum(b != 0xFF for b in seen[0][1]), n // 8, 'too few reads saw the screen')


@unittest.skipUnless(have_128(), 'needs the 128K ROMs (128-0.rom, 128-1.rom)')
class Snow128(Exact, unittest.TestCase):
    MODEL = 128

    def setup(self, bank=0, screen7=False):
        return bytes([0x01, 0xFD, 0x7F, 0x3E, 0x10 | bank | (8 if screen7 else 0), 0xED, 0x79])

    def boot(self, code):
        zx = Speccy(model=128)
        snap = OUT / 'snow128.sna'
        zx.save_sna(snap)
        d = bytearray(snap.read_bytes())
        d[27 + 0x4000:27 + 0x4000 + len(code)] = code                 # bank 2, at 8000h
        d[49179:49181] = (0x8000).to_bytes(2, 'little')               # PC
        snap.write_bytes(bytes(d))
        zx.load_sna(snap)
        return zx

    def start(self, prog, i, bank=0, screen7=False):
        code, s, e = prog
        zx = self.boot(code)
        banks = {b: noise(b) for b in (1, 3, 5, 7)}
        for b, data in banks.items():
            ctypes.memmove(zx.lib.zx_bank(zx.z, b), data, len(data))
        _, doc0 = measure(zx, s, e)
        # the banks' table two real machines gave (docs/snow.md); I at 4000-7FFF is bank 5
        table = {1: (1, 3), 3: (1, 3), 5: (5, 7), 7: (5, 7)}
        pointed = 5 if i < 0x80 else bank
        return (zx, doc0, banks[7 if screen7 else 5],
                banks[table[pointed][screen7]] if pointed & 1 else None, bank)

    def test_which_bank_it_comes_from(self):
        for bank in (1, 3, 5, 7):
            for screen7 in (False, True):
                with self.subTest(bank=bank, screen7=screen7):
                    n = sum(self.compare([NOP], 14600, pad, 0xFE, bank=bank, screen7=screen7) for pad in PADS)
                    self.assertGreater(n, 6000)

    def test_the_shadow_screen_with_i_at_4000(self):
        self.assertGreater(sum(self.compare([NOP], 14600, pad, 0x40, screen7=True) for pad in PADS), 6000)

    def test_an_even_bank_is_clean(self):
        for bank in (0, 2, 4, 6):
            for pad in PADS:
                self.assertEqual(self.compare([NOP], 14600, pad, 0xFE, bank=bank), 0)


@unittest.skipUnless(have_plus2a(), "needs the +3's ROMs")
class SnowPlus2A(unittest.TestCase):
    def test_never(self):
        for pad in PADS:
            code, s, e = program(0x40, [NOP], 14600, pad)
            zx = Speccy(model='+2A')
            zx.write(0x8000, code)
            snap = OUT / 'snow2a.sna'
            zx.save_sna(snap)
            d = bytearray(snap.read_bytes())
            d[49179:49181] = (0x8000).to_bytes(2, 'little')
            snap.write_bytes(bytes(d))
            zx.load_sna(snap)
            measure(zx, s, e)
            self.assertEqual(zx.snowed, 0)


if __name__ == '__main__':
    unittest.main()
