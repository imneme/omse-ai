"""ULAplus, an option on the classic machines: off by default, since no Sinclair machine had it. Checked against
what the Next's ULA does (omse-ai's Next core, from zxnext.vhd and zxula.vhd): the two ports, a palette entry
written and read back, the colours a cell's attribute picks, FLASH and BRIGHT choosing the group instead, the
border, hi-res's colours with it, and the pictures' RGB.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from speccy import Speccy, ulaplus_rgb                  # noqa: E402
from test_omse_ai import have_pillow                    # noqa: E402
from test_timex import pa, blank                        # noqa: E402


class ULAplus(unittest.TestCase):
    """The machine sits in a loop of its own (DI; JR $ at 8000h), so only the test writes the screen."""

    def setUp(self):
        zx = self.zx = Speccy()
        zx.write(0x8000, bytes([0xF3, 0x18, 0xFE]))          # DI; JR $
        zx.type('RANDOMIZE USR 32768', verify=False)
        zx.run(5)
        blank(zx)

    def entry(self, i, v):
        self.zx.port_out(0xBF3B, i & 0x3F)                   # the palette group, entry i
        self.zx.port_out(0xFF3B, v)

    def turn_on(self, on=True):
        self.zx.port_out(0xBF3B, 0x40)                       # the mode group
        self.zx.port_out(0xFF3B, 1 if on else 0)

    def look(self):
        self.zx.run(2)
        data, w, _ = self.zx.indices(border=True)
        return lambda x, y: data[(48 + y) * w + 48 + x], data, w

    def test_off_by_default_its_ports_are_nobodys(self):
        zx = self.zx
        self.assertFalse(zx.ulaplus_on)
        self.entry(0, 0xFF)
        self.turn_on()
        self.assertEqual(zx.ulaplus_state, (False, 0, 0))
        self.assertEqual(zx.ulaplus_palette(frame=False), [0] * 64)
        zx.poke(0x4000, 0xF0)
        px, _, _ = self.look()
        self.assertEqual([px(x, 0) for x in range(8)], [0] * 4 + [7] * 4)

    def test_an_entry_written_reads_back(self):
        zx = self.zx
        zx.ulaplus()
        self.entry(37, 0x5A)
        zx.port_out(0xBF3B, 37)
        self.assertEqual(zx.port_in(0xFF3B), 0x5A)
        self.assertEqual(zx.ulaplus_palette(frame=False)[37], 0x5A)
        self.turn_on()
        self.assertEqual(zx.port_in(0xFF3B), 1)              # in the mode group: whether it's on
        self.assertEqual(zx.ulaplus_state, (True, 1, 37))

    def test_the_attribute_picks_group_ink_and_paper(self):
        zx = self.zx
        zx.ulaplus()
        for y, attr in enumerate([0x00 | 2 << 3 | 5, 0x40 | 6 << 3 | 1, 0x80 | 3 << 3 | 4, 0xC0 | 7 << 3 | 0]):
            zx.poke(0x4000 + pa(8 * y, 0), 0xF0)
            zx.poke(0x5800 + 32 * y, attr)
        self.turn_on()
        px, _, _ = self.look()
        for y, (group, ink, paper) in enumerate([(0, 5, 2), (1, 1, 6), (2, 4, 3), (3, 0, 7)]):
            want = [16 + 16 * group + ink] * 4 + [16 + 16 * group + 8 + paper] * 4
            self.assertEqual([px(x, 8 * y) for x in range(8)], want, f'row {y}')

    def test_no_flash_while_its_on(self):
        zx = self.zx
        zx.ulaplus()
        zx.poke(0x4000, 0xF0)
        zx.poke(0x5800, 0x80 | 1 << 3 | 6)                   # FLASH set: group 2 now, never swapped
        self.turn_on()
        seen = set()
        for _ in range(40):                                  # FLASH swaps every 16 frames
            px, _, _ = self.look()
            seen.add(tuple(px(x, 0) for x in range(8)))
        self.assertEqual(seen, {tuple([16 + 32 + 6] * 4 + [16 + 32 + 8 + 1] * 4)})

    def test_border_is_the_first_groups_paper(self):
        zx = self.zx
        zx.ulaplus()
        zx.port_out(0x00FE, 3)
        self.turn_on()
        _, data, w = self.look()
        self.assertEqual(data[10 * w + 10], 16 + 8 + 3)
        self.turn_on(False)
        _, data, w = self.look()
        self.assertEqual(data[10 * w + 10], 3)

    def test_hi_res_takes_the_second_groups_paper_half(self):
        zx = self.zx
        zx.ulaplus()
        zx.timex()
        zx.poke(0x4000 + pa(20, 4), 0xF0)
        zx.port_out(0x00FF, 6 | (2 << 3))                    # hi-res, ink 2 (paper 5)
        self.turn_on()
        zx.run(2)
        data, w, _ = zx.indices(border=False, wide=True)
        self.assertEqual(list(data[20 * w + 64:20 * w + 72]), [16 + 16 + 8 + 2] * 4 + [16 + 16 + 8 + 5] * 4)
        data, w, _ = zx.indices(border=True, wide=True)
        self.assertEqual(data[10 * w + 10], 16 + 16 + 8 + 5)  # the border: hi-res's paper

    def test_the_frames_palette_is_the_one_as_it_ended(self):
        zx = self.zx
        zx.ulaplus()
        self.entry(0, 0x1C)
        zx.run(1)
        self.entry(0, 0xE0)
        self.assertEqual(zx.ulaplus_palette()[0], 0x1C)
        self.assertEqual(zx.ulaplus_palette(frame=False)[0], 0xE0)
        zx.run(1)
        self.assertEqual(zx.ulaplus_palette()[0], 0xE0)

    def test_colours_widen_as_the_nexts_do(self):
        self.assertEqual(ulaplus_rgb(0x00), (0, 0, 0))
        self.assertEqual(ulaplus_rgb(0xFF), (255, 255, 255))
        self.assertEqual(ulaplus_rgb(0x1C), (255, 0, 0))     # GGG 000, RRR 111, BB 00
        self.assertEqual(ulaplus_rgb(0xE0), (0, 255, 0))
        self.assertEqual(ulaplus_rgb(0x01), (0, 0, 0b011 << 5 | 0b011 << 2 | 0b011 >> 1))   # B1 | B0 is blue's third bit
        self.assertEqual(ulaplus_rgb(0x02), (0, 0, 0b101 << 5 | 0b101 << 2 | 0b101 >> 1))

    @unittest.skipUnless(have_pillow(), 'no Pillow (pictures need it)')
    def test_pictures_show_the_palettes_colours(self):
        zx = self.zx
        zx.ulaplus()
        zx.poke(0x4000, 0xF0)
        zx.poke(0x5800, 0x00 | 7 << 3 | 0)                   # group 0, ink 0, paper 7
        self.entry(0, 0xBC)                                  # amber: G 101, R 111, B 00
        self.entry(15, 0x24)                                 # a dark brown: G 001, R 001, B 00
        self.turn_on()
        zx.run(2)
        im = zx.image(border=False)
        self.assertEqual(im.getpixel((0, 0)), ulaplus_rgb(0xBC))
        self.assertEqual(im.getpixel((7, 0)), ulaplus_rgb(0x24))


if __name__ == '__main__':
    unittest.main()
