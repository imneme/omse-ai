#!/usr/bin/env python3
"""omse-ai: a headless ZX Spectrum (48K and 128K) you can script and *look at*.

The core (src/zxcore.cpp) is OMSE, Melissa O'Neill's emulator, reshaped as a C
library.  This module drives it through ctypes: run frames, press keys, type
BASIC (keyword entry and all), load TAPs through the ROM, save and load
snapshots, and turn what happened into PNGs, contact sheets, text and numbers.

    from speccy import Speccy
    zx = Speccy()                    # boots the 48K ROM
    zx.type('10 PRINT "HELLO"\\n')    # types keywords the Spectrum way
    zx.type('RUN\\n'); zx.wait_ready()
    zx.shot('out/hello.png')
    print(zx.screen_text())

The ROMs are not included: see README.md, "Bring your own ROMs".  The command
line (./speccy.py run script.zx, and the rest) is in zxscript.py; MANUAL.md
has everything.
"""

import ctypes
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB_PATH = HERE / 'lib' / ('libzxcore.dylib' if sys.platform == 'darwin' else 'libzxcore.so')
LIB_SOURCES = sorted(p for p in (HERE / 'src').iterdir() if p.suffix in ('.cpp', '.h', '.inc'))   # all of src/, as
                                                              # make has it (the Next's, in src/next, are next.py's)

# The ROMs: a folder holding 48.rom, 128-0.rom and 128-1.rom (the names OMSE
# and most emulators use), and for the +2A plus2a-0.rom .. plus2a-3.rom (its v4.1
# ROM in four 16K parts) or, failing those, plus3-0.rom .. plus3-3.rom (the +3's
# v4.0, which runs on a +2A too; Fuse's names).  The +3 looks for those first and
# the +2A's second.  $OMSE_AI_ROMS, or roms/ here.
ROM_NAMES = {'48': '48.rom', '128-0': '128-0.rom', '128-1': '128-1.rom'}
ROM_NAMES.update({f'plus2a-{k}': f'plus2a-{k}.rom' for k in range(4)})
ROM_NAMES.update({f'plus3-{k}': f'plus3-{k}.rom' for k in range(4)})
MODELS = (48, 128, '+2a', '+3')
ROM_SIZE = 16384


class ROMError(Exception):
    """A ROM is missing or isn't a ROM."""


class MissingTool(RuntimeError):
    """Something omse-ai needs for this job isn't installed (the message says what)."""


