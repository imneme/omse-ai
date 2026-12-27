"""app.py: a Spectrum in a window, at its real speed, with a second door. ../omse starts it, and docs/window.md is about it.

The person at the window has the keyboard, the picture and the sound. Whoever they're working with can come in at the
other door, a socket on this machine, with ../door.py and the Speccy class's own calls, and be on the same Spectrum at
the same moment. Nothing here changes the machine: Live runs it a frame at a time through the `every` hook, so whoever
calls for a frame, the window shows it, sounds it and takes the keys.
"""
import argparse
import array
import base64
import ctypes
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from collections import deque
from pathlib import Path

HERE = Path(__file__).resolve().parent
OMSE = HERE.parent
sys.path[:0] = [p for p in (str(OMSE), str(OMSE / 'tools')) if p not in sys.path]
from speccy import MissingTool, PALETTE, ROMError, Speccy, rom_bytes       # noqa: E402
from window import sdl                                     # noqa: E402
from window.keys import Keyboard                           # noqa: E402
from window.picture import KeyboardPicture, key_at         # noqa: E402

PORT = 4882
AWAY = 4884                                                # where an invited machine finds this one's door
RATE = 44100
W, H, STRIP = 352, 288, 16                                 # the picture, and the lines under it: who's here, and what's up
LAST = Path(os.environ.get('OMSE_LAST', Path.home() / '.omse' / 'last.sna'))     # where you were, when you quit
LATENCY = 0.045                                            # seconds of sound kept ahead
MAC = sys.platform == 'darwin'
CMD = 'Cmd' if MAC else 'Win'


class Closed(Exception):
    """The window's been closed."""


class Sound:
    """The beeper's edges and the AY's samples, made into sound a frame at a time."""

    rate, channels = RATE, 1

    def __init__(self, sd, on=True):
        self.sd, self.dev, self.muted = sd, 0, False
        if on:
            want = sdl.Spec(freq=self.rate, format=0x8010 if sys.byteorder == 'little' else 0x9010, channels=self.channels, samples=512)
            self.dev = sd.SDL_OpenAudioDevice(None, 0, ctypes.byref(want), None, 0)
            if self.dev:
                sd.SDL_PauseAudioDevice(self.dev, 0)
        self.x = self.y = 0.0                              # the filter that takes the standing level away
        self.level, self.t, self.rest = 0, None, 0.0
        self.heard = deque()                               # (T-state, level after): the last half minute, for heard()

    def frame(self, zx):
        """The samples for what has just run."""
        lib, z = zx.lib, zx.z
        now = lib.zx_tstates(z)
        n = lib.zx_audio_len(z)
        edges = (ctypes.c_uint64 * max(n, 1))()
        lib.zx_audio_get(z, edges)
        lib.zx_audio_clear(z)
        if self.t is None:
            self.t = now
            return b''
        ay = None
        if zx.model != 48:
            m = lib.zx_ay_samples_len(z)
            ay = (ctypes.c_float * max(m, 1))()
            lib.zx_ay_samples_get(z, ay)
            lib.zx_ay_samples_clear(z)
            count = m
        else:
            exact = (now - self.t) * RATE / zx.clock + self.rest
            count = int(exact)
            self.rest = exact - count
        out = array.array('h', bytes(2 * count))
        if count:
            step, t, k, level, x0, y = (now - self.t) / count, float(self.t), 0, self.level, self.x, self.y
            for i in range(count):
                end = self.t + (i + 1) * step
                if k < n and edges[k] < end:               # the share of this sample that the speaker was up
                    up = 0.0
                    while k < n and edges[k] < end:
                        up += (edges[k] - t) * level
                        t = float(edges[k])
                        level ^= 1
                        self.heard.append((edges[k], level))
                        k += 1
                    x = (up + (end - t) * level) / step
                else:
                    x = level
                t = end
                if ay is not None:
                    x = x * 0.6 + ay[i]
                y = 0.995 * y + x - x0
                x0 = x
                out[i] = max(-32000, min(32000, int(y * 11000)))
            self.level, self.x, self.y = level, x0, y
        self.t = now
        while self.heard and self.heard[0][0] < now - 30 * zx.clock:
            self.heard.popleft()
        return out.tobytes()

    def play(self, data):
        if self.dev and data:
            data = bytes(len(data)) if self.muted else data
            self.sd.SDL_QueueAudio(self.dev, data, len(data))

    def ahead(self):
        return self.sd.SDL_GetQueuedAudioSize(self.dev) / 2 / self.channels / self.rate


class Live(Speccy):
    """omse-ai's Speccy, live. Everything in it that lets time pass goes through `every`, which calls grab() after each
    frame to collect pictures. Here grab() shows the frame, plays it and waits for the clock, so every call runs in
    front of whoever is watching: type() can be seen typing."""
    window, size, sound, buttons = None, (W, H), Sound, {}

    def picture(self, win):
        return win.colours(bytes(self._fb))

    def press_reset(self):
        self.lib.zx_reset(self.z)

    def __init__(self, *a, **kw):
        self.person = set()                                # the keys the person at the window is holding
        super().__init__(*a, **kw)

    def go_live(self, window):
        self.window, self.every, self._since = window, 1, 0
        self.lib.zx_log_audio(self.z, 1)
        self.lib.zx_audio_clear(self.z)
        if self.model != 48:
            self.lib.zx_ay_record(self.z, 1)

    def grab(self, label=None):
        if self.window:
            self.window.after_frame()

    def _apply_keys(self):                                 # both keyboards at once
        mine, self._keys_down = self._keys_down, self._keys_down | self.person
        super()._apply_keys()
        self._keys_down = mine


