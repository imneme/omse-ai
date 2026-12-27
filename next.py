# SPDX-License-Identifier: GPL-3.0-or-later
#
# The Next class. Copyright (C) 2026 Melissa O'Neill; written by Fern. It's part of omse-ai's Spectrum Next, which is a
# derivative work of the ZX Spectrum Next FPGA core, 3.02.02 (https://gitlab.com/SpectrumNext/ZX_Spectrum_Next_FPGA),
# by Victor Trucco, Fabio Belavenuto, Alvin Albrecht and others, and is under the GPL as a whole. What's ours in this
# file you may have under the MIT License as well (LICENSE.txt).
#
# This program is free software: you can redistribute it and/or modify it under the terms of the GNU General Public
# License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later
# version. It is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied
# warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. src/next/COPYING is the License, in full.
"""next.py: a Spectrum Next (core 3.02.02) for Python, over nextcore.cpp. The contract is DESIGN.md §9 and §9.1,
written for the build and not yet in this repository: what the tests drive and the core implements.

Ratio Fern, Fri 6 Nov 2026, for omse-ai's Next (led by Tally Fern). Units: `t28` is 28 MHz master ticks since
power-on; `cpu_clocks` is rising edges of the CPU clock since power-on (a 28 MHz wait state is one; contention adds
none).

    from next import Next
    zx = Next(timing='p3', hz=50, speed=0, boot='bare')

boot='bare' is the power-on state; boot='fast' is the state NextZXOS finds after the firmware's handover, built from
the distribution's files (docs/next-sources.md). docs/hackers-guide.md maps the whole machine.
"""
import ctypes
import os
import subprocess
import sys
from pathlib import Path

import nextboot

HERE = Path(__file__).resolve().parent
LIB_PATH = HERE / 'lib' / ('libnextcore.dylib' if sys.platform == 'darwin' else 'libnextcore.so')
SOURCES = sorted(p for d in ('src', 'src/next') for p in (HERE / d).iterdir()    # all of both, as make has it, so a
                 if p.suffix in ('.cpp', '.h', '.inc') and p.name != 'zxcore.cpp')   # new header can't be missed
TIMINGS = {'48k': 1, '128k': 2, 'p3': 3, 'pentagon': 4}
REG_NAMES = ['pc', 'sp', 'af', 'bc', 'de', 'hl', 'ix', 'iy', "af'", "bc'", "de'", "hl'", 'ir', 'im', 'iff1', 'iff2']

_lib = None


