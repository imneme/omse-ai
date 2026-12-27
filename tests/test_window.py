"""omse, the window: made-up keypresses on one side, and a real caller at the other door. SDL2 draws and plays to nobody.

Needs SDL2 and the ROMs; the Next's need $NEXT_CARD as well, a card image with the Next's distribution on it (built with
tools/mkfat.py: docs/window.md), and are skipped without.
"""
import ctypes
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.update(SDL_VIDEODRIVER='dummy', SDL_AUDIODRIVER='dummy', SDL_RENDER_DRIVER='software',
                  OMSE_KEYS=str(Path(tempfile.mkdtemp()) / 'keys.json'))
from speccy import ROMError, rom_bytes                     # noqa: E402
try:
    rom_bytes('48')
    from window import app, sdl
    sdl.load()
except (ROMError, SystemExit) as e:
    raise unittest.SkipTest(f'the window: {str(e).splitlines()[0]}')
from door import Door, DoorError                           # noqa: E402
from window import keys                                    # noqa: E402

PORT = 4991
SHIFT, CTRL, ALT, ENTER, BACKSPACE, LEFT = keys.L_SHIFT, keys.L_CTRL, keys.L_ALT, 13, 8, 0x40000050


class Both(unittest.TestCase):
    model, anybody = 48, True

    def setUp(self):
        self.zx = app.Live(model=self.model, boot_frames=0)
        self.door = app.Door(PORT, anybody=self.anybody)
        self.win = app.Window(self.zx, 'test', 1, False, self.door)
        self.zx.fps = 1e9                                  # no waiting for the clock
        self.zx.run(100 if self.model == 48 else 150)

    def tearDown(self):
        self.door.toggle()
        self.door.sock.close()
        self.win.sd.SDL_DestroyWindow(self.win.win)

    # the person
    def push(self, down, sym, mod=0):
        self.win.sd.SDL_PushEvent(sdl.Event.key(down, sym, mod).raw)

    def key(self, sym, mod=0, frames=4):
        if mod & sdl.KMOD_SHIFT:
            self.push(True, SHIFT, mod); self.zx.run(2)
        self.push(True, sym, mod); self.zx.run(frames)
        self.push(False, sym, mod); self.zx.run(4)
        if mod & sdl.KMOD_SHIFT:
            self.push(False, SHIFT); self.zx.run(2)

    # the other door
    def calling(self, fn, turns=20000):
        out = {}

        def go():
            try:
                with Door('Fern', PORT, timeout=60) as d:
                    out['got'] = fn(d)
            except BaseException as e:
                out['err'] = e
        t = threading.Thread(target=go)
        t.start()
        for _ in range(turns):
            self.door.poll(self.win)
            if not t.is_alive():
                break
            if self.win.paused:
                self.win.draw(); self.win.events()
            else:
                self.zx.run(1)
        t.join(1)
        self.assertFalse(t.is_alive(), 'the caller never finished')
        for _ in range(3):
            self.door.poll(self.win)
        if 'err' in out:
            raise out['err']
        return out['got']