class NextSound(Sound):
    """The Next mixes and resamples its own: 16-bit stereo, a frame at a time."""
    rate, channels = 48000, 2

    def frame(self, zx):
        lib, z = zx.lib, zx.z
        lib.zxn_audio_rate(z, self.rate)
        n = lib.zxn_audio_out_len(z)
        buf = (ctypes.c_int16 * max(n, 1))()
        n = lib.zxn_audio_out_mode(z, buf, n, 0)
        return bytes(memoryview(buf).cast('B')[:4 * n])


def next_files(card):
    """The card's own machines/next, in a temporary folder (which goes when what's returned does), or None if it has none."""
    from mkfat import FatError, Volume
    try:
        vol = Volume(card)
    except (OSError, FatError) as e:
        sys.exit(f'{card}: {e}')
    try:
        files = vol.listing(vol.lookup('machines/next'))
    except FatError:
        return None
    tmp = tempfile.TemporaryDirectory(prefix='next-roms-')
    for e in files:
        name = e.display
        if not e.is_dir and '/' not in name and name not in ('.', '..'):     # (a name off a card is only a name)
            (Path(tmp.name) / name).write_bytes(vol.read_file(e))
    return tmp if any(f.name.lower() == 'menu.def' for f in Path(tmp.name).iterdir()) else None


class LiveNext:
    """omse-ai's Spectrum Next, as the window and the other door want a machine."""
    window, size, sound, model, snowed, fps = None, (704, 288), NextSound, 'next', 0, 50.0
    # The buttons on its side. On its own keyboard, NMI held turns a digit into that function key: F1 a hard reset, F4 a
    # soft one, F9 NMI, F10 DRIVE (the manual's p. 21; zxnext_top_issue4.vhd). Here Cmd is held instead. F9 and F10 do
    # too, as on a PS/2 keyboard, but F1 and F4 stay the window's: a habit shouldn't cost anybody their work.
    buttons = {ord('1'): 'hard reset', 0x4000003F: 'hard reset', ord('4'): 'reset', ord('9'): 'NMI', ord('0'): 'DRIVE', 0x40000042: 'NMI', 0x40000043: 'DRIVE'}

    def press_button(self, name):
        """Press it, and say what to tell the person: NMI and DRIVE do nothing unless they're switched on (NR 0x06 bits
        3 and 4), and NextZXOS switches DRIVE off as it starts, since it's for esxDOS."""
        if 'reset' in name:
            self.n.reset(hard=name == 'hard reset')
            return name
        which, bit = {'NMI': ('m1', 0x08), 'DRIVE': ('drive', 0x10)}[name]
        self.n.button(which)
        return name if self.n.nr_peek(6) & bit else f'{name}: nothing here is using it'

    def __init__(self, card=None, hz=None, roms=None):
        from next import Next
        from zxkeys import KeyTables
        # Its ROMs and settings: the card's own, as on a real one, so the two can't disagree. Another folder only if
        # somebody says so, or if the card has none.
        own = None
        if not roms and card:
            own = next_files(card)
        self.roms_from = roms or ('the card' if own else os.environ.get('OMSE_AI_NEXT_ROMS'))
        if not self.roms_from:
            sys.exit(f"{card or 'With no --card, it'} has no machines/next folder, which is where a Next's ROMs are. Use a card with the\n"
                     "Next's distribution on it, or --next-roms and the name of such a folder.")
        self.n = Next(boot='fast', hz=hz, roms=own.name if own else self.roms_from)
        if own:
            own.cleanup()                                  # (they're in the machine now)
        self.lib, self.z, self.kt = self.n.lib, self.n.z, KeyTables(rom_bytes('48'))
        if card and self.n.sd_insert(card):                # (kept in memory: the file itself is never written)
            sys.exit(f'{card}: not an SD card image it can read')
        self.fps = 60.0 if hz == 60 else 50.0
        self.person, self._keys_down, self.frame = set(), set(), 0
        self.buf = ctypes.create_string_buffer(4 * 704 * 288)

    regs = property(lambda self: self.n.regs)
    read = property(lambda self: self.n.read)
    peek = property(lambda self: self.n.peek)
    pc = property(lambda self: self.n.regs()['pc'])
    seconds = property(lambda self: self.frame / self.fps)

    def go_live(self, window):
        self.window = window

    def run(self, frames=1):
        for _ in range(int(frames)):
            self.n.run_frames(1)
            self.frame += 1
            if self.window:
                self.window.after_frame()

    def picture(self, win):
        self.lib.zxn_argb(self.z, self.buf)
        return self.buf.raw

    def press_reset(self):
        self.n.reset()

    def _apply_keys(self):
        rows = [0] * 8                                     # (a set bit is a key down, not up as on the 48K's port)
        for name in self._keys_down | self.person:
            r, bit = self.kt.MATRIX[name]
            rows[r] |= 1 << bit
        self.n.set_keys(rows)

    def press(self, *names):
        self._keys_down |= {self.kt.keyname(n) for n in names}
        self._apply_keys()

    def release(self, *names):
        self._keys_down = self._keys_down - {self.kt.keyname(n) for n in names} if names else set()
        self._apply_keys()

    def hold(self, keys, frames=5):
        names = self.kt.chord(keys)
        self.press(*names)
        self.run(frames)
        self.release(*names)

    def tap(self, keys, frames=4, after=4):
        self.hold(keys, frames)
        self.run(after)