def _load_lib():
    global _lib
    if _lib is not None:
        return _lib
    newest = max(f.stat().st_mtime for f in SOURCES if f.exists())
    if not LIB_PATH.exists() or LIB_PATH.stat().st_mtime < newest:
        r = subprocess.run(['make', '-s', '-B', '-C', str(HERE), 'next'], capture_output=True, text=True)      # (-B: make
                                                                                    # goes by whole seconds)
        if r.returncode != 0 or not LIB_PATH.exists():
            raise RuntimeError(f'could not build {LIB_PATH.name} with make in {HERE}:\n{r.stdout}{r.stderr}')
    lib = ctypes.CDLL(str(LIB_PATH))
    P, I, U64, U8P = ctypes.c_void_p, ctypes.c_int, ctypes.c_uint64, ctypes.POINTER(ctypes.c_uint8)
    U64P, U16P = ctypes.POINTER(ctypes.c_uint64), ctypes.POINTER(ctypes.c_uint16)
    sigs = {
        'zxn_new': ([I, I, I, I], P), 'zxn_free': ([P], None), 'zxn_reset': ([P, I], None),
        'zxn_contention': ([P, I], None),
        'zxn_set_bootrom': ([P, ctypes.c_char_p, I], None),
        'zxn_t28': ([P], U64), 'zxn_cpu_clocks': ([P], U64), 'zxn_frame': ([P], U64),
        'zxn_hc_ula': ([P], I), 'zxn_vc_ula': ([P], I), 'zxn_hc': ([P], I), 'zxn_vc': ([P], I),
        'zxn_speed': ([P], I),
        'zxn_run_ticks': ([P, U64], None), 'zxn_run_until_pc': ([P, I, I, U64], I), 'zxn_run_frames': ([P, I], None),
        'zxn_regs': ([P, U16P], None), 'zxn_set_reg': ([P, I, I], None),
        'zxn_peek': ([P, I], I), 'zxn_poke': ([P, I, I, I], None),
        'zxn_sram': ([P], P), 'zxn_bram5': ([P], P), 'zxn_bram7': ([P], P), 'zxn_slot_page': ([P, I], I),
        'zxn_slot_desc': ([P, I, I, ctypes.POINTER(ctypes.c_int)], None),
        'zxn_nr_read': ([P, I], I), 'zxn_nr_write': ([P, I, I], None),
        'zxn_io_in': ([P, I], I), 'zxn_io_out': ([P, I, I], None),
        'zxn_set_keys': ([P, ctypes.c_char_p], None), 'zxn_border': ([P], I),
        'zxn_framebuffer': ([P], P), 'zxn_fb_width': ([], I), 'zxn_fb_height': ([], I),
        'zxn_sd_insert': ([P, ctypes.c_char_p, I, I], I), 'zxn_sd_eject': ([P], None), 'zxn_frame9': ([P, I], ctypes.c_void_p), 'zxn_argb': ([P, ctypes.c_void_p], None), 'zxn_f9_width': ([], I), 'zxn_button': ([P, I], None), 'zxn_set_joy': ([P, I, I], None), 'zxn_set_mouse': ([P, I, I, I, I], None), 'zxn_nr_peek': ([P, I], I), 'zxn_bus_rom': ([P, ctypes.c_char_p, I], None), 'zxn_bus_io_clear': ([P], None), 'zxn_bus_io_add': ([P, I, I, I], None), 'zxn_bus_lines': ([P, I, I, I], None), 'zxn_bus_wait': ([P, I], None), 'zxn_bus_logging': ([P, I], None), 'zxn_bus_log_len': ([P], I), 'zxn_bus_log_get': ([P, I, U64P], None), 'zxn_uart_feed': ([P, I, ctypes.c_char_p, I, U64, I, I, I], None), 'zxn_uart_sent_len': ([P, I], I), 'zxn_uart_sent_get': ([P, I, I, U64P], None), 'zxn_uart_sent_clear': ([P, I], None), 'zxn_uart_cts': ([P, I, I], None), 'zxn_uart_feed_levels': ([P, I, ctypes.c_char_p, U64P, I], None), 'zxn_uart_tx_logging': ([P, I, I], None), 'zxn_uart_tx_log_len': ([P, I], I), 'zxn_uart_tx_log_get': ([P, I, I, U64P], None), 'zxn_uart_rts': ([P, I], I), 'zxn_i2c_rtc': ([P, I, I, I, I, I, I, I, I], None), 'zxn_rtc_ram': ([P, I, I], None), 'zxn_i2c_logging': ([P, I], None), 'zxn_i2c_log_len': ([P], I), 'zxn_i2c_log_get': ([P, I, U64P], None), 'zxn_cvc': ([P], I), 'zxn_sd_timing': ([P, I, I, I, I], None), 'zxn_spi_state': ([P], I), 'zxn_spi_count': ([P], U64),
        'zxn_int_log_len': ([P], I), 'zxn_int_log_get': ([P, I, U64P], None),
        'zxn_io_logging': ([P, I], None), 'zxn_io_log_len': ([P], I), 'zxn_io_log_get': ([P, I, U64P], None),
        'zxn_audio_capture': ([P, I], None), 'zxn_audio_take': ([P, U16P, I], I), 'zxn_audio_cap_len': ([P], I),
        'zxn_audio_rate': ([P, I], None), 'zxn_audio_point': ([P, I], None), 'zxn_audio_out_len': ([P], I),
        'zxn_audio_out': ([P, ctypes.POINTER(ctypes.c_int16), I], I),
        'zxn_audio_out_mode': ([P, ctypes.POINTER(ctypes.c_int16), I, I], I),
        'zxn_audio_config': ([P, ctypes.c_double, ctypes.c_double, ctypes.c_double], I),
        'zxn_audio_level': ([P, ctypes.POINTER(ctypes.c_int)], None),
        'zxn_ay_chan': ([P, I, ctypes.POINTER(ctypes.c_int)], None), 'zxn_ay_env': ([P, I], I),
        'zxn_busak': ([P], I), 'zxn_dma_logging': ([P, I], None), 'zxn_dma_log_len': ([P], I),
        'zxn_dma_log_get': ([P, I, U64P], None),
    }
    for name, (args, res) in sigs.items():
        f = getattr(lib, name)
        f.argtypes = args
        f.restype = res
    _lib = lib
    return lib


_RGB9 = None


def _rgb9_table():
    """9-bit RRRGGGBBB to 24-bit RGB, each channel widened as the Next's video output does: (512, 3) uint8."""
    global _RGB9
    if _RGB9 is None:
        import numpy as np
        v = np.arange(512)
        ch = np.stack([v >> 6, (v >> 3) & 7, v & 7], 1)
        _RGB9 = (ch << 5 | ch << 2 | ch >> 1).astype(np.uint8)
    return _RGB9