def pil():
    """Pillow's Image, ImageDraw and ImageFont, or a MissingTool saying how to get them."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        raise MissingTool(f'no Pillow in this Python ({sys.executable}), and pictures need it: '
                          'pip install Pillow') from None
    return Image, ImageDraw, ImageFont


SNA128 = 49179 + 4 + 5 * 16384               # the smallest 128K SNA (131,103 bytes; 147,487 with bank 5 or 2 paged twice)

def roms_dir():
    """Where the ROMs are looked for: $OMSE_AI_ROMS, else roms/ in the repository."""
    env = os.environ.get('OMSE_AI_ROMS')
    return Path(env).expanduser() if env else HERE / 'roms'


def plus2a_roms(paths=None):
    """The +2A's four 16K ROMs: plus2a-0.rom .. plus2a-3.rom from roms_dir() (or plus3-*.rom), or `paths`,
    four 16K files or one 64K image (as Garry Lancaster's +3e ROMs come, the 'E' file)."""
    if paths is None:
        try:
            return [rom_bytes(f'plus2a-{k}') for k in range(4)]
        except ROMError:
            return [rom_bytes(f'plus3-{k}') for k in range(4)]
    if isinstance(paths, (str, Path)):
        data = Path(paths).expanduser().read_bytes()
        if len(data) != 4 * ROM_SIZE:
            raise ROMError(f'{paths} is {len(data)} bytes; a +2A ROM image in one file is {4 * ROM_SIZE}.')
        return [data[k * ROM_SIZE:(k + 1) * ROM_SIZE] for k in range(4)]
    paths = list(paths)
    if len(paths) != 4:
        raise ValueError(f'a +2A has four ROMs, not {len(paths)}')
    return [rom_bytes(f'plus2a-{k}', p) for k, p in enumerate(paths)]


def plus3_roms(paths=None):
    """The +3's four ROMs: plus3-0.rom .. plus3-3.rom (its own v4.0) from roms_dir(), or failing those the
    +2A's plus2a-*.rom (the same ROM, v4.1, which drives the disk too); or `paths`, as plus2a_roms takes them."""
    if paths is not None:
        return plus2a_roms(paths)
    try:
        return [rom_bytes(f'plus3-{k}') for k in range(4)]
    except ROMError:
        return [rom_bytes(f'plus2a-{k}') for k in range(4)]


def decode_pulses(pulses):
    """Pulse lengths in T-states, as a cassette recorder hears them, read as TAP bytes: each block a pilot of
    256 or more pulses near 2168 T, two shorter sync pulses, then a bit to each pair (855 T a pulse for a 0,
    1710 for a 1, most significant first), up to a pulse too long or too short to be a bit."""
    out, i, n = bytearray(), 0, len(pulses)
    while i < n:
        run = 0
        while i < n and 1800 <= pulses[i] <= 2600:
            run += 1
            i += 1
        if run < 256:
            i += 1 if run == 0 else 0
            continue
        if i + 2 > n or not (400 <= pulses[i] <= 1000 and 400 <= pulses[i + 1] <= 1100):
            continue
        i += 2
        data, byte, nbits = bytearray(), 0, 0
        while i + 1 < n and 1200 <= pulses[i] + pulses[i + 1] <= 4200:
            byte = (byte << 1) | (pulses[i] + pulses[i + 1] > 2565)
            nbits += 1
            i += 2
            if nbits == 8:
                data.append(byte)
                byte, nbits = 0, 0
        if data:
            out += len(data).to_bytes(2, 'little') + data
    return bytes(out)


def rom_bytes(which='48', path=None):
    """The 16K of one ROM ('48', '128-0' or '128-1'), checked.  `path` overrides
    where it's read from.  Raises ROMError with directions if it's missing or
    isn't a ROM (a failed download is often a web page)."""
    p = Path(path).expanduser() if path else roms_dir() / ROM_NAMES[which]
    if not p.exists():
        where = 'the path you gave' if path else (
            '$OMSE_AI_ROMS' if os.environ.get('OMSE_AI_ROMS') else 'roms/ (set OMSE_AI_ROMS to look elsewhere)')
        raise ROMError(
            f'no ROM at {p}\n'
            f'  omse-ai needs the ZX Spectrum ROMs and does not include them. It looked in {where}.\n'
            f'  Put 48.rom (and 128-0.rom, 128-1.rom for the 128) there: README.md, "Bring your own ROMs",\n'
            f'  has a download recipe.')
    data = p.read_bytes()
    if data[:1] == b'<' or b'<html' in data[:512].lower():
        raise ROMError(f'{p} is a web page, not a ROM: the download fetched HTML. '
                       'Fetch the raw file (README.md, "Bring your own ROMs").')
    if len(data) != ROM_SIZE:
        raise ROMError(f'{p} is {len(data)} bytes; a Spectrum ROM is {ROM_SIZE}.')
    return data


FPS = 50.08   # 3.5 MHz / 69888 T-states per frame
T_PER_FRAME = 69888
CLOCK = 3_500_000

# ---------------------------------------------------------------------------
# Palette: index = colour + 8 * bright.  Normal at 0xD7, bright at 0xFF.
N, B = 0xD7, 0xFF
PALETTE = [
    (0, 0, 0), (0, 0, N), (N, 0, 0), (N, 0, N), (0, N, 0), (0, N, N), (N, N, 0), (N, N, N),
    (0, 0, 0), (0, 0, B), (B, 0, 0), (B, 0, B), (0, B, 0), (0, B, B), (B, B, 0), (B, B, B),
]
def ulaplus_rgb(v):
    """A ULAplus palette entry (GGGRRRBB) as RGB, widened as the Next's video does: blue's third bit is B1 | B0, and
    each 3-bit channel c becomes c << 5 | c << 2 | c >> 1."""
    r, g, b = (v >> 2) & 7, (v >> 5) & 7, (v & 3) << 1 | ((v >> 1) | v) & 1
    return tuple(c << 5 | c << 2 | c >> 1 for c in (r, g, b))


COLOUR_NAMES = ['black', 'blue', 'red', 'magenta', 'green', 'cyan', 'yellow', 'white']

# ---------------------------------------------------------------------------
# System variables we lean on (addresses from the 48K ROM disassembly)
KSTATE = 23552    # two 4-byte key sets; byte 0 bit 7 set = free
LAST_K = 23560
FLAGS = 23611     # bit 5: new key; bit 3: keyboard in L mode (else K)
TV_FLAG = 23612   # bit 3: edit line needs redrawing
ERR_NR = 23610    # report code - 1 (0xFF = OK)
MODE = 23617      # 0 = K/L/C, 1 = E, 2 = G
PPC = 23621       # line number of the statement being executed
E_LINE = 23641
X_PTR = 23647
K_CUR = 23643
FLAGS2 = 23658    # bit 3: caps lock
FLAGX = 23665     # bit 5: INPUT mode
UDG = 23675
FRAMES = 23672

_lib = None


class ZXSyntaxError(Exception):
    pass


def _load_lib():
    global _lib
    if _lib is not None:
        return _lib
    newest = max(f.stat().st_mtime for f in LIB_SOURCES)
    if not LIB_PATH.exists() or LIB_PATH.stat().st_mtime < newest:
        # build (or rebuild) the core: make, with a C++20 compiler
        r = subprocess.run(['make', '-s', '-B', '-C', str(HERE), 'zx'], capture_output=True, text=True)
        if r.returncode != 0 or not LIB_PATH.exists():
            raise MissingTool(f'could not build {LIB_PATH.name} with make in {HERE} '
                               f'(it needs make and a C++20 compiler):\n{r.stdout}{r.stderr}')
    lib = ctypes.CDLL(str(LIB_PATH))
    P, U8P, I, U16, U64 = ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint8), ctypes.c_int, ctypes.c_uint16, ctypes.c_uint64
    sigs = {
        'zx_new': ([], P), 'zx_free': ([P], None),
        'zx_load_rom': ([P, ctypes.c_char_p, I], None), 'zx_reset': ([P], None),
        'zx_load_sna': ([P, ctypes.c_char_p, I], I), 'zx_save_sna': ([P, U8P, I], I),
        'zx_run_frames': ([P, I], I), 'zx_run_until_pc': ([P, U16, U16, U64], I),
        'zx_run_tstates': ([P, U64], None), 'zx_run_until_breaks': ([P, U64], I),
        'zx_add_break': ([P, U16, U16], None), 'zx_clear_breaks': ([P], None), 'zx_hit_pc': ([P], I),
        'zx_set_keys': ([P, ctypes.c_char_p], None), 'zx_set_kempston': ([P, ctypes.c_uint8], None),
        'zx_memory': ([P], P), 'zx_framebuffer': ([P], P),
        'zx_fb_width': ([], I), 'zx_fb_height': ([], I),
        'zx_frame': ([P], U64), 'zx_render_static': ([P], None),
        'zx_frame_pos': ([P], I), 'zx_frame_len': ([P], I),
        'zx_make_128': ([P, ctypes.c_char_p, ctypes.c_char_p], None), 'zx_model': ([P], I),
        'zx_make_plus2a': ([P, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p], None),
        'zx_paging2': ([P], I),
        'zx_clock': ([P], I), 'zx_paging': ([P], I), 'zx_bank': ([P, I], P), 'zx_poke': ([P, I, I], None),
        'zx_ay_record': ([P, I], None), 'zx_ay_rate': ([], I),
        'zx_ay_samples_len': ([P], I), 'zx_ay_samples_get': ([P, ctypes.POINTER(ctypes.c_float)], None),
        'zx_ay_samples_clear': ([P], None), 'zx_ay_log_len': ([P], I),
        'zx_ay_log_get': ([P, ctypes.POINTER(ctypes.c_uint64)], None), 'zx_ay_log_clear': ([P], None), 'zx_tstates': ([P], U64), 'zx_border': ([P], I),
        'zx_regs': ([P, ctypes.POINTER(ctypes.c_uint16)], None),
        'zx_tape_insert': ([P, ctypes.c_char_p, I], None), 'zx_tape_play': ([P, I], None), 'zx_tape_playing': ([P], I),
        'zx_tape_record': ([P, I], None), 'zx_mic_len': ([P], I), 'zx_mic_get': ([P, ctypes.c_void_p], None),
        'zx_mic_clear': ([P], None), 'zx_tape_pos': ([P], I), 'zx_tape_len': ([P], I),
        'zx_tape_out_len': ([P], I), 'zx_tape_out_get': ([P, U8P], None), 'zx_tape_out_clear': ([P], None),
        'zx_loads': ([P], I), 'zx_saves': ([P], I),
        'zx_log_audio': ([P, I], None), 'zx_audio_len': ([P], I),
        'zx_audio_get': ([P, ctypes.POINTER(ctypes.c_uint64)], None), 'zx_audio_clear': ([P], None),
        'zx_ear': ([P], I),
        'zx_text_len': ([P], I), 'zx_text_get': ([P, U8P], None), 'zx_text_clear': ([P], None),
        'zx_execmap': ([P, I, I], None), 'zx_execmap_get': ([P], P),
        'zx_div_fit': ([P, ctypes.c_char_p, I, I, I], I), 'zx_div_unfit': ([P], None),
        'zx_div_wp': ([P, I], None), 'zx_div_state': ([P, ctypes.POINTER(ctypes.c_int)], None),
        'zx_div_eeprom': ([P], P), 'zx_div_ram': ([P, I], P), 'zx_nmi': ([P], None),
        'zx_tape_traps': ([P, I], None),
        'zx_sd_insert': ([P, ctypes.c_char_p, I, I], I), 'zx_sd_eject': ([P], None),
        'zx_sd_sectors': ([P], ctypes.c_uint32), 'zx_sd_timing': ([P, I, I, I, I], None),
        'zx_sd_log_len': ([P], I), 'zx_sd_log_get': ([P, ctypes.POINTER(ctypes.c_uint64)], None),
        'zx_sd_log_clear': ([P], None),
        'zx_spi_gap': ([P, I], None), 'zx_spi_early': ([P], U64), 'zx_spi_early_at': ([P, I], I),
        'zx_fdc_fit': ([P, I], I), 'zx_fdc_fitted': ([P], I), 'zx_fdc_timing': ([P, I], None), 'zx_fdc_drive': ([P, I, I, I, I], None),
        'zx_disk_insert': ([P, I, ctypes.c_char_p, I, I], I), 'zx_disk_blank': ([P, I, I, I, I], I),
        'zx_disk_eject': ([P, I], None), 'zx_disk_wp': ([P, I, I], None), 'zx_disk_loaded': ([P, I], I),
        'zx_disk_save_len': ([P, I], I), 'zx_disk_save_get': ([P, U8P], None),
        'zx_fdc_status': ([P], I), 'zx_fdc_read': ([P], I), 'zx_fdc_write': ([P, I], None),
        'zx_fdc_state': ([P, ctypes.POINTER(ctypes.c_int)], None),
        'zx_fdc_log_len': ([P], I), 'zx_fdc_log_get': ([P, U8P], None), 'zx_fdc_log_clear': ([P], None),
        'zx_port_in': ([P, I], I), 'zx_port_out': ([P, I, I], None),
        'zx_timex': ([P, I], None), 'zx_timex_on': ([P], I), 'zx_timex_port': ([P], I),
        'zx_framebuffer_wide': ([P], P),
        'zx_ulaplus': ([P, I], None), 'zx_ulaplus_on': ([P], I),
        'zx_ulaplus_state': ([P, ctypes.POINTER(ctypes.c_int)], None),
        'zx_ulaplus_palette': ([P, ctypes.POINTER(ctypes.c_uint8), I], None),
        'zx_floating_bus': ([P, I], None), 'zx_contention': ([P, I], None), 'zx_contention_on': ([P], I), 'zx_stalled': ([P], U64),
        'zx_snow': ([P, I], None), 'zx_snowed': ([P], U64),
    }
    for name, (args, res) in sigs.items():
        f = getattr(lib, name)
        f.argtypes = args
        f.restype = res
    _lib = lib
    return lib


