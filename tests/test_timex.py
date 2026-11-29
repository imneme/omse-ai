"""The Timex video modes (port FF), an option on the classic machines: off by default, since no Sinclair
machine had them. Each mode's picture is checked against what the Next's ULA draws (the Next wiki's
Timex_Sinclair_Video_Mode_Control page, and omse-ai's Next core, which follows zxula.vhd): screen 1, hi-colour,
hi-res with its ink and inverse paper, the border in hi-res, and b6 stopping the frame interrupt.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from speccy import Speccy                               # noqa: E402
from test_contention import have_128                    # noqa: E402
from test_omse_ai import have_pillow                    # noqa: E402

BLACK, BLUE, RED, MAGENTA, GREEN, CYAN, YELLOW, WHITE = range(8)
BRIGHT = 8


def pa(y, cell):
    """The offset of a pixel byte in a display file: row y, cell 0-31."""
    return ((y & 0xC0) << 5) | ((y & 7) << 8) | ((y & 0x38) << 2) | cell


def blank(zx):
    """A clean screen: every pixel byte 0, attributes white paper, black ink, in both files."""
    for base in (0x4000, 0x6000):
        zx.write(base, bytes(0x1800))
        zx.write(base + 0x1800, bytes([WHITE << 3]) * 0x300)


class TimexModes(unittest.TestCase):
    """The machine sits in a loop of its own (DI; JR $ at 8000h), so only the test writes the screen."""

    def setUp(self):
        zx = self.zx = Speccy()
        zx.write(0x8000, bytes([0xF3, 0x18, 0xFE]))          # DI; JR $
        zx.type('RANDOMIZE USR 32768', verify=False)
        zx.run(5)
        blank(zx)

    def look(self, wide=True):
        self.zx.run(2)
        data, w, _ = self.zx.indices(border=True, wide=wide)
        x0 = 96 if wide else 48
        return lambda x, y: data[(48 + y) * w + x0 + x]     # x, y within the 256 x 192 (or 512 x 192) area

    def test_off_by_default_port_ff_changes_nothing(self):
        zx = self.zx
        zx.poke(0x4000, 0xFF)
        before = self.look(wide=False)
        row = [before(x, 0) for x in range(16)]
        self.assertFalse(zx.timex_on)
        zx.port_out(0x00FF, 6)
        after = self.look(wide=False)
        self.assertEqual([after(x, 0) for x in range(16)], row)
        self.assertEqual(zx.timex_port, 0)
        self.assertEqual(row[:8], [BLACK] * 8)
        self.assertEqual(row[8:], [WHITE] * 8)

    def test_screen_0_with_the_option_on_is_the_usual_picture(self):
        zx = self.zx
        zx.timex()
        zx.poke(0x4000 + pa(9, 3), 0xA5)
        zx.poke(0x5800 + 32 + 3, BLUE << 3 | YELLOW | 0x40)
        px = self.look()
        bits = [1, 0, 1, 0, 0, 1, 0, 1]
        want = [YELLOW | BRIGHT if b else BLUE | BRIGHT for b in bits]
        self.assertEqual([px(2 * (24 + i), 9) for i in range(8)], want)
        self.assertEqual([px(2 * (24 + i) + 1, 9) for i in range(8)], want)

    def test_screen_1_shows_the_second_file(self):
        zx = self.zx
        zx.timex()
        zx.poke(0x4000 + pa(100, 7), 0xFF)                  # screen 0's: not shown
        zx.poke(0x6000 + pa(100, 7), 0x0F)
        zx.poke(0x7800 + (100 // 8) * 32 + 7, RED << 3 | CYAN)
        zx.port_out(0x00FF, 1)
        px = self.look(wide=False)
        self.assertEqual([px(56 + i, 100) for i in range(8)], [RED] * 4 + [CYAN] * 4)
        zx.port_out(0x00FF, 0)
        px = self.look(wide=False)
        self.assertEqual([px(56 + i, 100) for i in range(8)], [BLACK] * 8)

    def test_hi_colour_gives_each_pixel_byte_its_own_attribute(self):
        zx = self.zx
        zx.timex()
        for y in range(8):                                  # one cell, eight different attributes
            zx.poke(0x4000 + pa(y, 0), 0xF0)
            zx.poke(0x6000 + pa(y, 0), (y << 3) | (7 - y))
        zx.port_out(0x00FF, 2)
        px = self.look(wide=False)
        for y in range(8):
            self.assertEqual([px(x, y) for x in range(8)], [7 - y] * 4 + [y] * 4, f'row {y}')

    def test_hi_res_is_sixteen_pixels_a_cell_in_ink_and_inverse_paper(self):
        zx = self.zx
        zx.timex()
        zx.poke(0x4000 + pa(50, 2), 0xF0)
        zx.poke(0x6000 + pa(50, 2), 0x3C)
        zx.port_out(0x00FF, 6 | (GREEN << 3))
        self.assertEqual(zx.timex_port, 6 | (GREEN << 3))
        px = self.look()
        ink, paper = GREEN | BRIGHT, MAGENTA | BRIGHT      # the paper is the ink's inverse, both BRIGHT
        want = [ink] * 4 + [paper] * 4 + [paper] * 2 + [ink] * 4 + [paper] * 2
        self.assertEqual([px(32 + i, 50) for i in range(16)], want)
        self.assertEqual([px(48 + i, 50) for i in range(16)], [paper] * 16)
        narrow = self.look(wide=False)                      # the 7 MHz frame keeps each pixel's first sample
        self.assertEqual([narrow(16 + i, 50) for i in range(8)], want[0::2])

    def test_hi_res_border_is_its_paper(self):
        zx = self.zx
        zx.timex()
        zx.port_out(0x00FE, RED)
        zx.port_out(0x00FF, 6 | (BLUE << 3))
        zx.run(2)
        data, w, h = zx.indices(border=True, wide=True)
        self.assertEqual(data[10 * w + 10], YELLOW | BRIGHT)
        self.assertEqual(data[(h - 5) * w + w - 5], YELLOW | BRIGHT)
        zx.port_out(0x00FF, 0)
        zx.run(2)
        data, w, h = zx.indices(border=True, wide=True)
        self.assertEqual(data[10 * w + 10], RED)

    def test_b6_stops_the_frame_interrupt(self):
        zx = self.zx
        zx.timex()
        frames = lambda: zx.peek(23672) | zx.peek(23673) << 8
        zx.write(0x8000, bytes([0xFB, 0x18, 0xFE]))          # EI; JR $: the ROM's interrupt counts FRAMES
        zx.run(3)
        a = frames()
        zx.run(10)
        self.assertGreaterEqual(frames() - a, 9)
        zx.port_out(0x00FF, 0x40)
        a = frames()
        zx.run(10)
        self.assertEqual(frames(), a)
        zx.port_out(0x00FF, 0)
        zx.run(10)
        self.assertGreaterEqual(frames() - a, 9)

    def test_turning_it_off_clears_the_mode(self):
        zx = self.zx
        zx.timex()
        zx.port_out(0x00FF, 6)
        zx.timex(False)
        self.assertEqual(zx.timex_port, 0)
        zx.poke(0x4000, 0xFF)
        px = self.look(wide=False)
        self.assertEqual([px(x, 0) for x in range(16)], [BLACK] * 8 + [WHITE] * 8)

    @unittest.skipUnless(have_pillow(), 'no Pillow (pictures need it)')
    def test_pictures_are_704_across_while_it_is_on(self):
        zx = self.zx
        self.assertEqual(zx.image(scale=2).size, (704, 576))
        zx.timex()
        self.assertEqual(zx.image().size, (704, 576))
        self.assertEqual(zx.image(scale=4).size, (1408, 1152))
        self.assertEqual(zx.image(border=False).size, (512, 384))


@unittest.skipUnless(have_128(), 'needs the 128 ROMs')
class TimexOn128(unittest.TestCase):
    def test_none_while_the_shadow_screen_shows(self):
        zx = Speccy(model=128)
        zx.timex()
        zx.port_out(0x7FFD, 0x10 | 7)                         # bank 7 at C000, to draw on it
        zx.write(0xC000, bytes(0x1800))
        zx.write(0xD800, bytes([WHITE << 3]) * 0x300)
        zx.poke(0xC000, 0xAA)
        zx.port_out(0x7FFD, 0x10 | 0x08 | 7)                  # show it
        zx.port_out(0x00FF, 6)
        zx.run(2)
        data, w, _ = zx.indices(border=True, wide=False)
        self.assertEqual([data[48 * w + 48 + x] for x in range(8)], [BLACK, WHITE] * 4)


if __name__ == '__main__':
    unittest.main()
