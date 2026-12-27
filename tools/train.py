# SPDX-License-Identifier: GPL-3.0-or-later
#
# A day's work for `make quick`. Copyright (C) 2026 Melissa O'Neill; written by Fern. It's part of omse-ai's Spectrum
# Next, which is a derivative work of the ZX Spectrum Next FPGA core, 3.02.02
# (https://gitlab.com/SpectrumNext/ZX_Spectrum_Next_FPGA), by Victor Trucco, Fabio Belavenuto, Alvin Albrecht and
# others, and is under the GPL as a whole. What's ours in this file you may have under the MIT License as well
# (LICENSE.txt).
#
# This program is free software: you can redistribute it and/or modify it under the terms of the GNU General Public
# License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later
# version. It is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied
# warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. src/next/COPYING is the License, in full.
"""train.py: a day's work for the core, for `make quick` to watch. It needs no ROMs: a bare Next runs a program of its
own at each speed, over the ULA alone and then under Layer 2 and the sprites. With $OMSE_AI_NEXT_ROMS set (the Next's
distribution: docs/next-sources.md) it boots NextZXOS as well."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from next import Next                                      # noqa: E402

# DI; HL = C000; loop: INC (HL); LD A,(HL); INC HL; keep HL at C000 up; PUSH AF; POP AF; ADD A,(IX+0); OUT (FE),A;
# LD BC,243Bh; IN A,(C); CALL a RET; DJNZ next; EX DE,HL twice; a word each way; JR loop
CODE = bytes([0xF3, 0x31, 0x00, 0xC0, 0xDD, 0x21, 0x00, 0x90, 0x21, 0x00, 0xC0, 0x34, 0x7E, 0x23, 0xCB, 0xFC, 0xCB, 0xF4, 0xF5, 0xF1,
              0xDD, 0x86, 0x00, 0xE6, 0x07, 0xD3, 0xFE, 0x01, 0x3B, 0x24, 0xED, 0x78, 0xCD, 0x2E, 0x80, 0x06, 0x03, 0x10, 0xFE,
              0xEB, 0xEB, 0x22, 0x00, 0x91, 0x18, 0xDD, 0xC9])


def bare(layers):
    z = Next(timing='p3', rtc=False)
    z.write(0x8000, CODE)
    if layers:
        for reg, v in ((0x70, 0x10), (0x69, 0x80), (0x15, 0x03)):
            z.nr_write(reg, v)
        for i in range(128):
            for reg, v in ((0x34, i), (0x35, i * 2 & 0xFF), (0x36, 40 + i), (0x37, 0), (0x38, 0x80 | i % 64)):
                z.nr_write(reg, v)
    z.set_regs(pc=0x8000)
    for speed, frames in ((0, 30), (1, 15), (2, 30), (3, 90)):
        z.nr_write(0x07, speed)
        z.run_frames(frames)


bare(False)
bare(True)
if os.environ.get('OMSE_AI_NEXT_ROMS'):
    z = Next(boot='fast', rtc=False)
    z.run_frames(200)
    z.nr_write(0x07, 3)
    z.run_frames(100)