class Next:
    """One Spectrum Next. boot='bare' is the power-on state (config mode, the boot ROM's area reading 0xFF unless
    boot_rom= gives bytes); timing/hz/speed are in effect from the start (DESIGN.md §9.1 (1))."""

    def __init__(self, timing='p3', hz=None, speed=0, boot='bare', boot_rom=None, issue=4, roms=None, settings=None,
                 palette=None, rtc='host'):
        """boot='fast' (NEXT-MACHINE.md §7.4 (2)): the firmware's work for timing's personality on MENU.DEF (p3: ZX
        Spectrum Next (standard); 48k, 128k, pentagon: those machines), with the distribution's CONFIG.INI (roms=, or
        $OMSE_AI_NEXT_ROMS, names its machines/next folder) and settings= (a dict of CONFIG.INI keys) over it, then the
        soft reset: the CPU is at 0 in the chosen ROM. hz= overrides CONFIG.INI's 50_60hz, speed= the 3.5 MHz the soft
        reset leaves.

        rtc= (DESIGN.md §9.1 (18) j, Melissa's ruling): 'host', the default, attaches the DS1307 set to the host's clock
        when the machine is made; a datetime.datetime or an ISO 8601 string ('1990-01-01T00:00') sets it to exactly
        that time, for reproducible runs; False is a board with no RTC. The time is the time at start plus emulated
        time, never the host's clock re-read. An attached clock carries NextZXOS's "ZX" signature (see i2c_rtc)."""
        if boot not in ('bare', 'fast'):
            raise ValueError("boot is 'bare' or 'fast'")
        if timing not in TIMINGS:
            raise ValueError(f'timing must be one of {sorted(TIMINGS)}')
        if boot == 'fast':
            firmware = nextboot.Firmware(roms, timing, hz, settings, speed & 3)
            hz = firmware.hz
        self.lib = _load_lib()
        # (fast: the timing and Hz are in effect from the start, as they are by the firmware's pause before its soft
        # reset, which spans several frame syncs; boot.c 584-585)
        self.z = self.lib.zxn_new(TIMINGS[timing], 1 if hz == 60 else 0, 0 if boot == 'fast' else speed & 3, issue)
        if boot_rom is not None:
            self.lib.zxn_set_bootrom(self.z, bytes(boot_rom), len(boot_rom))
        self.sram = (ctypes.c_uint8 * (2 << 20)).from_address(self.lib.zxn_sram(self.z))
        self.bram5 = (ctypes.c_uint8 * 16384).from_address(self.lib.zxn_bram5(self.z))
        self.bram7 = (ctypes.c_uint8 * 8192).from_address(self.lib.zxn_bram7(self.z))
        if boot == 'bare' and palette == 'loader':     # power-on with the loader's palettes, for pictures (§9.1 (13))
            nextboot.loader_palette(self)
            self.nr_write(0x43, 0x00)                  # (the soft reset would clear it; keep the power-on registers)
            self.nr_write(0x40, 0x00)
        self._firmware = None                          # (what the fast boot loads and writes: kept for a hard reset)
        if boot == 'fast':
            self._firmware = firmware
            firmware.start(self)
        if rtc is not False:                           # the RTC, set as the machine starts (§9.1 (18) j)
            self.i2c_rtc(None if rtc == 'host' else rtc)

    def __del__(self):
        if getattr(self, 'z', None):
            self.lib.zxn_free(self.z)
            self.z = None

    def reset(self, hard=False):
        """The reset button. A short press, or F4: the soft reset, back to the start of the ROM. hard=True is a long one,
        or F1: the FPGA loads again, and RAM keeps what it had. On a machine made with boot='fast' the firmware's work
        is done again too, so it comes up as it first did; a bare one is left as at power-on, in config mode."""
        self.lib.zxn_reset(self.z, 1 if hard else 0)
        if hard and self._firmware:
            self._firmware.start(self)

    def contention(self, on=True):
        """Contention is on, as the hardware is; off is for comparisons only."""
        self.lib.zxn_contention(self.z, 1 if on else 0)

    # time and the beam
    t28 = property(lambda self: self.lib.zxn_t28(self.z))
    cpu_clocks = property(lambda self: self.lib.zxn_cpu_clocks(self.z))
    frame = property(lambda self: self.lib.zxn_frame(self.z))
    hc_ula = property(lambda self: self.lib.zxn_hc_ula(self.z))
    vc_ula = property(lambda self: self.lib.zxn_vc_ula(self.z))
    cvc = property(lambda self: self.lib.zxn_cvc(self.z))         # the ULA line + NR 0x64's offset
    speed = property(lambda self: self.lib.zxn_speed(self.z))

    def run_ticks(self, n):
        self.lib.zxn_run_ticks(self.z, n)

    def run_until_pc(self, lo, hi=None, max_ticks=200_000_000):
        return bool(self.lib.zxn_run_until_pc(self.z, lo, lo if hi is None else hi, max_ticks))

    def run_frames(self, n):
        self.lib.zxn_run_frames(self.z, n)

    # the CPU
    def regs(self):
        buf = (ctypes.c_uint16 * 16)()
        self.lib.zxn_regs(self.z, buf)
        r = dict(zip(REG_NAMES, list(buf)))
        r['i'], r['r'] = r['ir'] >> 8, r['ir'] & 0xFF
        return r

    def set_regs(self, **kw):
        for k, v in kw.items():
            if k in ('i', 'r'):                                       # halves of ir
                ir = self.regs()['ir']
                v, k = (v << 8 | ir & 0xFF) if k == 'i' else (ir & 0xFF00 | v & 0xFF), 'ir'
            name = {'af_': "af'", 'bc_': "bc'", 'de_': "de'", 'hl_': "hl'"}.get(k, k)
            self.lib.zxn_set_reg(self.z, REG_NAMES.index(name), v)

    def load(self, addr, data):
        for i, b in enumerate(data):
            self.lib.zxn_poke(self.z, (addr + i) & 0xFFFF, b, 0)

    # memory, through the CPU's map, with no side effects
    def peek(self, a):
        return self.lib.zxn_peek(self.z, a & 0xFFFF)

    def read(self, a, n):
        return bytes(self.peek(a + i) for i in range(n))

    def poke(self, a, v, force=False):
        self.lib.zxn_poke(self.z, a & 0xFFFF, v & 0xFF, 1 if force else 0)

    def write(self, a, data, force=False):
        for i, b in enumerate(data):
            self.poke(a + i, b, force)

    def slot_page(self, i, write=False):
        """What MMU slot i (0-7) shows to reads, or with write=True where a write lands (DESIGN.md §9.1 (8)): a plain
        page number 0x00-0xDF, or ('rom', n), ('altrom', n), 'boot', ('config', p16), 'divmmc-rom', ('divmmc', bank),
        'mf-rom', 'mf-ram', ('l2', page), or None for no memory. ('altrom', n): n 0 is the 128K alternate ROM (SRAM
        0x18000), 1 the 48K one (0x1C000), as the VHDL's alt_128_n."""
        out = (ctypes.c_int * 2)()
        self.lib.zxn_slot_desc(self.z, i, 1 if write else 0, out)
        tag, val = out[0], out[1]
        return [val, ('rom', val), ('altrom', val), 'boot', ('config', val), 'divmmc-rom', ('divmmc', val),
                'mf-rom', 'mf-ram', ('l2', val), 'bus-rom', None][tag]

    def mmu(self, i):
        """The MMU register for slot i (NR 0x50 + i), whatever overrides it."""
        return self.lib.zxn_slot_page(self.z, i)

    # registers and ports, as the CPU sees them (side effects included), taking no time
    def nr_peek(self, n):
        """Read Next register n without touching the 0x243B selection or anything else (§9.1 (20)): for watching a
        running program that polls 253Bh itself."""
        return self.lib.zxn_nr_peek(self.z, n)

    def nr_read(self, n):
        return self.lib.zxn_nr_read(self.z, n)

    def nr_write(self, n, v):
        self.lib.zxn_nr_write(self.z, n, v)

    def io_in(self, port):
        return self.lib.zxn_io_in(self.z, port)

    def io_out(self, port, v):
        self.lib.zxn_io_out(self.z, port, v)

    # the keyboard and the border
    # ---- the keyboard by name (§9.1 (17)): speccy.py's names over set_keys; set_keys itself replaces the lot
    def _keyname(self, n):
        from zxkeys import ROWS, ALIASES
        k = str(n).upper().replace(' ', '') if n != ' ' else 'SPACE'
        k = ALIASES.get(k, k) or k
        for r, row in enumerate(ROWS):
            if k in row:
                return k, r, row.index(k)
        raise KeyError(f'no Spectrum key called {n!r}')

    def _apply_keys(self):
        rows = [0] * 8
        for k in self._keys_down:
            _, r, b = self._keyname(k)
            rows[r] |= 1 << b
        self.set_keys(rows)

    def press(self, *names):
        """Hold keys by speccy.py's names ('A', '0', 'ENTER', 'SPACE', 'CS', 'SS', and zxkeys' aliases)."""
        self._keys_down = getattr(self, '_keys_down', set()) | {self._keyname(n)[0] for n in names}
        self._apply_keys()

    def release(self, *names):
        """Let go of keys by name, or of every key held with no names."""
        down = getattr(self, '_keys_down', set())
        self._keys_down = set() if not names else down - {self._keyname(n)[0] for n in names}
        self._apply_keys()

    def set_keys(self, rows):
        """The keyboard matrix: 8 half-row bytes (row r is read with A8+r low; bit set = key down)."""
        self.lib.zxn_set_keys(self.z, bytes(rows))

    border = property(lambda self: self.lib.zxn_border(self.z))

    # the picture: the ULA's screen as drawn at the beam (352 x 288 at 7 MHz, indexed 0-15)
    PALETTE = [(0, 0, 0), (0, 0, 0xD7), (0xD7, 0, 0), (0xD7, 0, 0xD7), (0, 0xD7, 0), (0, 0xD7, 0xD7), (0xD7, 0xD7, 0),
               (0xD7, 0xD7, 0xD7), (0, 0, 0), (0, 0, 0xFF), (0xFF, 0, 0), (0xFF, 0, 0xFF), (0, 0xFF, 0), (0, 0xFF, 0xFF),
               (0xFF, 0xFF, 0), (0xFF, 0xFF, 0xFF)]

    def framebuffer(self):
        w, h = self.lib.zxn_fb_width(), self.lib.zxn_fb_height()
        return w, h, bytes((ctypes.c_uint8 * (w * h)).from_address(self.lib.zxn_framebuffer(self.z)))

    def frame9(self, blank=True):
        """The visible area as 9-bit RRRGGGBBB colours (0-511), (w, h, values) with w = 704 14 MHz samples, two per
        7 MHz pixel, and h = 288; the ULA's paper pixel (px, py) is samples (96 + 2px, 48 + py) and (97 + 2px, 48 + py)
        (DESIGN.md §9.1 (12)). The HDMI picture: black while blanking or outside HDMI's window (at 60 Hz rows 0-23
        and 264-287, on the Pentagon rows 280-287); blank=False gives the mixer's colour before it wherever a line
        exists, and 0 where none does; row r is vc r - 48 + c_min_vactive, unwrapped (§9.1 (14))."""
        w, h = self.lib.zxn_f9_width(), self.lib.zxn_fb_height()
        return w, h, list((ctypes.c_uint16 * (w * h)).from_address(self.lib.zxn_frame9(self.z, 1 if blank else 0)))

    def frame9_array(self, blank=True):
        """frame9's values as a numpy array of shape (h, w), uint16 (a copy of the frame buffer, no Python list)."""
        import numpy as np
        w, h = self.lib.zxn_f9_width(), self.lib.zxn_fb_height()
        buf = (ctypes.c_uint16 * (w * h)).from_address(self.lib.zxn_frame9(self.z, 1 if blank else 0))
        return np.ctypeslib.as_array(buf).reshape(h, w).copy()

    def image(self, path=None, scale=2):
        """The screen as a PIL image (scaled), saved to path if given: frame9's colours, 3 bits to 8 as the Next's
        video output widens them (v << 5 | v << 2 | v >> 1 a channel), through a 512-entry table."""
        from PIL import Image
        f = self.frame9_array()
        h, w = f.shape
        rgb = _rgb9_table()[f]
        im = Image.frombytes('RGB', (w, h), rgb.tobytes()).resize((w // 2 * scale, h * scale), Image.NEAREST)
        if path:
            im.save(path)
        return im

    # the SD card on the SPI master's card-select 0
    SD_KINDS = ('sdhc', 'sdsc', 'sdv1', 'mmc')     # as speccy.py, in sdcard.h's order

    def sd_insert(self, path, writable=False, kind='sdhc'):
        """Put an SD-card image in the slot (card 0), as speccy.py's sd_insert:
        kind 'sdhc' (block-addressed, the default), 'sdsc', 'sdv1' or 'mmc'.
        Returns 0 on success."""
        if kind not in self.SD_KINDS:
            raise ValueError(f'an SD card is one of {", ".join(self.SD_KINDS)}, not {kind!r}')
        return self.lib.zxn_sd_insert(self.z, str(path).encode(), 1 if writable else 0,
                                      self.SD_KINDS.index(kind))

    def button(self, which):
        """Press the Next's M1 (multiface NMI, needs NR 0x06 b3) or DRIVE (divMMC NMI, needs b4) button: 'm1' or 'drive'."""
        self.lib.zxn_button(self.z, {'m1': 1, 'drive': 2}[which])

    def set_joy(self, left=0, right=0):
        """The two joysticks, a bit per control pressed: R L D U B C A START Y Z X in bits 0-10 (zxnext:3398-3400).
        Kempston reads bits 5:0 (fire, up, down, left, right), MD adds 7:6."""
        self.lib.zxn_set_joy(self.z, left, right)

    # ---- the UARTs and I2C (DESIGN.md §9.1 (18)): the host is each UART's far end, and the DS1307 is optional
    def uart_feed(self, n, data, bit_t28, frame='8N1'):
        """Send data into UART n's Rx pin from now (after any earlier feed, back to back), each bit bit_t28 master
        ticks: start bit, data LSB first, parity if any, stop bits. frame: data bits (5-8), parity N/O/E, stop bits (1-2).
        UART 1's line reaches it only while NR 0xA0 b4 enables the Pi UART; under NR 0x0B's joystick mode neither."""
        data = bytes(data)
        self.lib.zxn_uart_feed(self.z, n, data, len(data), bit_t28, int(frame[0]), {'N': 0, 'O': 1, 'E': 2}[frame[1].upper()],
                               int(frame[2]))

    def uart_feed_levels(self, n, segments):
        """Raw levels on the host's sending wire into UART n: [(level, ticks), ...], after any earlier feed, back to
        back; the wire idles at 1 again after the last (§9.1 (18) i)."""
        levels = bytes(1 if lv else 0 for lv, _ in segments)
        ticks = (ctypes.c_uint64 * len(segments))(*[t for _, t in segments])
        self.lib.zxn_uart_feed_levels(self.z, n, levels, ticks, len(segments))

    def uart_tx_log(self, n, on=True):
        """Log the host's receiving wire for UART n: [(t28, level)] at each change, after the gating and routing,
        an undriven wire idle 1 (zx.uart_tx_events(n); §9.1 (18) i). Turning it off clears the log."""
        self.lib.zxn_uart_tx_logging(self.z, n, 1 if on else 0)

    def uart_tx_events(self, n):
        out = (ctypes.c_uint64 * 2)()
        res = []
        for i in range(self.lib.zxn_uart_tx_log_len(self.z, n)):
            self.lib.zxn_uart_tx_log_get(self.z, n, i, out)
            res.append((out[0], bool(out[1])))
        return res

    def uart_sent(self, n):
        """Every byte UART n put on its Tx pin since the last call, as [(t28, byte)], t28 the tick its start bit's
        falling edge began; then clears them. Nothing for UART 1 without the Pi UART, or for a UART on a joystick port."""
        out = (ctypes.c_uint64 * 2)()
        res = []
        for i in range(self.lib.zxn_uart_sent_len(self.z, n)):
            self.lib.zxn_uart_sent_get(self.z, n, i, out)
            res.append((out[0], out[1]))
        self.lib.zxn_uart_sent_clear(self.z, n)
        return res

    def uart_cts(self, n, level=True):
        """The host's CTS into UART n: True is clear to send (the default)."""
        self.lib.zxn_uart_cts(self.z, n, 1 if level else 0)

    def uart_rts(self, n):
        """UART n's RTS as the host sees it: True ready to receive, False not, None when the pin isn't driven toward
        the host (UART 1 without the Pi UART and hardware flow control, or a UART on a joystick port)."""
        v = self.lib.zxn_uart_rts(self.z, n)
        return None if v < 0 else bool(v)

    def i2c_rtc(self, datetime=None):
        """Attach the DS1307 at 0x68 (DESIGN.md §9.1 (18) j): None sets it to the host's clock at this call; a
        datetime.datetime or an ISO 8601 string ('1990-01-01T00:00', '2000-01-01') to exactly that time; False
        detaches it. From then on it counts emulated time only: the time is the time at start plus emulated time,
        never the host's clock re-read. 24-hour mode, day 1 = Sunday. Its RAM is zero but for NextZXOS's signature,
        3Eh 'Z' and 3Fh 'X' (rtcsig.asm:144-148), as a module once set would hold it. The year is kept as two digits
        (mod 100), which NextZXOS reads as 20xx (rtcsig.asm:55): 1990 shows as 2090, and 2000-01-01 is the earliest
        past it can show."""
        if datetime is False:
            self.lib.zxn_i2c_rtc(self.z, 0, 0, 0, 0, 0, 0, 0, 0)
            return
        import datetime as _dt
        d = datetime if datetime is not None else _dt.datetime.now()
        if isinstance(d, str):
            d = _dt.datetime.fromisoformat(d)
        self.lib.zxn_i2c_rtc(self.z, 1, d.second, d.minute, d.hour, d.isoweekday() % 7 + 1, d.day, d.month, d.year % 100)
        self.lib.zxn_rtc_ram(self.z, 0x3E, ord('Z'))
        self.lib.zxn_rtc_ram(self.z, 0x3F, ord('X'))

    def i2c_log(self, on=True):
        """Log the I2C bus: [(t28, scl, sda)] at each change of either line as the bus sees it (zx.i2c_events)."""
        self.lib.zxn_i2c_logging(self.z, 1 if on else 0)

    @property
    def i2c_events(self):
        out = (ctypes.c_uint64 * 3)()
        res = []
        for i in range(self.lib.zxn_i2c_log_len(self.z)):
            self.lib.zxn_i2c_log_get(self.z, i, out)
            res.append((out[0], out[1], out[2]))
        return res

    # ---- the expansion bus (DESIGN.md §9.1 (19)): the host is whatever is plugged in; nothing by default
    def bus_rom(self, data=None):
        """A ROM cartridge on the bus asserting ROMCS (16K, or 8K mirrored), or None to remove it. With the bus on
        (NR 0x80 b7) and memory cycles enabled, ROM-area reads come from it (or divMMC banks 14/15 with NR 0x80 b6)."""
        data = bytes(data or b'')
        self.lib.zxn_bus_rom(self.z, data, len(data))

    def bus_io(self, answers=None):
        """Static answers for reads the bus gets: {port: byte} for an exact port, {(mask, value): byte} for a decode.
        An answer matching port FE asserts IORQULA, taking FE from the ULA. Replaces any earlier answers."""
        self.lib.zxn_bus_io_clear(self.z)
        for k, b in (answers or {}).items():
            mask, value = k if isinstance(k, tuple) else (0xFFFF, k)
            self.lib.zxn_bus_io_add(self.z, mask, value, b)

    def bus_lines(self, wait=False, int_=False, nmi=False):
        """The device's WAIT, INT and NMI, held (True asserted). INT reaches the CPU with the bus on, I/O enabled and
        NR 0xC4 b7; NMI with the bus on and memory cycles enabled."""
        self.lib.zxn_bus_lines(self.z, 1 if wait else 0, 1 if int_ else 0, 1 if nmi else 0)

    def bus_wait(self, n):
        """n wait states on the next cycle the connector carries."""
        self.lib.zxn_bus_wait(self.z, n)

    def bus_log(self, on=True):
        """Log the cycles the connector carries while the bus is on (zx.bus_events). Turning it off clears it."""
        self.lib.zxn_bus_logging(self.z, 1 if on else 0)

    @property
    def bus_events(self):
        """[(t28, kind, addr, value)], kind 'mr', 'mw', 'ir' or 'iw' (refreshes left out), stamped like io_events."""
        out = (ctypes.c_uint64 * 4)()
        kinds = ('mr', 'mw', 'ir', 'iw')
        res = []
        for i in range(self.lib.zxn_bus_log_len(self.z)):
            self.lib.zxn_bus_log_get(self.z, i, out)
            res.append((out[0], kinds[out[1]], out[2], out[3]))
        return res

    def set_mouse(self, x=0, y=0, buttons=0, wheel=0):
        """The Kempston mouse: X and Y counts (0-255, as the PS/2 side accumulates them), buttons b0 left, b1 right,
        b2 middle, and the wheel's 4-bit count. Ports xBDF, xFDF and xADF read them (zxnext:3496-3520)."""
        self.lib.zxn_set_mouse(self.z, x, y, buttons, wheel)

    def sd_eject(self):
        self.lib.zxn_sd_eject(self.z)

    def sd_timing(self, ncr=1, nac=3, busy=2, init_tries=2):
        """The card's delays, in SPI bytes, as speccy.py's: before a response (N_CR, 0-8 on a real SD card), before
        a data block (N_AC), busy after a write; and how many ACMD41s it takes to leave the idle state."""
        self.lib.zxn_sd_timing(self.z, ncr, nac, busy, init_tries)

    spi_state = property(lambda self: self.lib.zxn_spi_state(self.z))
    spi_count = property(lambda self: self.lib.zxn_spi_count(self.z))

    # logs
    @property
    def int_log(self):
        out = (ctypes.c_uint64 * 2)()
        res = []
        for i in range(self.lib.zxn_int_log_len(self.z)):
            self.lib.zxn_int_log_get(self.z, i, out)
            res.append((out[0], out[1] or None))           # None: still low (§9.1 (4))
        return res

    # the sound (src/next_audio.h, Slide Fern): the mixer's output at every 1.75 MHz enable, 13 bits a side (0-5998),
    # as audio_mixer.vhd makes it; resampled raw is 0-29990, default playback is bias-conditioned in C
    def audio_capture(self, on=True):
        """Start (or stop) keeping the mixer's (L, R) at every enable, for audio_take()."""
        self.lib.zxn_audio_capture(self.z, 1 if on else 0)

    def audio_take(self):
        """The captured enables since the last take: an int32 array of shape (n, 2), (L, R) each 0-5998."""
        import numpy as np
        n = self.lib.zxn_audio_cap_len(self.z)
        buf = (ctypes.c_uint16 * max(n, 1))()
        n = self.lib.zxn_audio_take(self.z, buf, n)
        return np.frombuffer(buf, np.uint16, n).reshape(-1, 2).astype(np.int32)

    def audio(self, rate=48000, *, raw=False):
        """Stereo int16 (n, 2), conditioned in the native resampler by default.

        raw=True gives the original 0-29990 samples. Either mode consumes
        the same interval; the controller always advances, even on raw
        reads. A new rate restarts its state for future samples; already
        queued samples are returned at their old rate, as before.
        """
        import numpy as np
        if not isinstance(rate, int) or isinstance(rate, bool) or not 0 < rate <= 1750000:
            raise ValueError('audio rate must be an integer in 1..1750000')
        self.lib.zxn_audio_rate(self.z, rate)
        n = self.lib.zxn_audio_out_len(self.z)
        buf = (ctypes.c_int16 * max(n, 1))()
        n = self.lib.zxn_audio_out_mode(self.z, buf, n, int(raw))
        return np.frombuffer(buf, np.int16, n).reshape(-1, 2).copy()

    def audio_config(self, *, hold_ms=250, release_ms=250, attack_ms=2):
        """Set causal bias timings and restart the controller for future samples.

        Existing queued samples are unchanged. No backwards end fade or
        automatic tail; a deliberate cut during sound may still click.
        """
        if self.lib.zxn_audio_config(self.z, hold_ms, release_ms, attack_ms):
            raise ValueError('audio timings must be finite milliseconds in (0, 60000]')

    def audio_hdmi(self, on=True):
        """From now on, audio() takes the mixer's value at each output instant, as the Next's HDMI encoder does
        (hdmidataencoder.v:198-205, its averaging commented out), so ultrasonic tones and fast noise fold into the
        band as they do on a real Next heard over HDMI; off (the default) is a box filter, nearer the analogue jack."""
        self.lib.zxn_audio_point(self.z, 1 if on else 0)

    def audio_level(self):
        """The mixer's (L, R) now, 0-5998 each."""
        out = (ctypes.c_int * 2)()
        self.lib.zxn_audio_level(self.z, out)
        return out[0], out[1]

    def ay_chan(self, chip):
        """A chip's three channel outputs now (8 bits each, after its volume table)."""
        if not 0 <= chip <= 2:
            raise ValueError(f'no AY chip {chip}: there are three, 0-2')
        out = (ctypes.c_int * 3)()
        self.lib.zxn_ay_chan(self.z, chip, out)
        return tuple(out)

    def ay_env(self, chip):
        """A chip's envelope step now, 0-31."""
        if not 0 <= chip <= 2:
            raise ValueError(f'no AY chip {chip}: there are three, 0-2')
        return self.lib.zxn_ay_env(self.z, chip)

    def ay_log(self):
        """The CPU's AY writes in the I/O log (io_log(True) first; io_out isn't logged): [(t28, port, value)]."""
        return [(t, port, v) for t, _, port, v, rw in self.io_events
                if rw == 'w' and (port & 0xFF) == 0xFD and (port >> 14) in (2, 3)]

    @staticmethod
    def write_wav(path, samples, rate=48000):
        """Write samples as supplied, with no second conditioning pass.

        For a hardware-faithful file, obtain samples with audio(raw=True).
        For listening, audio() is already conditioned by the native core.
        """
        import wave
        with wave.open(str(path), 'wb') as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(samples.astype('<i2').tobytes())

    def io_log(self, on=True):
        self.lib.zxn_io_logging(self.z, 1 if on else 0)

    # the DMA (DESIGN.md §9.1 (16))
    busak = property(lambda self: bool(self.lib.zxn_busak(self.z)))   # the CPU has granted the bus to the DMA

    def dma_log(self, on=True):
        """Clear and start (or stop) the log of the DMA's bus cycles."""
        self.lib.zxn_dma_logging(self.z, 1 if on else 0)

    @property
    def dma_events(self):
        """[(t28, cpu_clocks, kind, addr, value)], one per DMA bus cycle, kind 'mr'/'mw'/'ir'/'iw', stamped just
        before the rising CPU edge that enters TRANSFERING_READ_1 or TRANSFERING_WRITE_1."""
        out = (ctypes.c_uint64 * 5)()
        res = []
        for i in range(self.lib.zxn_dma_log_len(self.z)):
            self.lib.zxn_dma_log_get(self.z, i, out)
            res.append((out[0], out[1], ('mr', 'mw', 'ir', 'iw')[out[2]], out[3], out[4]))
        return res

    @property
    def io_events(self):
        out = (ctypes.c_uint64 * 5)()
        res = []
        for i in range(self.lib.zxn_io_log_len(self.z)):
            self.lib.zxn_io_log_get(self.z, i, out)
            res.append((out[0], out[1], out[2], out[3], 'w' if out[4] else 'r'))
        return res