class Window:
    def __init__(self, zx, title, scale=3, sound=True, door=None):
        self.zx, self.door = zx, door
        self.sd = sd = sdl.load()
        if sd.SDL_Init(0x20 | (0x10 if sound else 0)) and sd.SDL_Init(0x20):
            sys.exit('SDL: ' + sd.SDL_GetError().decode())
        sd.SDL_SetHint(b'SDL_RENDER_SCALE_QUALITY', b'0')
        self.w, self.h = zx.size                           # the Next's pixels are half as wide
        self.win = sd.SDL_CreateWindow(title.encode(), 0x2FFF0000, 0x2FFF0000, W * scale, (H + STRIP) * scale, 0x20 | 0x2000)
        self.ren = sd.SDL_CreateRenderer(self.win, -1, 0) if self.win else None
        if not self.ren:
            sys.exit('SDL: ' + sd.SDL_GetError().decode())
        sd.SDL_RenderSetLogicalSize(self.ren, 2 * W, 2 * (H + STRIP))
        self.tex = sd.SDL_CreateTexture(self.ren, 0x16362004, 1, self.w, self.h)    # ARGB8888, streaming
        self.under = sd.SDL_CreateTexture(self.ren, 0x16362004, 1, W, STRIP)
        self.page = sd.SDL_CreateTexture(self.ren, 0x16362004, 1, W, H)
        self.at = sdl.Rect(0, 0, 2 * W, 2 * H), sdl.Rect(0, 2 * H, 2 * W, 2 * STRIP)
        self.sound = zx.sound(sd, sound)
        self.keys, self.event = Keyboard(), sdl.Event()
        self.paused, self.looking, self.closed, self.about = False, None, False, False
        self.said, self.said_until = '', 0.0
        self.touched, self.creaks, self.here = None, 0, True   # when the person last pressed a key, how many times, and
                                                           # whether the keyboard's theirs (the window's in front)
        self.tunnel, self.picture = None, None             # (and the picture of the keyboard, when it's open)
        self.id = sd.SDL_GetWindowID(self.win)
        self.snowed, self.snow_until = 0, 0.0
        self.due = time.perf_counter()
        self.set_palette()
        rom = rom_bytes('48')
        self.font = [rom[0x3D00 + 8 * k:0x3D08 + 8 * k] for k in range(96)]
        sd.SDL_StartTextInput()                            # (what a key typed, by the person's own layout)
        zx.go_live(self)

    def set_palette(self):
        rgb = [tuple(c) for c in PALETTE[:16]] + [(0, 0, 0)] * 240
        self.tables = [bytes(c[k] for c in rgb) for k in (2, 1, 0)]

    # -- the picture --------------------------------------------------------
    def strip(self):
        """The two rows under the picture: who's at the other door on the left, the machine's own news on the right."""
        left, news = '', ''
        if self.door and self.door.knocking():
            who = ' and '.join(self.door.knocking())
            left = f"{who} {'are' if ' and ' in who else 'is'} at the door: {CMD + '+D' if MAC else 'F4'} lets them in"
        elif time.perf_counter() < self.said_until:
            left = self.said
        elif self.door is None:
            left = ''
        elif not self.door.open:
            left = 'the other door is shut'
        elif self.door.names():
            who = ' and '.join(self.door.names())
            down = ' '.join(sorted(self.zx._keys_down, key=lambda k: (k not in ('CS', 'SS'), k)))
            left = f'{who}: {down}' if down else f'{who} is here'
        if self.looking:
            left = left if time.perf_counter() < self.said_until else 'look!' + ('' if self.door and self.door.names() else ' (nobody there yet)')
        if self.zx.snowed != self.snowed:                  # (a real 48K or 128 would show it, and some 128s would hang)
            self.snowed, self.snow_until = self.zx.snowed, time.perf_counter() + 5
        if time.perf_counter() < self.snow_until:
            news = 'snow'
        if self.paused:
            news = 'paused'
        room = W // 8 - len(news) - 2
        rows = [bytearray(W) for _ in range(STRIP)]
        for s, x0, ink in ((left[:room], 4, 7), (news, W - 8 * len(news) - 4, 6)):
            for i, ch in enumerate(s):
                g = self.font[ord(ch) - 32] if 32 <= ord(ch) < 127 else self.font[31]
                for y in range(8):
                    for b in range(8):
                        if g[y] & 0x80 >> b:
                            rows[4 + y][x0 + 8 * i + b] = ink
        return b''.join(rows)

    def written(self, text):
        """A page of text in the Spectrum's own letters, over the whole picture: white on blue"""
        rows = [bytearray([1]) * W for _ in range(H)]
        for r, line in enumerate(text.split('\n')[:H // 8 - 2]):
            for c, ch in enumerate(line[:W // 8 - 2]):
                g = self.font[ord(ch) - 32] if 32 <= ord(ch) < 127 else self.font[31]
                for y in range(8):
                    for b in range(8):
                        if g[y] & 0x80 >> b:
                            rows[8 * (r + 1) + y][8 * (c + 1) + b] = 7
        return b''.join(rows)

    def colours(self, px):
        out = bytearray(b'\xff') * (4 * len(px))
        for k, table in enumerate(self.tables):
            out[k::4] = px.translate(table)
        return bytes(out)

    def draw(self):
        self.shown, strip = self.zx.picture(self), self.colours(self.strip())
        sd = self.sd
        sd.SDL_UpdateTexture(self.tex, None, self.shown, self.w * 4)
        sd.SDL_UpdateTexture(self.under, None, strip, W * 4)
        sd.SDL_RenderClear(self.ren)
        if self.about:
            sd.SDL_UpdateTexture(self.page, None, self.colours(self.written(about())), W * 4)
        sd.SDL_RenderCopy(self.ren, self.page if self.about else self.tex, None, ctypes.byref(self.at[0]))
        sd.SDL_RenderCopy(self.ren, self.under, None, ctypes.byref(self.at[1]))
        sd.SDL_RenderPresent(self.ren)
        if self.picture:
            self.picture.draw(self.zx.person, self.zx._keys_down)

    # -- the person ---------------------------------------------------------
    def events(self):
        while self.sd.SDL_PollEvent(self.event.raw):
            e = self.event
            if e.type == sdl.QUIT:
                self.closed = True
            elif e.type == sdl.WINDOWEVENT and e.window_event == sdl.FOCUS_LOST:
                self.keys.let_go()
                self.here = False
            elif e.type == sdl.WINDOWEVENT and e.window_event == sdl.FOCUS_GAINED:
                self.here = True
            elif e.type == sdl.WINDOWEVENT and e.window_event == sdl.CLOSE:
                if self.picture and e.window == self.picture.id:
                    self.show_keyboard(False)
                else:
                    self.closed = True
            elif e.type == sdl.WINDOWEVENT and e.window_event == sdl.EXPOSED and self.picture:
                self.picture.stale = True
            elif e.type == sdl.BUTTONDOWN and self.picture and e.window == self.picture.id:
                key = key_at(e.x, e.y)
                if key:
                    self.touched, self.creaks = time.perf_counter(), self.creaks + 1
                    self.keys.click(key)
            elif e.type == sdl.BUTTONUP:
                self.keys.up('click')
            elif e.type == sdl.KEYDOWN and not e.repeat:
                self.touched, self.creaks = time.perf_counter(), self.creaks + 1
                if self.about:                             # any key goes back
                    self.about = False
                elif e.mod & sdl.KMOD_GUI or 0x4000003A <= e.sym <= 0x40000045:
                    self.command(e.sym, bool(e.mod & sdl.KMOD_SHIFT))
                else:
                    self.keys.down(e.sym, e.mod, self.zx.frame)
            elif e.type == sdl.TEXTINPUT:
                self.keys.text(e.text)
            elif e.type == sdl.KEYUP:
                self.keys.up(e.sym)
            elif e.type == sdl.DROPFILE and e.file_ptr:
                path = ctypes.string_at(e.file_ptr).decode()
                self.sd.SDL_free(e.file_ptr)
                self.dropped = path
        person = self.keys.names(self.zx.frame, typing=self.zx.pc < 0x4000)
        if person != self.zx.person:
            self.zx.person = person
            self.zx._apply_keys()

    dropped = None

    def command(self, sym, shift=False):
        """Cmd and a letter (or a function key): the window's own."""
        c = {0x4000003A: 'l', 0x4000003B: 'p', 0x4000003C: 'm', 0x4000003D: 'd', 0x4000003E: 'r', 0x40000040: 'i', 0x40000041: 'k'}.get(sym) or (chr(sym) if sym < 128 else '')
        button = self.zx.buttons.get(sym)                  # the machine's own come first: a Next has some on its side
        if button:
            self.pause(False)
            self.say(self.zx.press_button(button), 2.5)
        elif c == 'l':
            self.look()
        elif c == 'p':
            self.pause(not self.paused)
        elif c == 'm':
            self.sound.muted = not self.sound.muted
            self.say('sound off' if self.sound.muted else 'sound on', 1.5)
        elif c == 'd' and self.door:
            if self.door.knocking():
                self.door.turn_away(self) if shift else self.door.let_in(self)
            else:
                self.door.toggle()
        elif c == 'k':
            self.show_keyboard(not self.picture)
        elif c == 'i':
            self.keys.let_go()
            self.about = True
        elif c == 'r':
            self.zx.press_reset()
            self.pause(False)

    def show_keyboard(self, on):
        """The picture of the keyboard, in a window beside this one."""
        if on and not self.picture:
            try:
                self.picture = KeyboardPicture(self.sd, sdl.Rect)
            except (OSError, ImportError) as e:
                return self.say(str(e))
            self.sd.SDL_RaiseWindow(self.win)
        elif self.picture and not on:
            self.picture.close()
            self.picture = None

    def look(self):
        """Look! The machine stops where it is, and whoever's at the other door is told."""
        if self.looking:
            return self.pause(False)
        self.pause(True)
        self.looking = {'frame': self.zx.frame, 'seconds': round(self.zx.seconds, 2), 'pc': self.zx.pc}

    def person(self):
        """What the other door may know of the person: not what they do elsewhere, only whether they're here."""
        ago = None if self.touched is None else round(time.perf_counter() - self.touched, 1)
        return {'last_key': ago, 'in_front': self.here, 'holding': sorted(self.zx.person)}

    def pause(self, on):
        self.paused = on
        if not on:
            self.looking = None

    def say(self, words, seconds=10.0):
        self.said, self.said_until = words, time.perf_counter() + seconds

    # -- time ---------------------------------------------------------------
    def after_frame(self):
        self.sound.play(self.sound.frame(self.zx))
        self.draw()
        self.events()
        if self.closed:
            raise Closed
        if self.sound.dev:                                 # the sound is the clock: a frame when there's room for one
            while self.sound.ahead() > LATENCY and not self.closed:
                self.sd.SDL_Delay(1)
        else:
            self.due = max(self.due + 1 / self.zx.fps, time.perf_counter() - 0.1)
            while time.perf_counter() < self.due:
                self.sd.SDL_Delay(1)

    def loop(self):
        while not self.closed:
            if self.door:
                self.door.poll(self)
            if self.tunnel and self.tunnel.poll() is not None:
                self.tunnel = None
                self.say("the way in from outside has closed")
                print('The way in from outside has closed (ssh stopped).', flush=True)
            if self.dropped:
                path, self.dropped = self.dropped, None
                open_file(self.zx, path, self)
            if self.paused or self.about:
                self.draw()
                self.events()
                self.sd.SDL_Delay(15)
            else:
                self.zx.run(1)


# -- the other door ----------------------------------------------------------------
# What may be asked, and nothing else. No call takes a path: files cross as bytes, so whoever comes in can't read or
# write as the person who's running this.
PLAIN = {'press', 'release', 'tap', 'hold', 'keystroke', 'type', 'clear_line', 'mode', 'edit_line', 'joystick',
         'run', 'run_seconds', 'run_until', 'settle', 'wait_ready', 'peek', 'peek16', 'poke', 'read', 'write', 'regs', 'port_in',
         'screen_text', 'printed', 'report', 'stop_tape', 'saved_tape', 'snow', 'contention', 'floating_bus',
         'pc', 'frame', 'seconds', 'border', 'snowed', 'stalled', 'model', 'tape_playing'}
LIMITS = {'run': 3000, 'run_seconds': 60}
OWN = ['look', 'creak', 'person', 'say', 'pause', 'resume', 'rgb']                 # on any machine
OWN_48 = ['heard', 'insert_tape', 'load_tap', 'play_tape', 'load_sna', 'save_sna']    # (and a 128)
OWN_NEXT = ['button']


def offers(zx):
    return sorted(c for c in PLAIN if hasattr(zx, c)) + OWN + (OWN_NEXT if zx.model == 'next' else OWN_48)


def pack(v):
    if isinstance(v, (bytes, bytearray)):
        return {'$b': base64.b64encode(bytes(v)).decode()}
    if isinstance(v, (list, tuple)):
        return [pack(x) for x in v]
    if isinstance(v, dict):
        return {k: pack(x) for k, x in v.items()}
    return v


def unpack(v):
    if isinstance(v, dict):
        return base64.b64decode(v['$b']) if set(v) == {'$b'} else {k: unpack(x) for k, x in v.items()}
    return [unpack(x) for x in v] if isinstance(v, list) else v


class Door:
    """The other door: a socket on this machine, one line of JSON each way for each call.

    Whoever comes says hello first, with a name, and that's a knock: they wait until the person lets them in. Being let in
    gives them a key, so they needn't knock again while this window's open. Anybody who starts with something else is
    shown out at once, because a web page can make a browser say anything to this port, except hello first.
    """
    LETTER = 1 << 16                                       # as much as anybody may say before they're in

    def __init__(self, port, anybody=False):
        self.port, self.anybody, self.open, self.callers, self.keys = port, anybody, True, [], set()
        s = socket.socket()
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(('127.0.0.1', port))
        s.listen(4)
        s.setblocking(False)
        self.sock = s

    def names(self):
        return [c['name'] for c in self.callers if c['at'] == 'in' and c['name']]

    def knocking(self):
        return [c['name'] or 'somebody' for c in self.callers if c['at'] == 'the door']

    def let_in(self, win):
        for c in [c for c in self.callers if c['at'] == 'the door']:
            self.welcome(win, c)

    def turn_away(self, win):
        for c in [c for c in self.callers if c['at'] == 'the door']:
            self.answer(win, c, {'error': 'not just now'})
            self.leave(win, c)

    def welcome(self, win, c, key=None):
        c['at'] = 'in'
        if not key:
            key = secrets.token_hex(16)
            self.keys.add(key)
        self.answer(win, c, {'ok': {'model': win.zx.model, 'frame': win.zx.frame, 'paused': win.paused,
                                    'person': win.person(), 'offers': offers(win.zx), 'key': key}})

    def toggle(self):
        """Shut it, on everybody, or open it."""
        self.open = not self.open
        if not self.open:
            for c in self.callers:
                c['sock'].close()
            self.callers, self.keys = [], set()

    def poll(self, win):
        try:
            while True:
                s, _ = self.sock.accept()
                s.setblocking(False)
                if self.open:
                    self.callers.append({'sock': s, 'buf': b'', 'name': '', 'at': None, 'waiting': None})
                else:
                    s.close()
        except BlockingIOError:
            pass
        for c in list(self.callers):
            try:
                while True:
                    got = c['sock'].recv(1 << 20)
                    if not got:
                        raise ConnectionError
                    c['buf'] += got
                    if c['at'] != 'in' and len(c['buf']) > self.LETTER:
                        raise ConnectionError
            except BlockingIOError:
                pass
            except OSError:
                self.leave(win, c)
                continue
            if c['waiting'] == 'look' and win.looking:
                self.answer(win, c, {'ok': win.looking})
                c['waiting'] = None
            elif isinstance(c['waiting'], int) and c['waiting'] != win.creaks:
                self.answer(win, c, {'ok': win.person()})
                c['waiting'] = None
            while b'\n' in c['buf'] and c['waiting'] is None and c['at'] != 'the door' and c in self.callers:
                line, c['buf'] = c['buf'].split(b'\n', 1)
                self.request(win, c, line)

    def leave(self, win, c):
        c['sock'].close()
        if c in self.callers:
            self.callers.remove(c)
        if c['at'] == 'in' and not self.names():           # nobody's left holding a key down
            win.zx.release()

    def answer(self, win, c, reply):
        try:
            c['sock'].setblocking(True)
            c['sock'].sendall(json.dumps(pack(reply)).encode() + b'\n')
            c['sock'].setblocking(False)
        except OSError:
            self.leave(win, c)

    def request(self, win, c, line):
        try:
            q = json.loads(line)
            call, args, kw = str(q['call']), unpack(q.get('args', [])), unpack(q.get('kw', {}))
            if call == 'hello':
                c['name'] = ''.join(ch for ch in str(args[0]) if 32 <= ord(ch) < 127)[:16]
                key = kw.get('key')
                if self.anybody or c['at'] == 'in' or key in self.keys:
                    return self.welcome(win, c, key if key in self.keys else None)
                c['at'] = 'the door'
                return print(f"{c['name'] or 'Somebody'} is at the door: {CMD}+D or F4 lets them in, and with Shift turns them away.", flush=True)
            if c['at'] != 'in':
                raise ValueError('say hello first')
            if call == 'look':
                if not win.looking:
                    c['waiting'] = 'look'
                    return
                reply = win.looking
            elif call == 'creak':                          # the next key that goes down on the person's side
                c['waiting'] = win.creaks
                return
            else:
                reply = self.serve(win, c, call, args, kw)
            self.answer(win, c, {'ok': reply})
        except Closed:
            raise
        except Exception as e:                             # the caller's mistake is the caller's to see
            if c['at'] != 'in':
                return self.leave(win, c)
            self.answer(win, c, {'error': f'{type(e).__name__}: {e}'})

    def serve(self, win, c, call, args, kw):
        zx = win.zx
        if call in PLAIN | set(OWN_48 + OWN_NEXT) and call not in offers(zx):
            raise ValueError(f"the door doesn't offer {call!r} on this machine")
        if call in PLAIN:
            if call in LIMITS and args and args[0] > LIMITS[call]:
                raise ValueError(f'{call}: at most {LIMITS[call]} at a time, so the person can have their machine back')
            what = getattr(zx, call)
            return what(*args, **kw) if callable(what) else what
        if call == 'indices':
            return zx.indices(*args, **kw)
        if call == 'person':
            return win.person()
        if call == 'rgb':                                  # the picture as shown: (bytes, width, height)
            px, out = win.zx.picture(win), bytearray(3 * win.w * win.h)
            out[0::3], out[1::3], out[2::3] = px[2::4], px[1::4], px[0::4]
            return bytes(out), win.w, win.h
        if call in ('insert_tape', 'load_tap'):
            if not isinstance(args[0], bytes):
                raise ValueError(f'{call} takes the bytes of a TAP')
            return getattr(zx, call)(*args, **kw)
        if call == 'play_tape':                            # (omse-ai's would also take a path: not here)
            if args or kw:
                raise ValueError('play_tape takes no tape here: insert_tape first, with its bytes')
            return zx.play_tape()
        if call == 'load_sna':
            if not isinstance(args[0], bytes):
                raise ValueError('load_sna takes the bytes of a SNA')
            return open_snapshot(zx, args[0])
        if call == 'save_sna':
            buf = (ctypes.c_uint8 * 147487)()
            n = zx.lib.zx_save_sna(zx.z, buf, len(buf))
            return bytes(buf[:n]) if n > 0 else None
        if call == 'heard':
            return heard(win, *args)
        if call == 'button':
            if args[0] not in zx.buttons.values():
                raise ValueError(f'its buttons are {sorted(set(zx.buttons.values()))}')
            said = zx.press_button(args[0])
            win.say(f'{c["name"] or "somebody"} pressed {said}')
            return said
        if call == 'say':
            words = f'{c["name"] or "somebody"}: {args[0]}'
            print(words, flush=True)
            return win.say(words)
        if call == 'pause':
            return win.pause(bool(args[0]) if args else True)
        if call == 'resume':
            return win.pause(False)
        raise ValueError(f"the door doesn't offer {call!r}")


def heard(win, seconds=5.0):
    """The beeper's last few seconds as notes: [(seconds ago, how long, Hz)], by omse-ai's own beeper_notes."""
    snd, zx = win.sound, win.zx
    t0 = snd.t - int(min(seconds, 30) * zx.clock)
    edges = [t for t, _ in snd.heard if t >= t0]

    class Shim:                                            # what beeper_notes reads
        z, clock, _audio_t0, _audio_level0 = None, zx.clock, t0, 0

        class lib:
            zx_audio_len = staticmethod(lambda z: len(edges))
            zx_tstates = staticmethod(lambda z: snd.t)

            @staticmethod
            def zx_audio_get(z, buf):
                for i, e in enumerate(edges):
                    buf[i] = e
    return [(round(seconds - at, 2), round(long, 3), round(hz, 1)) for at, long, hz in Speccy.beeper_notes(Shim)]


# -- files -------------------------------------------------------------------------
def open_snapshot(zx, data):
    if zx.lib.zx_load_sna(zx.z, bytes(data), len(data)) != 0:
        raise ValueError(f'not a SNA snapshot ({len(data)} bytes)')
    zx._keys_down.clear()
    zx._apply_keys()


def open_file(zx, path, win=None):
    p = Path(path)
    try:
        data = p.read_bytes()
        if p.suffix.lower() == '.sna':
            if len(data) >= 131103 and zx.model == 48:
                raise ValueError('a 128K snapshot: start with --128 for that')
            open_snapshot(zx, data)
        elif p.suffix.lower() == '.tap':
            if zx.model == 48:
                zx.load_tap(data)
            else:                                          # the 128's menu: Tape Loader is the first line
                zx.insert_tape(data)
                zx.tap('ENTER')
        else:
            raise ValueError('only .tap and .sna so far')
    except (OSError, ValueError) as e:
        print(f'{p.name}: {e}', flush=True)
        if win:
            win.say(f'{p.name}: {e}')


def quick_core():
    """A Next in real time wants the core built with `make quick`: once, the first time."""
    lib, stamp = OMSE / 'lib', OMSE / 'lib' / 'quick'
    from next import SOURCES
    newest = max(f.stat().st_mtime for f in SOURCES)
    if stamp.exists() and stamp.stat().st_mtime >= newest:
        return
    if not os.access(OMSE, os.W_OK) or (lib.exists() and not os.access(lib, os.W_OK)):
        return print("(The core here isn't the quick one, and this account can't build it: it may run slow.)")
    print('Building the quick core for the Next. This happens once, and takes less than a minute...', flush=True)
    r = subprocess.run(['make', '-s', '-C', str(OMSE), 'quick', f'PYTHON={sys.executable}'], capture_output=True, text=True)
    if r.returncode:
        print("That didn't work (it needs clang), so it's the ordinary one: it may run slow.\n" + r.stderr[-400:])
        subprocess.run(['make', '-s', '-B', '-C', str(OMSE), 'next'], capture_output=True)


def keep(zx):
    """Where you were, for --back. (A Next has no snapshots.)"""
    try:
        LAST.parent.mkdir(parents=True, exist_ok=True)
        if LAST.exists():
            shutil.copy(LAST, LAST.with_name('last-but-one.sna'))
        zx.save_sna(LAST)
        print(f'Where you were is kept: --back comes back to it. ({LAST})')
    except OSError as e:
        print(f"Couldn't keep where you were: {e}")


def about():
    """What the About page says: whose this is, that there's no warranty, and where the licences are."""
    import textwrap
    has_next = (OMSE / 'src' / 'next').is_dir()
    paras = ["omse: One More Spectrum Emulator\nhttps://github.com/imneme/omse-ai",
             "Copyright (C) 2026 Melissa O'Neill. It was made by Fern, an AI agent with a persistent memory, after OMSE, which is "
             "Melissa's, and she drew the keyboard. The Z80 is Andre Weissflog's.",
             "It comes with ABSOLUTELY NO WARRANTY. It's free software, and you may pass it on, under the MIT License: LICENSE.txt."]
    if has_next:
        paras.append("Its Spectrum Next is a derivative work of the ZX Spectrum Next FPGA core and firmware, Copyright (C) 2020-2025 Victor "
                     "Trucco, Fabio Belavenuto, Alvin Albrecht, Garry Lancaster and others, and it's under the GNU General Public License, "
                     "version 3 or later: src/next/COPYING. There's no warranty for that either, and you may pass it on under that licence.")
    paras.append('omse --boilerplate  prints all of it.\nAny key goes back to the Spectrum.')
    return '\n\n'.join('\n'.join(textwrap.fill(line, W // 8 - 2) for line in p.split('\n')) for p in paras)


def boilerplate():
    """Everybody's terms, for omse --boilerplate."""
    parts = [about().rsplit('\n\n', 1)[0], '=' * 72 + '\nLICENSE.txt', (OMSE / 'LICENSE.txt').read_text().strip()]
    if (OMSE / 'src' / 'next').is_dir():
        parts += ['=' * 72 + '\nThe Spectrum Next', """This program is free software: you can redistribute it and/or modify it under
the terms of the GNU General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later
version.

This program is distributed in the hope that it will be useful, but WITHOUT ANY
WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A
PARTICULAR PURPOSE. See the GNU General Public License for more details.

You should have received a copy of the GNU General Public License along with
this program. If not, see <https://www.gnu.org/licenses/>.""",
                  f'You did receive one, and here it is:\n{OMSE / "src" / "next" / "COPYING"}\n\nThe source is all in {OMSE}\nand at https://github.com/imneme/omse-ai']
    parts += ['=' * 72 + '\nNOTICES.txt', (OMSE / 'NOTICES.txt').read_text().strip()]
    return '\n\n'.join(parts)


def main(argv=None):
    a = argparse.ArgumentParser(prog='omse', description='A ZX Spectrum in a window, at its real speed, with a second door for whoever '
                                                         "you're working with. docs/window.md has the rest.")
    a.add_argument('file', nargs='?', help='a .tap or a .sna to start with (or drop one on the window)')
    a.add_argument('--128', dest='m128', action='store_true', help='a Spectrum 128')
    a.add_argument('--rom', help='another 16K ROM for the 48K')
    a.add_argument('--next', dest='nx', action='store_true', help='a Spectrum Next, with --card')
    a.add_argument('--card', help="the Next's SD card, an image; it's read, never written")
    a.add_argument('--next-roms', metavar='DIR', help="another machines/next folder than the card's own")
    a.add_argument('--hz', type=int, choices=(50, 60), help='the Next at 50 or 60 frames a second')
    a.add_argument('--back', action='store_true', help='come back to where you were when you last quit')
    a.add_argument('--open', action='store_true', help='the other door needs no knocking at')
    a.add_argument('--port', type=int, default=PORT, help=f"the other door's port (default {PORT}); 0 for no door")
    a.add_argument('--invite', metavar='HOST', help=f'open the other door on HOST too, by ssh, at port {AWAY} there')
    a.add_argument('--keyboard', action='store_true', help='with a picture of the keyboard beside it')
    a.add_argument('--scale', type=int, default=3, help='how big (default 3)')
    a.add_argument('--silent', action='store_true', help='no sound')
    a.add_argument('--boilerplate', action='store_true', help='whose it all is, and the licences')
    o = a.parse_args(argv)
    if o.boilerplate:
        return print(boilerplate())
    if o.file and not Path(o.file).exists():
        sys.exit(f'{o.file}: no such file')
    if o.back:
        o.file = str(LAST) if LAST.exists() else sys.exit(f"There's nowhere to come back to yet ({LAST}).")
    if o.nx and o.file:
        sys.exit('The Next starts from its SD card: put the file on that, and use --card.')
    big = o.file and Path(o.file).suffix.lower() == '.sna' and Path(o.file).stat().st_size >= 131103
    try:
        if o.nx:
            quick_core()
            zx = LiveNext(o.card, o.hz, o.next_roms)
        else:
            zx = Live(model=128 if o.m128 or big else 48, rom=o.rom, boot_frames=0)
    except (ROMError, MissingTool) as e:
        sys.exit(f'omse: {e}')
    if o.file and Path(o.file).suffix.lower() == '.tap':
        zx.run(100 if zx.model == 48 else 150)             # (it has to have started before it can LOAD)
    door = None
    if o.port:
        try:
            door = Door(o.port, anybody=o.open)
        except OSError as e:
            print(f'No second door: port {o.port} is taken ({e.strerror}). --port picks another.')
    win = Window(zx, 'ZX Spectrum Next' if o.nx else 'ZX Spectrum', o.scale, not o.silent, door)
    print(f'{CMD}+L (or F1) look!   {CMD}+P (F2) pause   {CMD}+M (F3) sound   {CMD}+D (F4) the other door   {CMD}+R (F5) reset   {CMD}+K (F8) the keyboard   {CMD}+I (F7) about')
    if o.nx:
        print(f'The buttons on its side: {CMD}+4 reset   {CMD}+1 (F6) hard reset   {CMD}+9 (F9) NMI   {CMD}+0 (F10) DRIVE')
    if o.nx:
        print('The Next is free software under the GNU GPL, version 3 or later, with no warranty: omse --boilerplate')
    if door:
        print(f"The other door is on this machine only: 127.0.0.1:{o.port}. "
              + ('Anybody on it can come straight in.' if o.open else 'Whoever comes will knock.'), flush=True)
    if o.invite and door:
        win.tunnel = subprocess.Popen(['ssh', '-N', '-o', 'ExitOnForwardFailure=yes', '-o', 'ServerAliveInterval=30',
                                       '-R', f'{AWAY}:127.0.0.1:{o.port}', o.invite], stdin=subprocess.DEVNULL)
        print(f'And on {o.invite}: there, it is  door.py --port {AWAY}', flush=True)
    tunnel = win.tunnel
    if o.keyboard:
        win.show_keyboard(True)
    try:
        if o.file:
            open_file(zx, o.file, win)
        win.loop()
    except Closed:
        pass
    win.sd.SDL_Quit()
    if tunnel and tunnel.poll() is None:
        tunnel.terminate()
    if not o.nx:
        keep(zx)


if __name__ == '__main__':
    main()
