# SPDX-License-Identifier: GPL-3.0-or-later
#
# This is a derivative work of the ZX Spectrum Next's firmware (boot.c, config.c and vdp.c in
# https://gitlab.com/thesmog358/tbblue, src/firmware), Copyright (C) 2020 Garry Lancaster, Fabio Belavenuto and Victor
# Trucco, and is changed from it: its settings and register values, rewritten in Python, in November and December 2026.
# The changes are Copyright (C) 2026 Melissa O'Neill, and were made by Fern. It follows the original closely, step by
# step in places, so all of it is under the GPL, and no part is offered under any other licence.
#
# This program is free software: you can redistribute it and/or modify it under the terms of the GNU General Public
# License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later
# version. It is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied
# warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. src/next/COPYING is the License, in full.
"""nextboot.py: how a Next starts, without its firmware: boot='fast' (next.py; NEXT-MACHINE.md §7.4 (2)).

What the firmware does between its menu and the soft reset that starts NextZXOS, done here from the distribution's own
files, which are read at run time and never shipped: MENU.DEF's line for the machine, CONFIG.INI's settings, and the
ROM images.
"""
import os

# (NEXT-MACHINE.md §7.2, steps 4-7.) The arithmetic is the firmware's (tbblue/src/firmware/app/src/boot.c: load_roms 86-176,
# init_registers 279-407, the handover 548-598; settings and defaults config.c 25-124).

# CONFIG.INI's keys, in the firmware's order, with its defaults (config.c 93-124)
NEXT_SETTINGS = dict(scandoubler=1, **{'50_60hz': 0}, timex=1, psgmode=1, intsnd=1, stereomode=0, turbosound=1,
                     divmmc=0, mf=0, joystick1=1, joystick2=3, ps2=1, dma=0, scanlines=0, turbokey=1, default=0,
                     timing=8, keyb_issue=0, divports=1, dac=1, ay48=0, uart_i2c=1, kmouse=1, ulaplus=1, hdmisound=1,
                     beepmode=0, buttonswap=0, mousedpi=1, espreset=0)
# Each timing's personality: MENU.DEF's first line of that mode (mode 0 48K, 1 128K, 2 +3, 3 Pentagon)
NEXT_MENU = {'p3': 'ZX Spectrum Next (standard)', '48k': 'ZX Spectrum 48K', '128k': 'ZX Spectrum 128k',
             'pentagon': 'Pentagon 128K'}


def next_roms_dir(roms=None):
    """The distribution's machines/next folder: roms=, else $OMSE_AI_NEXT_ROMS."""
    d = roms or os.environ.get('OMSE_AI_NEXT_ROMS')
    if not d or not os.path.isfile(_ci(d, 'MENU.DEF') or ''):
        raise FileNotFoundError("boot='fast' needs the Next's distribution: pass roms= or set OMSE_AI_NEXT_ROMS to its "
                                "machines/next folder (with MENU.DEF, CONFIG.INI and the ROMs)")
    return d


def _ci(d, name):
    """A file in d, matched without regard to case (the SD card's FAT doesn't care; MENU.DEF says enNextMF.rom)."""
    if not os.path.isdir(d):
        return None
    for f in os.listdir(d):
        if f.lower() == name.lower():
            return os.path.join(d, f)
    return None


def next_settings(d, **override):
    """CONFIG.INI's settings over the firmware's defaults, then any overrides."""
    st = dict(NEXT_SETTINGS)
    path = _ci(d, 'CONFIG.INI')
    if path:
        for line in open(path, encoding='latin-1'):
            k, eq, v = line.strip().partition('=')
            if eq and k in st and v.strip().isdigit():
                st[k] = int(v)
    st.update(override)
    return st


def next_menu(d, title):
    """MENU.DEF's line by title: (mode, rom, divmmc_rom, mf_rom); '' for a ROM not named, None for <none>."""
    for line in open(_ci(d, 'MENU.DEF'), encoding='latin-1'):
        if line.startswith('menu='):
            f = [x.strip() for x in line[5:].strip().split(',')]
            if f[0] == title:
                f += [''] * 6
                none = lambda x: None if x.startswith('<none>') else x
                return int(f[1]), f[3], none(f[4]), none(f[5])
    raise ValueError(f'MENU.DEF has no line {title!r}')


