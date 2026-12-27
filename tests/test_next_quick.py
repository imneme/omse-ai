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
"""What the Next's core skips when all's quiet (docs/next/quick.md) must still be there the moment it isn't."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from next import Next                                      # noqa: E402


class AWaitingCopper(unittest.TestCase):
    def test_hears_a_change_at_once(self):
        # The copper waits for a line that never comes. Its instruction is then changed under it to a MOVE, at each
        # of eight 28 MHz ticks in turn: two pixels' worth. However the beam stands, the MOVE's write must land the
        # same number of ticks later. (A copper that only looked up when the beam moved would be up to three late.)
        took = set()
        for phase in range(8):
            z = Next(timing='p3', speed=3, rtc=False)

            def program(msb, lsb):
                z.nr_write(0x61, 0)
                z.nr_write(0x62, 0xC0)                     # from address 0, restarting each frame (mode 11)
                z.nr_write(0x60, msb)
                z.nr_write(0x60, lsb)
            z.nr_write(0x4A, 0x00)
            program(0x81, 0xFF)                            # WAIT for line 511
            z.run_frames(2)
            z.run_ticks(5000 + phase)
            self.assertEqual(z.nr_peek(0x4A), 0x00)
            z.nr_write(0x61, 0)
            z.nr_write(0x60, 0x4A)                         # MOVE 4Ah, A5h
            z.nr_write(0x60, 0xA5)
            n = 0
            while z.nr_peek(0x4A) != 0xA5 and n < 40:
                z.run_ticks(1)
                n += 1
            took.add(n)
        self.assertEqual(len(took), 1, f'ticks from the change to the write, by phase: {sorted(took)}')
        self.assertLess(max(took), 8)


if __name__ == '__main__':
    unittest.main()