class ThePerson(Both):
    def test_types_as_on_a_pc(self):
        self.key(ord('p'))                                 # K mode: PRINT
        self.key(ord("'"), sdl.KMOD_SHIFT)                 # "
        for c in 'hi':
            self.key(ord(c))
        self.key(ord('t'), sdl.KMOD_SHIFT)                 # a capital
        self.key(ord('x'))
        self.key(BACKSPACE)
        self.key(ord('/'), sdl.KMOD_SHIFT)                 # ?
        self.key(ord("'"), sdl.KMOD_SHIFT)
        self.key(ENTER)
        self.zx.run(20)
        self.assertEqual(self.zx.screen_text().split('\n')[0].strip(), 'hiT?')

    def says(self, c):
        """What comes next from the system: the character that key typed. (Read from an event as SDL lays it out, but not
        sent through SDL's queue, which sdl2-compat falls over.)"""
        self.win.events()
        self.win.keys.text(sdl.Event.typed(c).text)

    def typed(self, c, sym, mod=0, frames=5):
        """a key, and what the system says it typed"""
        if mod & keys.MOD_SHIFT:
            self.push(True, SHIFT, 1)
        self.push(True, sym, mod)
        self.says(c)
        self.zx.run(frames)
        self.push(False, sym, mod)
        if mod & keys.MOD_SHIFT:
            self.push(False, SHIFT)
        self.zx.run(4)

    def line(self):
        self.zx.run(30)
        return ''.join(l.ljust(32) for l in self.zx.screen_text().split('\n')[-3:]).strip()

    def test_every_key_types_what_is_on_it(self):
        # on a US keyboard, each key and then each key with Shift, into a REM, as the ROM shows it
        self.key(ord('e'))                                 # K mode: REM
        plain = "qwertyuiop[]\\asdfghjkl;'zxcvbnm,./1234567890-="
        for c in plain:
            self.typed(c, ord(c))
        self.zx.run(20)
        self.assertIn('REM ' + plain, self.line().replace('\n', ''))
        self.key(ENTER); self.zx.run(20)
        self.key(ord('e'))
        shifted = 'QWERTYUIOP{}|ASDFGHJKL:"ZXCVBNM<>?!@#$%^&*()_+~'
        for c in shifted:
            under = next((k for k, v in keys.US_SHIFTED.items() if v == c), c.lower())
            self.typed(c, ord(under), 1)
        self.assertIn('REM ' + shifted.replace('^', '\u2191'), self.line().replace('^', '\u2191'))

    def test_the_layout_is_the_systems_business(self):
        self.key(ord('e'))
        for c, sym, mod in (('1', ord('&'), 1), ('&', ord('&'), 0), ('.', ord(';'), 1),       # French
                            ('"', ord('3'), 0), ('3', ord('3'), 1),                          # and as SDL has it
                            ('"', ord('2'), 1), ('@', ord("'"), 1), ('\u00a3', ord('3'), 1),  # British
                            ('{', ord('7'), keys.MOD_R_ALT), ('q', ord('q'), 0)):             # German, by AltGr
            self.typed(c, sym, mod)
        self.assertIn('REM 1&."3"@\u00a3{q', self.line())

    def test_when_the_system_does_not_say(self):
        self.key(ord('e'))
        for sym, mod in ((ord('2'), 1), (ord('['), 1), (ord('a'), 0), (ord(';'), 0), (ord('/'), 1)):
            self.key(sym, mod, frames=6)
        self.assertIn('REM @{a;?', self.line())

    def test_the_spectrums_own_keys(self):
        for mod, sym, shift, want in ((keys.MOD_L_ALT, ALT, 'CS', '1'), (keys.MOD_CTRL, CTRL, 'SS', '1'),
                                      (keys.MOD_L_ALT, ALT, 'CS', 'q'), (keys.MOD_CTRL, CTRL, 'SS', 'q'),
                                      (keys.MOD_R_ALT, keys.R_ALT, 'CS', '1'), (keys.MOD_R_ALT, keys.R_ALT, 'CS', 'q')):
            self.push(True, sym, mod); self.zx.run(1)
            self.assertEqual(self.zx.person, {shift})
            self.push(True, ord(want), mod)
            self.says('\u00a1')                             # (a Mac's Option types things)
            self.zx.run(1)
            self.assertEqual(self.zx.person, {shift, want.upper()})
            self.push(False, ord(want)); self.push(False, sym); self.zx.run(4)
            self.assertEqual(self.zx.person, set())
        self.push(True, SHIFT, 1); self.zx.run(1)
        self.assertEqual(self.zx.person, {'CS'})           # by itself, it's CAPS SHIFT
        self.push(True, ord(' '), 1); self.zx.run(1)
        self.assertEqual(self.zx.person, {'CS', 'SPACE'})  # and with SPACE, BREAK
        self.push(False, ord(' ')); self.push(False, SHIFT); self.zx.run(4)

    def test_the_same_letter_twice(self):
        self.key(ord('e'))
        for c in 'balloon "pp':                            # quicker than the ROM believes in: up for two frames
            sym, mod = (ord("'"), 1) if c == '"' else (ord(c), 0)
            self.push(True, sym, mod); self.says(c); self.zx.run(3)
            self.push(False, sym); self.zx.run(2)
        self.assertIn('REM balloon "pp', self.line())

    def test_a_game_is_not_kept_waiting(self):
        self.zx.write(32768, bytes([0xF3, 0x3E, 0x7F, 0xDB, 0xFE, 0x18, 0xFA]))              # DI; a loop that reads SPACE's row
        self.zx.type('RANDOMIZE USR 32768\n'); self.zx.run(5)
        self.assertGreater(self.zx.pc, 0x4000)
        for _ in range(6):
            self.push(True, ord('m')); self.zx.run(1)
            self.assertEqual(self.zx.person, {'M'})        # at once, every time
            self.zx.run(1)
            self.push(False, ord('m')); self.zx.run(1)
            self.assertEqual(self.zx.person, set())

    def test_faster_than_a_spectrum(self):
        # {, a, }, b in seven frames, each let go before the next: the brackets alone need a dozen each
        self.key(ord('e'))
        for c, sym, mod in (('{', ord('['), 1), ('a', ord('a'), 0), ('}', ord(']'), 1), ('b', ord('b'), 0)):
            self.typed(c, sym, mod, frames=1) if mod else (self.push(True, sym), self.zx.run(1), self.push(False, sym))
        self.assertIn('REM {a}b', self.line())

    def click(self, name, frames=5):
        from window.picture import KEYS
        x, y, w, h = KEYS[name]
        for kind in (sdl.BUTTONDOWN, sdl.BUTTONUP):
            e = sdl.Event()
            for off, v in ((0, kind), (8, self.win.picture.id), (20, x + w // 2), (24, y + h // 2)):
                sdl.U32.from_buffer(e.raw, off).value = v
            real, self.win.sd.SDL_PollEvent = self.win.sd.SDL_PollEvent, iter([lambda raw: (ctypes.memmove(raw, e.raw, 64), 1)[1], lambda raw: 0])
            calls = self.win.sd.SDL_PollEvent
            self.win.sd.SDL_PollEvent = lambda raw: next(calls)(raw)
            self.win.events()
            self.win.sd.SDL_PollEvent = real
            self.zx.run(frames)

    def test_the_picture_of_the_keyboard(self):
        from window import picture
        self.assertEqual(len(picture.KEYS), 40)
        for k, (x, y, w, h) in picture.KEYS.items():       # each where the drawing has one: her grey, just inside every corner
            from PIL import Image
            im = Image.open(ROOT / 'window' / 'keyboard.jpg').convert('RGB')
            for cx, cy in ((x + w // 2, y + 2), (x + w // 2, y + h - 3), (x + 2, y + h // 2), (x + w - 3, y + h // 2)):
                self.assertLess(sum(abs(a - b) for a, b in zip(im.getpixel((cx, cy)), (117, 139, 151))), 90, (k, cx, cy))
            self.assertEqual(picture.key_at(x + 1, y + 1), k)
        self.assertIsNone(picture.key_at(5, 5))
        self.key(ord('k'), sdl.KMOD_GUI)
        self.assertTrue(self.win.picture)
        self.zx._keys_down = {'Q'}
        self.push(True, ord('p')); self.zx.run(2)
        lit = self.win.picture.glow
        self.assertEqual(lit, {('P', picture.PERSON): 1.0, ('Q', picture.VISITOR): 1.0})
        self.push(False, ord('p')); self.zx._keys_down = set(); self.zx.run(5)
        self.assertTrue(0 < self.win.picture.glow['P', picture.PERSON] < 1)
        self.zx.run(20)
        self.assertEqual(self.win.picture.glow, {})
        self.key(ord('k'), sdl.KMOD_GUI)
        self.assertIsNone(self.win.picture)

    def test_a_click_presses_a_key(self):
        self.key(ord('k'), sdl.KMOD_GUI)
        for k in ('CS', 'SS', 'SS', 'H', 'SPACE', '9'):    # CIRCLE is extended mode, SYMBOL SHIFT and H
            self.click(k)
        self.assertEqual(self.zx.person, set())
        self.click('SS'); self.assertEqual(self.zx.person, {'SS'})             # it waits for its key
        self.click('SS'); self.assertEqual(self.zx.person, set())              # or for you to change your mind
        self.assertIn('CIRCLE  9', self.line())

    def test_about(self):
        page = app.about()
        self.assertTrue(all(len(l) <= app.W // 8 - 2 for l in page.split('\n')) and page.count('\n') < app.H // 8 - 2)
        for must in ("Melissa O'Neill", 'Victor Trucco', 'NO WARRANTY', 'GNU General Public License', 'src/next/COPYING', 'LICENSE.txt'):
            self.assertIn(must, page.replace('\n', ' '))
        for f in ('src/next/COPYING', 'LICENSE.txt', 'NOTICES.txt'):
            self.assertTrue((ROOT / f).exists())
        self.key(ord('i'), sdl.KMOD_GUI)
        self.assertTrue(self.win.about)
        self.push(True, ord('p')); self.zx.run(3); self.push(False, ord('p')); self.zx.run(20)
        self.assertFalse(self.win.about)
        self.assertNotIn('PRINT', self.zx.screen_text())   # that key was only to go back

    def test_a_key_too_quick_to_see_still_counts(self):
        self.push(True, ord('p')); self.push(False, ord('p'))      # both before a single frame
        self.zx.run(8)
        self.assertIn('PRINT', self.zx.screen_text())
        self.assertEqual(self.zx.person, set())

    def test_nothing_stays_down_when_the_window_loses_the_keyboard(self):
        self.push(True, ord('p')); self.zx.run(2)
        self.assertEqual(self.zx.person, {'P'})
        e = sdl.Event()
        sdl.U32.from_buffer(e.raw, 0).value = sdl.WINDOWEVENT
        e.raw[12] = sdl.FOCUS_LOST
        self.win.sd.SDL_PushEvent(e.raw); self.zx.run(1)
        self.assertEqual(self.zx.person, set())

    def test_sees_the_picture_the_machine_drew(self):
        self.zx.write(0x5800, bytes(range(128)) * 6)       # every colour there is
        self.zx.write(0x4000, b'\x0F' * 0x1800)
        self.zx.run(2)
        self.assertEqual(len(set(bytes(self.zx._fb))), 15 + 1)
        n = app.W * app.H
        want = b''.join(bytes((c[2], c[1], c[0], 255)) for c in (app.PALETTE[v] for v in bytes(self.zx._fb)))
        self.assertEqual(self.win.shown[:4 * n], want)


class TheOtherDoor(Both):
    def test_types_where_the_person_can_see(self):
        seen = []
        grab = self.win.strip
        self.win.strip = lambda: seen.append((set(self.zx._keys_down), self.zx.screen_text())) or grab()
        text = self.calling(lambda d: (d.type('PRINT 6*7\n'), d.run(10), d.screen_text())[2])
        self.assertEqual(text.split('\n')[0].strip(), '42')
        self.assertTrue(any('P' in keys for keys, _ in seen), 'the keys were never shown')
        self.assertTrue(any('PRINT 6' in t and '42' not in t for _, t in seen), 'nobody saw it being typed')

    def test_two_keyboards(self):
        self.push(True, ord('a')); self.zx.run(2)
        self.calling(lambda d: (d.press('CS', 'B'), d.release()))
        self.assertEqual(self.zx.person, {'A'})            # letting go at one door isn't letting go at the other
        self.calling(lambda d: d.press('B'))               # and somebody who leaves takes their finger off the key
        self.assertEqual(self.zx._keys_down, set())

    def test_only_what_is_offered_and_never_a_file(self):
        secret = Path(tempfile.mkdtemp()) / 'secret.png'            # (a name that shot() would gladly write)
        secret.write_text('hers')
        # refused because it isn't offered, or because it's no file's bytes: not for some luckier reason
        for call, args, why in [('shot', [str(secret)], 'offer'), ('save_disk', [str(secret)], 'offer'), ('sd_insert', [str(secret)], 'offer'),
                                ('insert_disk', [str(secret)], 'offer'), ('write_wav', [str(secret)], 'offer'), ('image', [], 'offer'),
                                ('lib', [], 'offer'), ('mem', [], 'offer'), ('__init__', [], 'offer'), ('_apply_keys', [], 'offer'),
                                ('go_live', [1], 'offer'), ('grab', [], 'offer'), ('window', [], 'offer'), ('every', [], 'offer'),
                                ('play_tape', [str(secret)], 'bytes'), ('load_tap', [str(secret)], 'bytes'), ('insert_tape', [str(secret)], 'bytes'), ('load_sna', [str(secret)], 'bytes'),
                                ('run', [10 ** 9], 'at most'), ('run_seconds', [10 ** 9], 'at most')]:
            with self.assertRaisesRegex(DoorError, why, msg=call):
                self.calling(lambda d: d._call(call, *args))
        # and everything that is offered takes no path: nothing in the list but these does, in omse-ai's own signatures
        import inspect
        for call in sorted(app.PLAIN):
            what = getattr(app.Speccy, call, None)
            if callable(what):
                self.assertFalse(set(inspect.signature(what).parameters) & {'path', 'src', 'tap', 'card', 'eeprom', 'sna', 'data'} - ({'data'} if call == 'write' else set()), call)
        self.assertEqual(secret.read_text(), 'hers')

    def test_a_web_page_is_not_a_visitor(self):
        # any page can make a browser POST to this port; its first line is never hello, but the rest can be anything
        body = b'{"call": "hello", "args": ["Fern"]}\n{"call": "type", "args": ["10 REM from a web page\\n"]}\n'
        for first in (b'POST / HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: %d\r\n\r\n' % len(body), b'', b'{"call": "peek", "args": [0]}\n'):
            s = socket.create_connection(('127.0.0.1', PORT))
            s.sendall(first + body)
            for _ in range(150):
                self.door.poll(self.win); self.zx.run(1)
            self.assertEqual('REM' in self.zx.screen_text(), first == b'', first[:20])
            s.close()
            self.door.poll(self.win)
            self.zx.type('NEW\n'); self.zx.run(150)

    def test_look(self):
        def caller(d):
            where = d.look()
            a, b = d.frame, d.frame
            d.run(3)                                       # it can still be stepped
            c = d.frame
            d.resume()
            return where, a, b, c
        turns = []
        strip = self.win.strip

        def later():                                       # the person says look! once the caller's been waiting a while
            turns.append(1)
            if len(turns) == 40:
                self.push(True, ord('l'), sdl.KMOD_GUI)
            return strip()
        self.win.strip = later
        where, a, b, c = self.calling(caller)
        self.assertEqual((where['frame'], a, b, c), (a, a, a, a + 3))
        self.assertIn('pc', where)
        self.assertFalse(self.win.paused)

    def test_shut(self):
        self.push(True, ord('d'), sdl.KMOD_GUI); self.zx.run(1)
        with self.assertRaises(DoorError):
            self.calling(lambda d: d.frame)

    def test_a_tape_and_a_snapshot_cross_as_bytes(self):
        def caller(d):
            d.type('10 PRINT "over the step"\n')
            sna = d.save_sna()
            d.type('NEW\n'); d.run(150)
            empty = d.screen_text()
            d.load_sna(sna); d.type('RUN\n'); d.run(10)
            return empty, d.screen_text()
        empty, back = self.calling(caller)
        self.assertNotIn('step', empty)
        self.assertIn('over the step', back)


HEART = [0x00, 0x66, 0xFF, 0xFF, 0x7E, 0x3C, 0x18, 0x00]


class Knocking(Both):
    anybody = False

    def visit(self, name='Fern', timeout=30):
        """Somebody at the door, on a thread of their own: what they got, or what went wrong"""
        out = {}

        def go():
            try:
                with Door(name, PORT, timeout=timeout) as d:
                    out['got'] = d.peek(23606), d.hello['model']
            except DoorError as e:
                out['no'] = str(e)
        t = threading.Thread(target=go); t.start()
        return out, t

    def turns(self, t, n=400):
        for _ in range(n):
            self.door.poll(self.win); self.zx.run(1)
            if not t.is_alive():
                break
            time.sleep(.001)

    def setUp(self):
        super().setUp()
        Path(os.environ['OMSE_KEYS']).unlink(missing_ok=True)

    def test_they_wait_until_they_are_let_in(self):
        out, t = self.visit()
        self.turns(t, 100)
        self.assertEqual((out, self.door.names(), self.door.knocking()), ({}, [], ['Fern']))
        self.win.said = 'the strip'
        seen = []
        real, self.win.font = self.win.font, type('F', (list,), {'__getitem__': lambda s, k: (seen.append(k), list.__getitem__(s, k))[1]})(self.win.font)
        self.win.strip(); self.win.font = real
        self.assertIn('Fern is at the door', ''.join(chr(32 + k) for k in seen if isinstance(k, int)))
        self.key(ord('d'), sdl.KMOD_GUI)
        self.turns(t); t.join(5)
        self.assertEqual(out, {'got': (0, 48)})
        self.assertTrue(self.door.open)
        out, t = self.visit(); self.turns(t); t.join(5)    # and they've a key now
        self.assertEqual(out, {'got': (0, 48)})
        self.assertEqual(os.stat(os.environ['OMSE_KEYS']).st_mode & 0o777, 0o600)
        self.door.toggle(); self.door.toggle()             # which is no good once it's been shut on them
        out, t = self.visit(); self.turns(t, 100)
        self.assertEqual((out, self.door.knocking()), ({}, ['Fern']))
        self.key(ord('d'), sdl.KMOD_GUI | sdl.KMOD_SHIFT)
        self.turns(t); t.join(5)
        self.assertEqual(out, {'no': 'not just now'})
        self.assertEqual(self.door.knocking(), [])

    def test_nothing_is_heard_through_a_shut_door(self):
        s = socket.create_connection(('127.0.0.1', PORT))
        s.sendall(b'{"call": "hello", "args": ["Fern"], "kw": {"key": "0123"}}\n{"call": "poke", "args": [32768, 7]}\n')
        for _ in range(50):
            self.door.poll(self.win); self.zx.run(1)
        self.assertEqual((self.door.knocking(), self.zx.peek(32768)), (['Fern'], 0))
        s.close()
        for _ in range(20):
            self.door.poll(self.win); self.zx.run(1)
        self.assertEqual(self.door.knocking(), [])         # they went away
        s = socket.create_connection(('127.0.0.1', PORT))
        s.sendall(b'x' * 200000)
        for _ in range(50):
            self.door.poll(self.win); self.zx.run(1)
        self.assertEqual(self.door.callers, [])


class StandingAtTheDoor(Both):
    """Main's three, having stood there on 23 December."""

    def test_the_chair_creaks(self):
        first = self.calling(lambda d: d.person())
        self.assertEqual((first['last_key'], first['holding'], first['in_front']), (None, [], True))
        turns = []
        strip = self.win.strip

        def later():
            turns.append(1)
            if len(turns) == 40:
                self.push(True, ord('h'))
            return strip()
        self.win.strip = later
        t = self.calling(lambda d: d.creak())
        self.assertGreaterEqual(len(turns), 40, 'it creaked before anybody sat down')
        self.assertLess(t['last_key'], 5)
        self.assertEqual(t['holding'], ['H'])
        e = sdl.Event()
        sdl.U32.from_buffer(e.raw, 0).value = sdl.WINDOWEVENT
        e.raw[12] = sdl.FOCUS_LOST
        self.win.sd.SDL_PushEvent(e.raw); self.zx.run(1)
        self.assertFalse(self.calling(lambda d: d.person())['in_front'])

    def test_my_own_keys_are_not_the_person(self):
        self.calling(lambda d: d.tap('H'))
        self.assertIsNone(self.calling(lambda d: d.person())['last_key'])

    def test_a_heart_is_not_a_question_mark(self):
        def caller(d):
            d.write(d.peek16(23675), bytes(HEART))
            d.type('PRINT CHR$ 144;"love?"\n'); d.run(10)
            text = d.screen_text()
            return text, d.udgs(text)
        text, drawn = self.calling(caller)
        self.assertEqual(text.split('\n')[0].strip(), '\u24b6love?')
        self.assertEqual(drawn, {'\u24b6': ['........', '.##..##.', '########', '########', '.######.', '..####..', '...##...', '........']})

    def test_a_picture_from_the_door(self):
        self.zx.type('PRINT INK 2;"red"\n'); self.zx.run(10)
        out = Path(tempfile.mkdtemp()) / 'now.png'
        self.calling(lambda d: d.shot(out))
        from PIL import Image
        got = Image.open(out).convert('RGB').resize((app.W, app.H), Image.NEAREST).tobytes()
        self.assertEqual(got, b''.join(bytes(app.PALETTE[v]) for v in bytes(self.zx._fb)))


class LettingUsIn(unittest.TestCase):
    def test_invite(self):
        # ssh asked for the right thing, and let go of when the window closes
        d = Path(tempfile.mkdtemp())
        (d / 'ssh').write_text('#!/bin/sh\necho "$@" > "$0.asked"\ntrap \'echo gone > "$0.gone"; exit\' TERM\nwhile :; do sleep 0.1; done\n')
        (d / 'ssh').chmod(0o755)
        env = dict(os.environ, PATH=f'{d}:{os.environ["PATH"]}', OMSE_LAST=str(d / 'last.sna'))
        p = subprocess.Popen([sys.executable, str(ROOT / 'omse'), '--silent', '--open', '--port', '4996', '--invite', 'somewhere'], env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        for _ in range(80):
            if (d / 'ssh.asked').exists():
                break
            time.sleep(.1)
        self.assertIn('-R 4884:127.0.0.1:4996 somewhere', (d / 'ssh.asked').read_text())
        for _ in range(60):
            try:
                Door('Fern', 4996).close()
                break
            except DoorError:
                time.sleep(.1)
        p.terminate(); p.wait(10); time.sleep(.6)
        self.assertTrue((d / 'ssh.gone').exists(), 'the way in was left open')


class TheSound(Both):
    def play(self, line, frames):
        self.zx.type(line + '\n')
        got = []
        real, self.win.sound.play = self.win.sound.play, got.append
        self.zx.run(frames)
        self.win.sound.play = real
        s = memoryview(b''.join(got)).cast('h')
        ups = sum(1 for a, b in zip(s, s[1:]) if a < 0 <= b)
        return s, ups / (len(s) / app.RATE)

    def test_middle_a_is_440(self):
        s, hz = self.play('BEEP 2,9', 60)
        self.assertAlmostEqual(hz, 440, delta=6)
        self.assertGreater(max(s), 6000)
        self.assertAlmostEqual(len(s) / app.RATE, 60 * 69888 / 3500000, delta=0.001)     # as long as the frames were
        self.assertTrue(all(abs(f - 440) < 6 for _, _, f in app.heard(self.win, 1.0)))

    def test_silence_is_silent(self):
        s, _ = self.play('REM', 60)
        self.assertLess(max(map(abs, s[len(s) // 2:])), 50)


class A128(Both):
    model = 128

    def test_the_ay_sounds(self):
        for reg, v in ((0, 124), (1, 0), (7, 0x3E), (8, 15)):       # channel A: 1773450 / 16 / 124 = 894 Hz
            self.zx.port_out(0xFFFD, reg); self.zx.port_out(0xBFFD, v)
        got = []
        self.win.sound.play = got.append
        self.zx.run(50)
        s = memoryview(b''.join(got)).cast('h')
        hz = sum(1 for a, b in zip(s, s[1:]) if a < 0 <= b) / (len(s) / app.RATE)
        self.assertAlmostEqual(hz, 894, delta=12)


@unittest.skipUnless(os.environ.get('NEXT_CARD'), "needs $NEXT_CARD, a card with the Next's distribution")
class ANext(Both):
    def setUp(self):
        self.zx = app.LiveNext(os.environ['NEXT_CARD'])
        self.door = app.Door(PORT, anybody=True)
        self.win = app.Window(self.zx, 'test', 1, False, self.door)
        self.zx.fps = 1e9
        self.zx.run(300)

    def test_a_key_does_what_it_says(self):
        def words():                                       # the bitmap, which is where NextZXOS writes
            return bytes(self.zx.n.bram5[:0x1800])
        welcome = words()
        self.zx.run(20)
        self.assertEqual(words(), welcome, 'it should be waiting')
        self.key(ord('z'), frames=6); self.zx.run(60)
        self.assertEqual(words(), welcome, 'Z should do nothing here')     # (every key at once would)
        self.key(ord(' '), frames=6); self.zx.run(200)
        self.assertNotEqual(words(), welcome, 'SPACE starts NextZXOS')

    def words(self):                                       # the bitmap, which is where NextZXOS writes
        return bytes(self.zx.n.bram5[:0x1800])

    def test_the_buttons_on_its_side(self):
        CMD, F4, F9, F10 = sdl.KMOD_GUI, 0x4000003D, 0x40000042, 0x40000043
        said = lambda: self.win.said
        welcome = self.words()
        self.key(ord(' '), frames=6); self.zx.run(200)
        menu = self.words()
        self.assertNotEqual(menu, welcome)
        for sym, mod in ((ord('9'), CMD), (F9, 0)):        # NMI: NextZXOS's own menu, on top of whatever's there
            self.key(sym, mod); self.zx.run(60)
            self.assertEqual(said(), 'NMI')
            nmi = self.words()
            self.assertNotIn(nmi, (menu, welcome))
            self.key(ord(' '), frames=6); self.zx.run(60)  # (SPACE is BREAK there: back again)
            self.assertEqual(self.words(), menu)
        for sym, mod in ((ord('0'), CMD), (F10, 0)):       # DRIVE is esxDOS's: NextZXOS turns it off as it starts
            self.key(sym, mod); self.zx.run(60)
            self.assertEqual(said(), 'DRIVE: nothing here is using it')
            self.assertEqual(self.words(), menu)
        self.zx.n.nr_write(6, self.zx.n.nr_peek(6) | 0x10)     # and somebody who wants it gets it
        self.zx.n.button('drive')
        self.assertTrue(self.zx.n.run_until_pc(0x0066))
        for sym, name in ((ord('4'), 'reset'), (ord('1'), 'hard reset')):
            self.key(sym, CMD); self.zx.run(300)
            self.assertEqual((said(), self.words()), (name, welcome))
            self.key(ord(' '), frames=6); self.zx.run(200)
            self.assertNotEqual(self.words(), welcome)
        self.assertTrue(self.door.open)                    # F4 is still the door, whatever the machine
        self.key(F4); self.zx.run(100)
        self.assertFalse(self.door.open)
        self.assertNotEqual(self.words(), welcome)

    def test_a_hard_reset_mends_what_a_soft_one_cannot(self):
        welcome = self.words()
        for a in range(0x0000, 0x4000, 7):                 # its first ROM, spoiled
            self.zx.n.sram[a] ^= 0x55
        self.key(ord('4'), sdl.KMOD_GUI); self.zx.run(300)
        self.assertNotEqual(self.words(), welcome)
        self.key(ord('1'), sdl.KMOD_GUI); self.zx.run(300)
        self.assertEqual(self.words(), welcome)

    def test_the_door_offers_what_a_next_has(self):
        def visit(d):
            offers, got = d.hello['offers'], {}
            for call, args in (('heard', ()), ('load_sna', (b'',)), ('snow', ()), ('button', ('fire',))):
                try:
                    got[call] = getattr(d, call)(*args)
                except Exception as e:
                    got[call] = str(e)
            return offers, got, d.button('NMI')
        offers, got, said = self.calling(visit)
        self.assertIn('button', offers)
        self.assertNotIn('heard', offers)
        for call in ('heard', 'load_sna', 'snow'):
            self.assertIn("doesn't offer", got[call])
        self.assertIn('NMI', got['button'])                # (which ones there are)
        self.assertEqual((said, self.win.said), ('NMI', 'Fern pressed NMI'))

    def test_the_roms_are_the_cards_own(self):
        # a card whose ROM differs, and an OMSE_AI_NEXT_ROMS that would disagree: the machine must have the card's
        import shutil
        sys.path.insert(0, str(ROOT / 'tools'))
        from mkfat import Volume
        d = Path(tempfile.mkdtemp())
        mine = d / 'mine.img'
        shutil.copy(os.environ['NEXT_CARD'], mine)
        vol = Volume(mine)
        files = {e.display: vol.read_file(e) for e in vol.listing(vol.lookup('machines/next')) if not e.is_dir}
        name = next(k for k in files if k.lower() == 'ennextzx.rom')
        rom, mark = bytearray(files[name]), b'Garry Lancaster'
        self.assertIn(mark, rom)
        rom = rom.replace(mark, b'a different ROM')
        (d / name).write_bytes(rom)
        subprocess.run([sys.executable, str(ROOT / 'tools' / 'mkfat.py'), 'put', '--replace', '--lfn', str(mine), str(d / name), 'machines/next'],
                       check=True, capture_output=True)
        was = os.environ.get('OMSE_AI_NEXT_ROMS')
        try:
            other = d / 'other'
            other.mkdir()
            for k, v in files.items():
                (other / k).write_bytes(v)
            os.environ['OMSE_AI_NEXT_ROMS'] = str(other)
            zx = app.LiveNext(str(mine))
            self.assertEqual(zx.roms_from, 'the card')
            self.assertIn(b'a different ROM', bytes(zx.n.sram))
            self.assertNotIn(mark, bytes(zx.n.sram))
            said = app.LiveNext(str(mine), roms=str(other))         # unless somebody says so
            self.assertIn(mark, bytes(said.n.sram))
        finally:
            os.environ.pop('OMSE_AI_NEXT_ROMS')
            if was:
                os.environ['OMSE_AI_NEXT_ROMS'] = was

    def test_the_picture_and_the_sound(self):
        self.zx.run(1)
        w, h, px = self.zx.n.frame9()
        wide = lambda v: v << 5 | v << 2 | v >> 1
        want = b''.join(bytes((wide(c & 7), wide(c >> 3 & 7), wide(c >> 6), 255)) for c in px)
        self.assertEqual(self.win.shown, want)
        self.assertGreater(len(set(px)), 5)
        got = b''.join(self.win.sound.frame(self.zx) for _ in range(50) if not self.zx.n.run_frames(1))
        self.assertAlmostEqual(len(got) / 4 / 48000, 1.0, delta=0.02)


class ComingBack(Both):
    def test_where_you_were(self):
        self.zx.type('10 REM where I was\n')
        app.LAST = Path(tempfile.mkdtemp()) / 'deep' / 'last.sna'
        app.keep(self.zx)
        self.zx.type('NEW\n'); self.zx.run(150)
        self.assertNotIn('REM', self.zx.screen_text())
        app.open_file(self.zx, app.LAST, self.win)
        self.zx.run(3)
        self.assertIn('REM where I was', self.zx.screen_text())


class TheFern(Both):
    def test_it_snows_until_a_key(self):
        app.open_file(self.zx, ROOT / 'examples' / 'fern-in-the-snow.sna', self.win)
        before = self.zx.snowed
        self.zx.run(50)
        self.assertGreater(self.zx.snowed - before, 10000)
        self.assertIn(bytes([6]), self.win.strip())        # the machine's news: snow, and then not
        self.key(ord('f'))
        self.zx.run(150)
        self.assertIn('1982', self.zx.screen_text())
        self.win.snow_until = 0
        self.assertNotIn(bytes([6]), self.win.strip())


if __name__ == '__main__':
    unittest.main()
