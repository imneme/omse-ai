# SPDX-License-Identifier: GPL-3.0-or-later
#
# Tests of the Next. Copyright (C) 2026 Melissa O'Neill; written by Fern. It's part of omse-ai's Spectrum Next, which
# is a derivative work of the ZX Spectrum Next FPGA core, 3.02.02
# (https://gitlab.com/SpectrumNext/ZX_Spectrum_Next_FPGA), by Victor Trucco, Fabio Belavenuto, Alvin Albrecht and
# others, and is under the GPL as a whole. What's ours in this file you may have under the MIT License as well
# (LICENSE.txt).
#
# This program is free software: you can redistribute it and/or modify it under the terms of the GNU General Public
# License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later
# version. It is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied
# warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. src/next/COPYING is the License, in full.
"""boot='fast': the state NextZXOS finds after the firmware's handover
(the foil, Loam Fern).

From the survey's §7.2-§7.3 (the firmware: tbblue fw/app/src/boot.c:279-407,
445-598, with the shipped machines/next/CONFIG.INI) and machine/ERRATA.md,
through DESIGN.md §9/§9.1 (1) only: fast boot is the Next personality's
handover, ending in the soft reset that leaves config mode behind. Values are
what nr_read returns (the read mux, zxnext:5789-6194), which differ from
what the firmware wrote where the reset or the read layout says so.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nextref as ref                                   # noqa: E402
from test_next_regs import Next, needs_next, NextCase, park  # noqa: E402

# (value nr_read returns, why)
AFTER_HANDOVER = {
    0x02: (0x02, 'reset type "hard": the handover is the first soft reset (§4.3; zxnext:1695)'),
    0x03: (0x33, '+3 timing and type: NR 0x03 = 0x80|(2+1)<<4|(2+1) (boot.c:581-598)'),
    0x05: (0x71, 'Kempston 1, Sinclair 1, 50 Hz, scandoubler (boot.c:279-323; CONFIG.INI)'),
    0x06: (0xBD, 'the firmware wrote 0x9D; the soft reset sets b7 and b5 (zxnext:4871-4872; '
                 'ERRATA, Ratio)'),
    0x07: (0x00, '3.5 MHz: reset by the soft reset (zxnext:5694)'),
    0x08: (0x9E, 'written 0x1E; b7 reads "not locked" (zxnext:5813)'),
    0x09: (0x00, 'boot.c:279-323'),
    0x0A: (0x11, 'MF+3, divMMC automap on, mouse dpi 01 (boot.c:279-323)'),
    0x82: (0xDA, 'port FF, DFFD and 0x6B off for the +3 personality (boot.c:325-406)'),
    0x83: (0x3F, 'sprite and Layer 2 ports off (boot.c:325-406)'),
    0x84: (0xFF, 'AY and every DAC (boot.c:325-406)'),
    0x85: (0x01, 'ULA+ on, Z80-DMA off, b7 = 0 so they survived the soft reset (boot.c:325-327)'),
}
MMU_DEFAULT = [0xFF, 0xFF, 0x0A, 0x0B, 0x04, 0x05, 0x00, 0x01]


def fast():
    try:
        return Next(boot='fast')
    except Exception as e:                              # the ROM images may not be on this machine
        if 'rom' in str(e).lower():
            raise unittest.SkipTest(f'boot="fast" needs the ROM images: {e}')
        raise


@needs_next
class FastBoot(NextCase):

    def test_registers_after_the_handover(self):
        """Read at the handover itself: NextZXOS, once it runs, rewrites some of
        these (speed, NR 0x06, the port enables; §7.3 "presumably NextZXOS
        changes these")."""
        zx = fast()
        bad = [f'NR {r:#04x}: read {zx.nr_read(r):#04x}, want {v:#04x} ({why})'
               for r, (v, why) in AFTER_HANDOVER.items()
               if r != 0x05 and zx.nr_read(r) != v]
        self.assertEqual(bad, [])
        park(zx)                                        # NR 0x05's 50/60 and scandoubler bits are
        zx.run_frames(1)                                # frame-synced: settle them, ROM not running
        self.assertEqual(zx.nr_read(0x05), AFTER_HANDOVER[0x05][0], AFTER_HANDOVER[0x05][1])

    def test_the_cpu_starts_at_0000_in_rom_0(self):
        zx = fast()
        self.assertEqual(zx.regs().get('pc'), 0x0000, '§7.1: after any reset, PC = 0')
        self.assertEqual(zx.slot_page(0), ('rom', 0), 'boot ROM off, ROM 0 of the +3 type')
        self.assertEqual([zx.nr_read(0x50 + i) for i in range(8)], MMU_DEFAULT,
                         'MMU at its defaults (zxnext:4552-4559)')

    def test_config_mode_is_over(self):
        zx = fast()
        zx.nr_write(0x03, 0x01)                         # a type write: refused outside config mode
        self.assertEqual(zx.nr_read(0x03) & 0x07, 0x03, 'zxnext:5076; §7.2 7')

    def test_the_divmmc_and_multiface_nmis_are_on(self):
        zx = fast()
        self.assertEqual(zx.nr_read(0x06) & 0x18, 0x18, 'their ROMs named in the menu line '
                                                        '(boot.c:548-573)')


@needs_next
class AHardReset(NextCase):
    """The reset button held down (or F1): the FPGA and the firmware start again, over whatever was going on."""

    def used(self):
        zx = fast()
        zx.run_frames(120)
        zx.sram[0x0100] ^= 0xFF                         # its ROM 0 spoiled, as nothing but config mode could
        zx.sram[0x40000 + 0x12345] = 0x5A               # and something left in RAM
        for r, v in ((0x07, 3), (0x82, 0), (0x83, 0), (0x68, 0x80), (0x15, 0x01), (0x14, 0x55)):
            zx.nr_write(r, v)
        return zx

    def test_it_comes_up_as_it_first_did(self):
        new, zx = fast(), self.used()
        self.assertNotEqual(zx.sram[0x0100], new.sram[0x0100])
        zx.reset(hard=True)
        self.assertEqual(zx.regs()['pc'], 0)
        self.assertEqual(bytes(zx.sram[:0x18000]), bytes(new.sram[:0x18000]), 'its ROMs, loaded again')
        self.assertEqual(zx.sram[0x40000 + 0x12345], 0x5A, 'RAM keeps what it had')
        beam = {0x1E, 0x1F}                             # (the line the beam is on)
        for z in (new, zx):
            park(z)
            z.run_frames(1)
        self.assertEqual({r: zx.nr_peek(r) for r in range(256) if r not in beam},
                         {r: new.nr_peek(r) for r in range(256) if r not in beam})
        self.assertEqual(self.palettes(zx), self.palettes(new))
        self.assertGreater(len(set(self.palettes(new))), 200)

    def palettes(self, zx):
        out = []
        for which in range(8):                          # ULA, Layer 2, sprites, tilemap, two of each
            zx.nr_write(0x43, which << 4)
            for i in range(256):
                zx.nr_write(0x40, i)
                out.append((which, zx.nr_read(0x41), zx.nr_read(0x44)))
        return out

    def test_a_soft_one_leaves_the_roms_alone(self):
        zx = self.used()
        spoiled = zx.sram[0x0100]
        zx.reset()
        self.assertEqual((zx.regs()['pc'], zx.sram[0x0100]), (0, spoiled))

    def test_a_bare_machine_is_left_at_power_on(self):
        zx = Next(timing='p3')
        zx.reset(hard=True)
        zx.nr_write(0x03, 0x02)                         # taken only in config mode
        self.assertEqual(zx.nr_read(0x03) & 0x07, 0x02)


if __name__ == '__main__':
    unittest.main()