class Speccy:
    """One Spectrum: a 48K, with model=128 a Spectrum 128 at its menu, or with
    model='+2a' a black +2A (no disk drive) at its menu, or with model='+3' a +3 (the
    +2A with its floppy disk controller and 3" drive A:, docs/plus3.md).  Boots the ROM unless
    given a snapshot.  The ROMs come from roms_dir() ($OMSE_AI_ROMS or roms/);
    rom= overrides the 48K ROM's path, roms128=(rom0, rom1) the 128's, and
    roms_plus2a the +2A's or +3's: four 16K paths, or one 64K image (Garry Lancaster's
    +3e ROMs come both ways: docs/plus2a.md)."""

    def __init__(self, sna=None, rom=None, boot_frames=None, model=None, roms128=None, roms_plus2a=None):
        if model is None:             # a 48K, unless a 128K snapshot says otherwise
            model = 128 if sna and Path(sna).stat().st_size >= SNA128 else 48
        if isinstance(model, str):
            model = model.lower()
        if model not in MODELS:
            raise ValueError(f"model is 48, 128, '+2a' or '+3', not {model!r}")
        # read the ROMs first, so a missing one is reported before anything else happens
        if model == 128:
            r0, r1 = roms128 or (None, None)
            r0, r1 = rom_bytes('128-0', r0), rom_bytes('128-1', r1)
            self.rom = r1                 # the 48K BASIC ROM: token and key tables
        elif model in ('+2a', '+3'):
            p4 = plus2a_roms(roms_plus2a) if model == '+2a' else plus3_roms(roms_plus2a)
            self.rom = p4[3]              # ROM 3 is its 48 BASIC
        else:
            self.rom = rom_bytes('48', rom)
        self.lib = _load_lib()
        self.z = self.lib.zx_new()
        if model == 128:
            self.lib.zx_make_128(self.z, r0, r1)
        elif model in ('+2a', '+3'):
            self.lib.zx_make_plus2a(self.z, *p4)
            if model == '+3':
                self.lib.zx_fdc_fit(self.z, 1)
        else:
            self.lib.zx_load_rom(self.z, self.rom, len(self.rom))
        self.model = model
        self.clock = self.lib.zx_clock(self.z)
        self.frame_len = self.lib.zx_frame_len(self.z)
        self.fps = self.clock / self.frame_len
        if boot_frames is None:
            boot_frames = 100 if model == 48 else 150
        W, H = self.lib.zx_fb_width(), self.lib.zx_fb_height()
        self.W, self.H = W, H
        self.mem = (ctypes.c_uint8 * 65536).from_address(self.lib.zx_memory(self.z))
        self._fb = (ctypes.c_uint8 * (W * H)).from_address(self.lib.zx_framebuffer(self.z))
        self._fbw = (ctypes.c_uint8 * (2 * W * H)).from_address(self.lib.zx_framebuffer_wide(self.z))
        self._keys_down = set()       # names of matrix keys currently held
        self.frames = []              # (label, image) collected for contact sheets
        self.every = 0                # auto-collect every N frames (0 = off)
        self._since = 0
        self.log = []                 # human-readable log of script steps
        from zxkeys import KeyTables
        self.kt = KeyTables(self.rom)
        if sna:
            self.load_sna(sna)
        elif boot_frames:
            self.run(boot_frames)     # the ROM's RAM test and © message take ~1.5 s

    def __del__(self):
        try:
            self.lib.zx_free(self.z)
            self.z = None
        except Exception:
            pass

    # -- time ---------------------------------------------------------------
    @property
    def frame(self):
        return self.lib.zx_frame(self.z)

    @property
    def seconds(self):
        return self.frame / self.fps

    def run(self, frames=1):
        """Run whole frames, collecting contact-sheet frames if `every` is set."""
        frames = int(frames)
        if not self.every:
            self.lib.zx_run_frames(self.z, frames)
            return
        while frames > 0:
            step = min(frames, self.every - self._since)
            self.lib.zx_run_frames(self.z, step)
            frames -= step
            self._since += step
            if self._since >= self.every:
                self._since = 0
                self.grab()

    def run_seconds(self, s):
        self.run(round(s * self.fps))

    # -- memory and registers ----------------------------------------------
    def peek(self, a):
        return self.mem[a & 0xFFFF]

    def peek16(self, a):
        return self.mem[a] | (self.mem[(a + 1) & 0xFFFF] << 8)

    def poke(self, a, v):
        self.lib.zx_poke(self.z, a, v & 0xFF)       # as the CPU's write would land (128 mirrors)

    def read(self, a, n):
        return bytes(self.mem[a:a + n])

    def write(self, a, data):
        for i, b in enumerate(data):
            self.poke(a + i, b)

    def regs(self):
        buf = (ctypes.c_uint16 * 16)()
        self.lib.zx_regs(self.z, buf)
        names = ['pc', 'sp', 'af', 'bc', 'de', 'hl', 'ix', 'iy',
                 "af'", "bc'", "de'", "hl'", 'ir', 'im', 'iff1', 'iff2']
        return dict(zip(names, list(buf)))

    @property
    def pc(self):
        return self.regs()['pc']

    @property
    def border(self):
        return self.lib.zx_border(self.z)

    # -- snapshots -----------------------------------------------------------
    def load_sna(self, path):
        data = Path(path).read_bytes()
        if len(data) >= SNA128 and self.model == 48:
            raise ValueError(f'{path}: a 128K snapshot ({len(data)} bytes) needs Speccy(model=128) or a +2A')
        if self.lib.zx_load_sna(self.z, data, len(data)) != 0:
            raise ValueError(f'{path}: not a SNA snapshot ({len(data)} bytes; a 48K SNA is 49,179, '
                             f'a 128K one 131,103 or 147,487)')
        self._keys_down.clear()
        self._apply_keys()

    def save_sna(self, path):
        buf = (ctypes.c_uint8 * 147487)()
        n = self.lib.zx_save_sna(self.z, buf, len(buf))
        if n == -2:
            raise ValueError('a +2A in a special (all-RAM) paging mode: a SNA has no way to say so')
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(bytes(buf[:n]))
        return path

    # -- the picture ---------------------------------------------------------
    def indices(self, border=True, wide=False):
        """The last complete frame as palette indices (bytes, row-major). wide=True gives the picture at two
        samples a pixel (704 across, or 512 without the border), which the Timex modes draw while they're on."""
        raw, W, x0, w = (bytes(self._fbw), 2 * self.W, 96, 512) if wide else (bytes(self._fb), self.W, 48, 256)
        if border:
            return raw, W, self.H
        rows = [raw[(48 + y) * W + x0:(48 + y) * W + x0 + w] for y in range(192)]
        return b''.join(rows), w, 192

    def image(self, border=True, scale=1, wide=None):
        """The last frame as a PIL image. With the Timex modes on (or wide=True) it's the picture at two samples
        a pixel, so hi-res's 512 across shows: 704 x 576 with the border, at least, which is the size of
        scale=2 without them, and larger by scale // 2."""
        Image, _, _ = pil()
        if wide is None:
            wide = self.timex_on
        data, w, h = self.indices(border, wide)
        im = Image.frombytes('P', (w, h), data)
        pal = PALETTE + ([ulaplus_rgb(v) for v in self.ulaplus_palette()] if self.ulaplus_on else [])
        im.putpalette([c for rgb in pal for c in rgb])
        im = im.convert('RGB')
        sx, sy = (max(1, scale // 2), 2 * max(1, scale // 2)) if wide else (scale, scale)
        if (sx, sy) != (1, 1):
            im = im.resize((w * sx, h * sy), Image.NEAREST)
        return im

    def shot(self, path, border=True, scale=2):
        """Save the current frame as PNG (default 2x, nearest neighbour)."""
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        im = self.image(border, scale)
        im.save(path)
        return path

    def grab(self, label=None):
        """Add the current frame to the contact-sheet collection."""
        if label is None:
            label = f'f{self.frame}  {self.seconds:.1f}s'
        self.frames.append((label, self.image(True, 1)))

    # -- text on screen ------------------------------------------------------
    def screen_text(self, udg_as='?', show_inverse=False):
        """Read the 24x32 character screen by matching cells against the ROM
        font (and the UDGs), either polarity.  Unknown cells become '·'."""
        from zxkeys import screen_text
        return screen_text(self, udg_as=udg_as)

    def printed(self, clear=False):
        """Everything the ROM has printed to the main screen (stream 2) since
        the last clear, with keyword tokens expanded."""
        n = self.lib.zx_text_len(self.z)
        buf = (ctypes.c_uint8 * max(n, 1))()
        self.lib.zx_text_get(self.z, buf)
        if clear:
            self.lib.zx_text_clear(self.z)
        return self.kt.detokenize(bytes(buf[:n]))

    # -- keyboard ------------------------------------------------------------
    def _apply_keys(self):
        rows = [0xFF] * 8
        for name in self._keys_down:
            r, bit = self.kt.MATRIX[name]
            rows[r] &= ~(1 << bit)
        self.lib.zx_set_keys(self.z, bytes(rows))

    def press(self, *names):
        for n in names:
            self._keys_down.add(self.kt.keyname(n))
        self._apply_keys()

    def release(self, *names):
        if not names:
            self._keys_down.clear()
        for n in names:
            self._keys_down.discard(self.kt.keyname(n))
        self._apply_keys()

    def hold(self, keys, frames=5):
        """Hold a chord ('SS+P', 'Q', ['CS','5']) for some frames, then let go."""
        names = self.kt.chord(keys)
        self.press(*names)
        self.run(frames)
        self.release(*names)

    def tap(self, keys, frames=3, after=3):
        self.hold(keys, frames)
        self.run(after)

    def joystick(self, bits):
        """Kempston: bits = 'RLDUF' letters held (right, left, down, up, fire)."""
        v = 0
        for ch, bit in zip('RLDUF', range(5)):
            if ch in bits.upper():
                v |= 1 << bit
        self.lib.zx_set_kempston(self.z, v)

    # -- typing the Spectrum way --------------------------------------------
    def mode(self):
        """The editor's cursor mode as the ROM sees it: K, L, C, E or G."""
        m = self.peek(MODE)
        if m == 1:
            return 'E'
        if m == 2:
            return 'G'
        if not self.peek(FLAGS) & 0x08:
            return 'K'
        return 'C' if self.peek(FLAGS2) & 0x08 else 'L'

    def edit_line(self):
        """Bytes of the line being edited (or INPUT being typed)."""
        a = self.peek16(E_LINE)
        if self.peek(FLAGX) & 0x20:     # INPUT mode: the line lives at WORKSP
            a = self.peek16(23649)
        out = bytearray()
        while len(out) < 1024:
            b = self.peek(a + len(out))
            if b == 0x0D:
                break
            out.append(b)
        return bytes(out)

    def _key_ready(self, main_code):
        """True when the ROM will register `main_code` as a fresh key."""
        if self.peek(FLAGS) & 0x20:          # previous key not yet consumed
            return False
        s0, s1 = self.peek(KSTATE), self.peek(KSTATE + 4)
        if main_code in (s0, s1):            # would count as a repeat
            return False
        return bool(s0 & 0x80 or s1 & 0x80)  # a free set

    def keystroke(self, chord, max_frames=60):
        """Press one chord and wait, frame by frame, until the ROM has taken it.
        Closed loop: reads KSTATE, FLAGS and TV_FLAG instead of guessing timing."""
        names = self.kt.chord(chord)
        code = self.kt.main_code(names)
        for _ in range(max_frames):
            if self._key_ready(code):
                break
            self.run(1)
        self.press(*names)
        took = False
        for _ in range(max_frames):
            self.run(1)
            if code in (self.peek(KSTATE), self.peek(KSTATE + 4)):
                took = True
                break
        self.release(*names)
        self.run(1)
        return took

    def type(self, text, raw=False, verify=True):
        """Type text into the ROM editor, choosing keystrokes from the cursor
        mode as it goes: keywords in K mode are one letter, THEN is SS+G, SIN is
        E-mode Q, and so on.  '\\n' presses ENTER.  With raw=True, nothing is
        treated as a keyword (for INPUT answers).  Returns the keystrokes used."""
        from zxkeys import tokenize_line
        used = []
        for li, piece in enumerate(text.split('\n')):
            if li > 0:
                self._enter(used, verify)
            if not piece:
                continue
            if raw:
                units = [self.kt.char_code(c) for c in piece]
            else:
                units = tokenize_line(piece, self.kt)
            self.settle()
            before = self.edit_line()
            for u in units:
                self.settle()   # the mode is only true once the line is redrawn
                for chord in self.kt.strokes_for(u, self):
                    used.append(chord)
                    if not self.keystroke(chord):
                        raise RuntimeError(f'key {chord} was not taken (mode {self.mode()})')
            self.settle()       # let the ROM take the last key before we look
            if verify:
                want = before + bytes(units)
                got = self.edit_line()
                if got != want:
                    raise RuntimeError('typed line differs:\n  want %r\n  got  %r' % (
                        self.kt.detokenize(want), self.kt.detokenize(got)))
        return used

    def run_until(self, *addrs, frames=50):
        """Run until an opcode fetch at any of `addrs` (ints or (lo,hi)
        ranges), or `frames` frames.  Stops mid-frame.  Returns the PC or None.
        Frames that complete on the way count for `every` (contact sheets)."""
        self.lib.zx_clear_breaks(self.z)
        for a in addrs:
            lo, hi = (a, a) if isinstance(a, int) else a
            self.lib.zx_add_break(self.z, lo, hi)
        flen = self.frame_len
        end = self.frame + frames
        pc = -1
        try:
            while pc < 0 and self.frame < end:
                left = flen - self.lib.zx_frame_pos(self.z)
                pc = self.lib.zx_run_until_breaks(self.z, left)
                if pc < 0 and self.every:     # reached a frame boundary
                    self._since += 1
                    if self._since >= self.every:
                        self._since = 0
                        self.grab()
        finally:
            self.lib.zx_clear_breaks(self.z)
        return None if pc < 0 else pc

    def settle(self, max_frames=100, pause=False):
        """Run until the ROM editor is idle: back round its key-wait loop
        (WAIT-KEY1, 0x15DE) with no key pending and the line redrawn.  Only then
        are mode() and edit_line() true.  (TV_FLAG bit 3 isn't enough: it is
        cleared at the *start* of the redraw, and FLAGS bit 3 is set only when
        the cursor is drawn, at the end.)  With pause=True, a PAUSE 0 key-wait
        (HALT at 0x1F3D) also counts.  Returns True if idle."""
        start = self.frame
        stops = [0x15DE] + ([0x1F3D] if pause else [])
        while self.frame - start < max_frames:
            pc = self.run_until(*stops, frames=max_frames - (self.frame - start))
            if pc is None:
                return False
            if self.divmmc_mapped():
                continue              # divMMC's own code at that address, not the ROM's
            if pc == 0x1F3D:
                return True
            if not (self.peek(FLAGS) & 0x20) and not (self.peek(TV_FLAG) & 0x08):
                return True
        return False

    def clear_line(self, max_keys=300):
        """Delete whatever is in the edit line (DELETE until it's empty)."""
        self.settle()
        n = 0
        while self.edit_line() and n < max_keys:
            self.keystroke('DELETE')
            self.settle()
            n += 1
        # leave E/G mode too
        if self.mode() == 'E':
            self.keystroke('EXTEND')
        elif self.mode() == 'G':
            self.keystroke('GRAPHICS')
        return n

    def _enter(self, used, verify):
        used.append('ENTER')
        line = self.edit_line()
        self.keystroke('ENTER')
        # A program line goes in and auto-LISTs: wait for the editor.  A direct
        # command (RUN, LOAD "", PRINT ...) may run for ever: give the ROM a few
        # frames to reject it or finish, then hand back.  Use wait_ready().
        program_line = line[:1].isdigit()
        idle = self.settle(max_frames=self.enter_wait if program_line else 10)
        if idle and verify and self.edit_line() and self.edit_line() == line:
            # The ROM kept the line: a syntax error.  It shows a '?' at the spot.
            text = self.kt.detokenize(line)
            shown = ' / '.join(l.strip() for l in self.screen_text().split('\n')[-3:] if l.strip())
            raise ZXSyntaxError(f'the ROM rejected: {text}   (screen: {shown})')

    enter_wait = 250   # frames to let a line go in (and auto-LIST) after ENTER

    def wait_ready(self, max_frames=50 * 120, pause=False):
        """Run until the ROM wants the keyboard: the editor (after a command or
        program ends, or at INPUT), or with pause=True also PAUSE 0.  Returns
        the number of frames it took, or None if it never did."""
        start = self.frame
        ok = self.settle(max_frames=max_frames, pause=pause)
        return (self.frame - start) if ok else None

    def report(self):
        """The ROM's last report, e.g. '0 OK, 0:1', as read off the screen."""
        lines = [l for l in self.screen_text().split('\n') if l.strip()]
        return lines[-1].strip() if lines else ''

    # -- tapes ---------------------------------------------------------------
    def insert_tape(self, tap):
        """Put a TAP (path or bytes) in the tape deck.  LOAD reads it instantly
        through the LD-BYTES trap."""
        data = Path(tap).read_bytes() if not isinstance(tap, (bytes, bytearray)) else bytes(tap)
        self.lib.zx_tape_insert(self.z, data, len(data))

    def load_tap(self, tap, command='LOAD ""'):
        """Insert a tape, type LOAD "" and wait until it's done (or running)."""
        self.insert_tape(tap)
        self.type(command + '\n')
        return self.wait_ready(max_frames=50 * 10)

    def play_tape(self, tap=None):
        """Play the deck's tape (or insert `tap` first) as a signal: each block as the ROM's own SAVE makes it,
        on EAR (port FE bit 6), from where the deck is. For a loader that reads the tape itself: a ROM of your
        own, a game's loader, or the ROM's LOAD with tape_traps(False)."""
        if tap is not None:
            self.insert_tape(tap)
        self.lib.zx_tape_play(self.z, 1)

    def tape_playing(self):
        return bool(self.lib.zx_tape_playing(self.z))

    def stop_tape(self):
        self.lib.zx_tape_play(self.z, 0)

    def record_tape(self, on=True, clear=True):
        """Record MIC (port FE bit 3), as a cassette recorder would, for recorded_tape() to read back."""
        if clear:
            self.lib.zx_mic_clear(self.z)
        self.lib.zx_tape_record(self.z, 1 if on else 0)

    def recorded_tape(self):
        """What was sent to MIC while recording, read back as a TAP: blocks in the ROM's timings (a pilot of at
        least 256 pulses near 2168 T, two sync pulses, then a bit to each pair of pulses)."""
        n = self.lib.zx_mic_len(self.z)
        buf = (ctypes.c_uint64 * max(n, 1))()
        self.lib.zx_mic_get(self.z, buf)
        return decode_pulses([buf[i + 1] - buf[i] for i in range(n - 1)])

    def saved_tape(self, clear=False):
        n = self.lib.zx_tape_out_len(self.z)
        buf = (ctypes.c_uint8 * max(n, 1))()
        self.lib.zx_tape_out_get(self.z, buf)
        if clear:
            self.lib.zx_tape_out_clear(self.z)
        return bytes(buf[:n])

    # -- contention -----------------------------------------------------------
    def floating_bus(self, on=True):
        """Reads from a port nobody answers see what the ULA is fetching (on by
        default, as a real 48K or 128): docs/contention.md says how and when."""
        self.lib.zx_floating_bus(self.z, 1 if on else 0)

    def timex(self, on=True):
        """The Timex video modes on port FF, as the Next, the ZX-Uno and the TS2068 have them. Off by default,
        since no Sinclair machine had them; off, port FF is the floating bus's alone and nothing changes. On, a
        write to port FF sets b2:0: 000 screen 0; 001 screen 1, the display file at 6000h (2000h into bank 5);
        010 hi-colour, an attribute for each pixel byte, from the same place in the second file; 110 hi-res,
        512 x 192, each cell 16 pixels (the pixel byte's 8, then the second file's), in b5:3's ink on its inverse
        paper, both BRIGHT, the border in that paper. b6 stops the frame interrupt. None while a 128 shows its
        shadow screen. Reads of port FF stay the floating bus (the Next's too, until NR 0x08 b2). Pictures are
        then taken from the two-samples-a-pixel frame (image(), shot())."""
        self.lib.zx_timex(self.z, 1 if on else 0)

    def ulaplus(self, on=True):
        """ULAplus, as the Next and the ZX-Uno have it: off by default, since no Sinclair machine had it; off,
        ports BF3B and FF3B are nobody's. On, an OUT to BF3B picks a group (b7:6: 00 the palette, 01 the mode)
        and, for the palette, one of its 64 entries (b5:0); an OUT to FF3B sets that entry (GGGRRRBB) or, in the
        mode group, turns the palette on (b0). While it's on, a cell's ink is entry 16 x (its attribute's b7:6) +
        its ink colour and its paper that + 8 + its paper colour; FLASH and BRIGHT pick the group instead, and the
        border is entry 8 + its colour. The frame then holds 16 + the entry (indices()), and pictures colour it
        with the palette as that frame ended (a change in mid-frame shows only from the next). IN from FF3B reads
        the entry, or in the mode group whether it's on, as on the Next."""
        self.lib.zx_ulaplus(self.z, 1 if on else 0)

    @property
    def ulaplus_on(self):
        return bool(self.lib.zx_ulaplus_on(self.z))

    @property
    def ulaplus_state(self):
        """(on, group, entry): whether the palette is in use, the group BF3B last picked, and its entry."""
        out = (ctypes.c_int * 3)()
        self.lib.zx_ulaplus_state(self.z, out)
        return bool(out[0]), out[1], out[2]

    def ulaplus_palette(self, frame=True):
        """The 64 entries (GGGRRRBB): as the last frame ended (frame=True, what pictures use), or now."""
        out = (ctypes.c_uint8 * 64)()
        self.lib.zx_ulaplus_palette(self.z, out, 1 if frame else 0)
        return list(out)

    @property
    def timex_on(self):
        return bool(self.lib.zx_timex_on(self.z))

    @property
    def timex_port(self):
        """Port FF as last written (0 while the Timex modes are off)."""
        return self.lib.zx_timex_port(self.z)

    def contention(self, on=True):
        """The ULA's contention, as a real 48K or 128 has it: on by default. While
        the ULA reads the screen, the CPU waits to reach contended memory
        (4000-7FFF, and on a 128 the odd banks at C000) and the ULA's port.
        docs/contention.md has the rule and its sources. Off, every T-state is
        the CPU's, as omse-ai was before."""
        self.lib.zx_contention(self.z, 1 if on else 0)

    @property
    def stalled(self):
        """T-states the ULA has held the CPU since power-on."""
        return self.lib.zx_stalled(self.z)

    def snow(self, on=True):
        """The ULA's snow, as a real 48K or 128 has it: on by default. While the
        I register points at contended memory (4000-7FFF, and on a 128 the odd
        banks at C000), some opcode fetches make the ULA read the wrong bytes of
        the screen. Only the picture is wrong, never the memory. docs/snow.md
        has the rule and its sources. Never on a +2A, nor with timex() or
        ulaplus() on."""
        self.lib.zx_snow(self.z, 1 if on else 0)

    @property
    def snowed(self):
        """How many times the picture has been spoiled since power-on. Anything but
        0 means I points at contended memory: a real 48K or 128 snows there, and
        some 128s hang."""
        return self.lib.zx_snowed(self.z)

    # -- divMMC and its SD card ------------------------------------------------
    def fit_divmmc(self, eeprom=None, card=None, writable=False, ram_kb=128, write_protect=True,
                   boot_frames=None, kind='sdhc'):
        """Fit a divMMC, as on a real machine: power off, plug it in, power on.
        eeprom is its 8K EEPROM image (a path or bytes; None: blank, all FF),
        card an SD-card image to put in it first (sd_insert, with writable and
        kind), ram_kb 128 or 512,
        write_protect the EEPROM's jumper (on, as in use: automap needs it).
        Then it boots (esxDOS looks at the card) for boot_frames frames."""
        data = Path(eeprom).read_bytes() if isinstance(eeprom, (str, Path)) else eeprom
        if data is not None and len(data) != 8192:
            raise ValueError(f'a divMMC EEPROM image is 8192 bytes, not {len(data)}')
        if card is not None:
            self.sd_insert(card, writable, kind)
        if self.lib.zx_div_fit(self.z, data, len(data) if data else 0, ram_kb,
                               1 if write_protect else 0) != 0:
            raise ValueError(f'a divMMC has 128 or 512 K of RAM, not {ram_kb}')
        self._keys_down.clear()
        self._apply_keys()
        if boot_frames is None:
            boot_frames = 150 if self.model == 48 else 200
        if boot_frames:
            self.run(boot_frames)

    SD_KINDS = ('sdhc', 'sdsc', 'sdv1', 'mmc')

    def sd_insert(self, path, writable=False, kind='sdhc'):
        """Put an SD-card image (whole 512-byte sectors) in the divMMC's slot.
        Not writable (the default), the card still takes writes, into memory,
        and the file is left as it was. kind: 'sdhc' (block-addressed, the
        default), 'sdsc' (an SD 2.0 card of 2 GB or less: byte-addressed),
        'sdv1' (an SD 1.x card: no CMD8 either) or 'mmc' (a MultiMediaCard:
        only CMD1 initialises it)."""
        if kind not in self.SD_KINDS:
            raise ValueError(f'an SD card is one of {", ".join(self.SD_KINDS)}, not {kind!r}')
        r = self.lib.zx_sd_insert(self.z, str(path).encode(), 1 if writable else 0,
                                  self.SD_KINDS.index(kind))
        if r == -1:
            raise FileNotFoundError(f'{path}: cannot open it' + (' for writing' if writable else ''))
        if r == -2:
            raise ValueError(f'{path}: an SD-card image is whole 512-byte sectors, 512K or more')
        if r == -3:
            raise ValueError(f'{path}: over 2 GB, too big for a {kind} card (an sdhc can be)')

    # -- the floppy disk controller (a +3's, or a +2A's with fit_fdd) ---------------
    _DRIVES = {'a': 0, 'b': 1, 0: 0, 1: 1}

    def fit_fdd(self, drives=1):
        """Fit the µPD765A floppy interface, as a +3 has it (and as the +2A add-on boards give one): drive A
        the +3's 3" drive (one head, 40 tracks), with drives=2 an external B: too (two heads, 80 tracks)."""
        if self.lib.zx_fdc_fit(self.z, drives) != 0:
            raise ValueError("the floppy interface fits a +2A or +3 (model '+2a' or '+3')")

    def fdc_timing(self, on=True):
        """The controller in time, as the chip is (the default: the disk turns, reads wait for sectors, bytes
        come a byte time apart and a slow CPU gets an overrun), or with on=False everything at once."""
        self.lib.zx_fdc_timing(self.z, int(on))

    def insert_disk(self, src=None, drive='a', write_protect=False, blank=(40, 1)):
        """A disk into drive A or B: a DSK or EDSK image (a path, or its bytes), or with src None a blank,
        unformatted disk of blank=(tracks, sides).  Writes stay in memory: disk_bytes() or save_disk()
        has them."""
        k = self._DRIVES[drive.lower() if isinstance(drive, str) else drive]
        if src is None:
            r = self.lib.zx_disk_blank(self.z, k, blank[0], blank[1], int(write_protect))
        else:
            data = bytes(src) if isinstance(src, (bytes, bytearray)) else Path(src).expanduser().read_bytes()
            r = self.lib.zx_disk_insert(self.z, k, data, len(data), int(write_protect))
            if r == -1:
                raise ValueError(f'not a DSK or EDSK image ({len(data)} bytes)')
        if r == -2:
            raise ValueError(f'there is no drive {drive} (fit_fdd(drives=2) adds B:)')

    def eject_disk(self, drive='a'):
        self.lib.zx_disk_eject(self.z, self._DRIVES[drive.lower() if isinstance(drive, str) else drive])

    def write_protect_disk(self, on=True, drive='a'):
        self.lib.zx_disk_wp(self.z, self._DRIVES[drive.lower() if isinstance(drive, str) else drive], int(on))

    def disk_bytes(self, drive='a'):
        """The disk in the drive as it is now, as an EDSK image (None if the drive is empty)."""
        n = self.lib.zx_disk_save_len(self.z, self._DRIVES[drive.lower() if isinstance(drive, str) else drive])
        if n == 0:
            return None
        buf = (ctypes.c_uint8 * n)()
        self.lib.zx_disk_save_get(self.z, buf)
        return bytes(buf)

    def save_disk(self, path, drive='a'):
        data = self.disk_bytes(drive)
        if data is None:
            raise ValueError(f'no disk in drive {drive}')
        Path(path).expanduser().write_bytes(data)
        return path

    def fdc_status(self):
        """The controller's main status register, as IN from 2FFD now would read it."""
        return self.lib.zx_fdc_status(self.z)

    def fdc_in(self):
        """The data register, as IN from 3FFD now would read it."""
        return self.lib.zx_fdc_read(self.z)

    def fdc_out(self, v):
        """The data register, as OUT to 3FFD now would write it."""
        self.lib.zx_fdc_write(self.z, v)

    def fdc_state(self):
        out = (ctypes.c_int * 13)()
        self.lib.zx_fdc_state(self.z, out)
        return {'phase': ('idle', 'command', 'execution', 'result')[out[0]], 'pcn': list(out[1:5]),
                'cyl': list(out[5:7]), 'motor': bool(out[7]), 'ready': [bool(x) for x in out[9:11]],
                'loaded': [bool(x) for x in out[11:13]]}

    def fdc_log(self, clear=False):
        """Every command the controller has run: (T-state it began, command bytes, result bytes, bytes moved
        in the execution phase, T-state it ended)."""
        n = self.lib.zx_fdc_log_len(self.z)
        buf = (ctypes.c_uint8 * (40 * n))()
        if n:
            self.lib.zx_fdc_log_get(self.z, buf)
        out = []
        for k in range(n):
            e = bytes(buf[40 * k:40 * (k + 1)])
            out.append((int.from_bytes(e[0:8], 'little'), e[9:9 + e[8]], e[19:19 + e[18]],
                        int.from_bytes(e[26:30], 'little'), int.from_bytes(e[32:40], 'little')))
        if clear:
            self.lib.zx_fdc_log_clear(self.z)
        return out

    def port_in(self, port):
        """IN from a port, now, as the CPU would do it (side effects and all)."""
        return self.lib.zx_port_in(self.z, port)

    def port_out(self, port, v):
        """OUT to a port, now, as the CPU would do it."""
        self.lib.zx_port_out(self.z, port, v)

    def sd_eject(self):
        self.lib.zx_sd_eject(self.z)

    def sd_timing(self, ncr=1, nac=3, busy=2, init_tries=2):
        """The card's delays, in SPI bytes: before a response (N_CR, 0-8 on a
        real SD card), before a data block (N_AC), busy after a write; and how
        many ACMD41s it takes to leave the idle state."""
        self.lib.zx_sd_timing(self.z, ncr, nac, busy, init_tries)

    def sd_log(self, clear=False):
        """Every command the card has had: (name, argument, R1), where name is
        'CMD17' or 'ACMD41', and R1 is None when the card ignored it (before
        it's awake and in SPI mode)."""
        n = self.lib.zx_sd_log_len(self.z)
        buf = (ctypes.c_uint64 * max(n, 1))()
        self.lib.zx_sd_log_get(self.z, buf)
        if clear:
            self.lib.zx_sd_log_clear(self.z)
        out = []
        for v in buf[:n]:
            r1 = v & 0xFF
            name = ('ACMD' if v >> 47 & 1 else 'CMD') + str(v >> 40 & 0x3F)
            out.append((name, v >> 8 & 0xFFFFFFFF, None if r1 == 0xFF else r1))
        return out

    def divmmc_state(self):
        """The divMMC as it stands: fitted, port E3 (conmem, mapram, bank),
        automap, mapped, what's at 0000 ('eeprom' or a RAM bank) and the bank
        at 2000 and whether each can be written now, the card selects (port E7)
        and the write-protect jumper."""
        v = (ctypes.c_int * 11)()
        self.lib.zx_div_state(self.z, v)
        return {'fitted': bool(v[0]), 'control': v[1], 'conmem': bool(v[1] & 0x80),
                'mapram': bool(v[1] & 0x40), 'bank': v[1] & (v[8] - 1) if v[8] else 0,
                'automap': bool(v[2]), 'mapped': bool(v[3]),
                'lower': 'eeprom' if v[4] < 0 else v[4], 'upper': v[5], 'cs': v[6],
                'write_protect': bool(v[7]), 'banks': v[8],
                'lower_writable': bool(v[3] and v[9]), 'upper_writable': bool(v[3] and v[10])}

    def divmmc_mapped(self):
        """True while divMMC memory is at 0000-3FFF, so an address there is
        divMMC's code, not the ROM's (a breakpoint can't tell them apart)."""
        v = (ctypes.c_int * 11)()
        self.lib.zx_div_state(self.z, v)
        return bool(v[3])

    def divmmc_eeprom(self):
        return bytes((ctypes.c_uint8 * 8192).from_address(self.lib.zx_div_eeprom(self.z)))

    def divmmc_ram(self, bank):
        a = self.lib.zx_div_ram(self.z, bank)
        if not a:
            raise ValueError('no divMMC fitted')
        return bytes((ctypes.c_uint8 * 8192).from_address(a))

    def dot(self, command, max_frames=1000):
        """Type an esxDOS dot command (`.ls`, `.tapein game.tap`) and wait for it
        to finish: type() it, then wait_ready(). Returns the frames it took, or
        None if it hadn't finished after max_frames."""
        start = self.frame
        self.type(command if command.endswith('\n') else command + '\n')
        return None if self.wait_ready(max_frames=max_frames) is None else self.frame - start

    def spi_gap(self, clocks=16):
        """The Spectrum Next's SPI rule (found by Tally on a real Next): a
        transfer takes `clocks` of the CPU's own clock (16 on the Next), and an
        access to port EB that comes sooner starts nothing and reads the same
        byte as the access before it. 0 (the default) is a classic divMMC, where every
        access starts a transfer at once. `spi_early` counts the early ones."""
        self.lib.zx_spi_gap(self.z, clocks)

    @property
    def spi_early(self):
        return self.lib.zx_spi_early(self.z)

    def nmi(self):
        """The divMMC's NMI button (esxDOS's file browser), or any NMI: one pulse."""
        self.lib.zx_nmi(self.z)

    def tape_traps(self, on=True):
        """omse-ai's tape deck serves LOAD and SAVE by trapping LD-BYTES and
        SA-BYTES. Off, they run as on a real machine, so esxDOS's tape
        emulation (.tapein, .tapeout) sees them."""
        self.lib.zx_tape_traps(self.z, 1 if on else 0)

    # -- sound ---------------------------------------------------------------
    def record_ay(self, on=True):
        """(128) Start recording the AY: clears its register-write log and
        collects samples for a WAV until record_ay(False).  zxay.py reads both."""
        if on:
            self.lib.zx_ay_log_clear(self.z)
            self.lib.zx_ay_samples_clear(self.z)
        self.lib.zx_ay_record(self.z, 1 if on else 0)

    def record_audio(self, on=True):
        self.lib.zx_log_audio(self.z, 1 if on else 0)
        if on:
            self.lib.zx_audio_clear(self.z)
            self._audio_t0 = self.lib.zx_tstates(self.z)
            self._audio_level0 = self.lib.zx_ear(self.z)

    def beeper_notes(self, gap_s=0.03, tol=0.04, min_edges=6):
        """The beeper recording as notes: [(start_s, duration_s, Hz)].  Splits
        the edge train wherever it goes quiet (gap_s) or the half-period moves
        by more than tol (BEEPs run into each other with no gap)."""
        n = self.lib.zx_audio_len(self.z)
        buf = (ctypes.c_uint64 * max(n, 1))()
        self.lib.zx_audio_get(self.z, buf)
        edges = list(buf[:n])
        CLOCK = self.clock
        notes, cur = [], []
        for i in range(1, len(edges)):
            h = edges[i] - edges[i - 1]
            if h > gap_s * CLOCK:
                notes.append(cur)
                cur = []
                continue
            if cur:
                ref = sorted(x for _, x in cur[-8:])[len(cur[-8:]) // 2]
                if abs(h - ref) > tol * ref:
                    notes.append(cur)
                    cur = []
            cur.append((edges[i - 1], h))
        notes.append(cur)
        out = []
        for note in notes:
            if len(note) < min_edges:
                continue
            hs = sorted(h for _, h in note)
            half = hs[len(hs) // 2]
            t0, t1 = note[0][0], note[-1][0] + note[-1][1]
            out.append(((t0 - self._audio_t0) / CLOCK, (t1 - t0) / CLOCK, CLOCK / (2 * half)))
        return out

    def write_wav(self, path, rate=44100, *, raw=False, hold_ms=250, release_ms=250, attack_ms=2):
        """Beeper output as a mono WAV, with causal bias restoration.

        raw=True bypasses conditioning: box-filtered +/-12000 samples.
        No backwards end fade or extra samples; an active cut can click.
        """
        import wave
        if not hasattr(self, '_audio_level0'):
            raise RuntimeError('write_wav: nothing recorded; call record_audio() before running')
        import array
        from zxaudio import BiasController, pcm16
        controller = BiasController(rate, pole=0.995, initial=1 if self._audio_level0 else -1,
                                    hold_ms=hold_ms, release_ms=release_ms, attack_ms=attack_ms)
        n = self.lib.zx_audio_len(self.z)
        buf = (ctypes.c_uint64 * max(n, 1))()
        self.lib.zx_audio_get(self.z, buf)
        edges = list(buf[:n])
        CLOCK = self.clock
        t0 = self._audio_t0
        t1 = self.lib.zx_tstates(self.z)
        nsamp = int((t1 - t0) * rate / CLOCK)
        level = self._audio_level0
        out = array.array('h', [0] * nsamp)
        ei = 0
        # box-filter each sample period for a little anti-aliasing
        step = CLOCK / rate
        for i in range(nsamp):
            a, b = t0 + i * step, t0 + (i + 1) * step
            acc, t = 0.0, a
            activity = False
            while ei < len(edges) and edges[ei] < b:
                activity = True
                if edges[ei] > t:
                    acc += (edges[ei] - t) * (1 if level else -1)
                    t = edges[ei]
                level ^= 1
                ei += 1
            acc += (b - t) * (1 if level else -1)
            x = acc / step
            y = controller.step(x, activity=activity)
            out[i] = pcm16(12000 * (x if raw else y), limit=32000)
        if sys.byteorder != 'little':
            out.byteswap()
        with wave.open(str(path), 'wb') as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(out.tobytes())
        return path, n


def write_gif(images, path, fps=25, scale=1):
    """Frames -> an animated GIF on the Spectrum's own 16 colours (Pillow keeps
    only the changed rectangle per frame, so these stay small)."""
    Image, _, _ = pil()
    pal = Image.new('P', (1, 1))
    pal.putpalette([c for rgb in PALETTE for c in rgb] + [0] * (768 - 48))
    frames = []
    for im in images:
        if scale != 1:
            im = im.resize((im.width * scale, im.height * scale), Image.NEAREST)
        frames.append(im.quantize(palette=pal, dither=Image.Dither.NONE))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    frames[0].save(path, save_all=True, append_images=frames[1:], loop=0,
                   duration=round(1000 / fps), optimize=False, disposal=1)
    return path


_FONTS = ['/System/Library/Fonts/Menlo.ttc', '/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf',
          '/usr/share/fonts/TTF/DejaVuSansMono.ttf', 'C:/Windows/Fonts/consola.ttf', 'DejaVuSansMono.ttf']


def label_font(size):
    """A monospaced font for labels: the first that exists, else Pillow's own."""
    _, _, ImageFont = pil()
    for f in _FONTS:
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size)
    except TypeError:                 # Pillow before 10.1
        return ImageFont.load_default()


def contact_sheet(frames, path, cols=4, scale=1, title=None, preview=960):
    """Grid of (label, image) with labels under each; writes PNG and a
    `_960.jpg` preview.  Returns the preview path."""
    Image, ImageDraw, _ = pil()
    if not frames:
        raise ValueError('no frames to put on a sheet')
    w0, h0 = frames[0][1].size
    w, h = w0 * scale, h0 * scale
    pad, lab = 8, 18
    top = 26 if title else 0
    rows = (len(frames) + cols - 1) // cols
    sheet = Image.new('RGB', (pad + cols * (w + pad), top + pad + rows * (h + lab + pad)), (40, 38, 36))
    d = ImageDraw.Draw(sheet)
    font, tfont = label_font(13), label_font(16)
    if title:
        d.text((pad, 5), title, fill=(235, 225, 205), font=tfont)
    for i, (label, im) in enumerate(frames):
        r, c = divmod(i, cols)
        x, y = pad + c * (w + pad), top + pad + r * (h + lab + pad)
        if scale != 1:
            im = im.resize((w, h), Image.NEAREST)
        sheet.paste(im, (x, y))
        d.text((x + 2, y + h + 2), label, fill=(210, 200, 180), font=font)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path.with_suffix('.png'))
    prev = path.with_name(path.stem + f'_{preview}.jpg')
    ratio = preview / sheet.width
    small = sheet if ratio >= 1 else sheet.resize((preview, round(sheet.height * ratio)), Image.LANCZOS)
    small.save(prev, quality=88)
    return prev


if __name__ == '__main__':
    sys.path.insert(0, str(HERE))
    from zxscript import main
    sys.exit(main(sys.argv[1:]))