def next_firmware_state(mode, st, divmmc_rom, mf_rom):
    """The registers the firmware writes, as (reg, value) in its order, and the multiface type (boot.c 86-176, 279-407,
    548-573: a ROM named on the menu line forces divMMC or the multiface on; <none> forces it off)."""
    st = dict(st)
    if mf_rom is None: st['mf'] = 0
    elif mf_rom: st['mf'] = 1
    if divmmc_rom is None: st['divmmc'] = 0
    elif divmmc_rom: st['divmmc'] = 1
    mftype = 0
    if st['mf']:
        mftype = {0: 3, 1: 1, 2: 0, 3: 1}[mode]
        if mf_rom and mf_rom.lower().startswith(('mf128v1', 'mf128v12')): mftype = 2   # MF128 87.1 / 87.12
    j1, j2 = st['joystick1'], st['joystick2']
    nr05 = (j1 & 3) << 6 | (j2 & 3) << 4 | (8 if j1 & 4 else 0) | (4 if st['50_60hz'] else 0) | \
        (2 if j2 & 4 else 0) | (1 if st['scandoubler'] else 0)
    nr06 = (st['psgmode'] & 3) | (0x80 if st['turbokey'] else 0) | (0x40 if st['beepmode'] else 0) | \
        (0x10 if st['divmmc'] else 0) | (0x08 if st['mf'] else 0) | (0x04 if st['ps2'] else 0)
    nr08 = (0x20 if st['stereomode'] else 0) | (0x10 if st['intsnd'] else 0) | (0x08 if st['dac'] else 0) | \
        (0x04 if st['timex'] else 0) | (0x02 if st['turbosound'] else 0) | (0x01 if st['keyb_issue'] else 0)
    nr09 = (st['scanlines'] & 3) | (0 if st['hdmisound'] else 0x04)
    nr0a = (st['mousedpi'] & 3) | (0x08 if st['buttonswap'] else 0) | (0x10 if st['divmmc'] else 0) | mftype << 6
    hw3 = (1 if st['ulaplus'] else 0) | (2 if st['dma'] else 0)          # bit 7 = 0: kept through soft resets
    hw2 = 0xFF if st['dac'] else 0x01
    hw1 = (0x09 if st['divports'] else 0) | (0x02 if st['mf'] else 0) | (0x14 if st['uart_i2c'] else 0) | \
        (0x20 if st['kmouse'] else 0)
    hw0 = {0: 0xC0, 1: 0xC2, 2: 0xDA, 3: 0xC6}[mode]
    if mode == 0 and not st['ay48']: hw2 &= 0xFE
    if mode == 3: hw2 &= 0xFB
    regs = [(0x05, nr05), (0x06, nr06), (0x08, nr08), (0x09, nr09), (0x0A, nr0a),
            (0x82, hw0), (0x83, hw1), (0x84, hw2), (0x85, hw3)]
    return regs, st


LOADER_COLOURS = [0x00, 0x02, 0xA0, 0xA2, 0x14, 0x16, 0xB4, 0xB6, 0x00, 0x03, 0xE0, 0xE7, 0x1C, 0x1F, 0xFC, 0xFF]


def loader_palette(zx):
    """What the boot ROM's loader writes before anything else runs (fw/loader/src/vdp.c vdp_init): the ULA's first
    palette, inks 0-127 and papers 128-255 in repeating 16-colour blocks; Layer 2's and the sprites' first palettes
    ordered. It leaves NR 0x43 at 0x20."""
    for base in (0, 128):
        zx.nr_write(0x40, base)
        for _ in range(8):
            for c in LOADER_COLOURS:
                zx.nr_write(0x41, c)
    for sel in (0x10, 0x20):
        zx.nr_write(0x43, sel)
        zx.nr_write(0x40, 0)
        for c in range(256):
            zx.nr_write(0x41, c)


class Firmware:
    """The firmware's work for one machine: read once, and done again at every hard reset."""

    def __init__(self, roms, timing, hz=None, settings=None, speed=0):
        d = next_roms_dir(roms)
        self.mode, rom, div_rom, mf_rom = next_menu(d, NEXT_MENU[timing])
        over = dict(settings or {})
        if hz is not None:
            over['50_60hz'] = 1 if hz == 60 else 0
        self.regs, st = next_firmware_state(self.mode, next_settings(d, **over), div_rom, mf_rom)
        self.hz, self.speed = 60 if st['50_60hz'] else 50, speed
        self.images = []                               # the ROM images load_roms (boot.c 86-176) puts in the SRAM

        def load(name, page16, blocks, blocklen):      # through NR 0x04's window in the firmware; straight in here
            path = _ci(d, name)
            if not path:
                raise FileNotFoundError(f"boot='fast' wants {name} in {d}")
            data = open(path, 'rb').read()
            for b in range(blocks):
                chunk = data[b * blocklen:(b + 1) * blocklen]
                if len(chunk) != blocklen:
                    raise ValueError(f'{name} is too short for {blocks} block(s) of {blocklen}')
                self.images.append(((page16 + b) * 16384, chunk))
        if st['divmmc']:                               # divMMC 8K to 16K page 4, the multiface 8K to page 5, the
            load(div_rom or 'esxmmc.bin', 4, 1, 8192)  # ROM to pages 0-3
        if st['mf']:
            load(mf_rom or {0: 'mf1.rom', 1: 'mf128.rom', 2: 'mf3.rom', 3: 'mf128.rom'}[self.mode], 5, 1, 8192)
        load(rom, 0, {0: 1, 2: 4}.get(self.mode, 2), 16384)

    def start(self, zx):
        loader_palette(zx)                             # the boot ROM's loader runs first (§9.1 (13))
        zx.nr_write(0x07, 3)                           # the firmware's start: 28 MHz, NR 0x06 = 0xA0, the boot ROM off
        zx.nr_write(0x06, 0xA0)                        # (boot.c 445-460; NR 0x03 = 0 stays in config mode)
        zx.nr_write(0x03, 0x00)
        for at, chunk in self.images:
            zx.sram[at:at + len(chunk)] = chunk
        for reg, v in self.regs:                       # init_registers (boot.c 279-407)
            zx.nr_write(reg, v)
        zx.nr_write(0x03, 0x80 | (self.mode + 1) << 4 | (self.mode + 1))       # the handover (boot.c 581-598)
        zx.nr_write(0x02, 0x01)
        if self.speed:
            zx.nr_write(0x07, self.speed)
