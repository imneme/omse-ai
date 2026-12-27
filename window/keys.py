"""keys.py: the person's keyboard, as the Spectrum's.

The idea is OMSE's, Melissa O'Neill's emulator: you type as you always do, and it does the right thing.

- Ctrl is SYMBOL SHIFT, and Alt (Option) is CAPS SHIFT, for when you want the Spectrum's own keys.
- Shift types what's printed on your keycap, whatever a Spectrum has to do to type it. By itself it's CAPS SHIFT.
- So does every other key: the arrows, Backspace, Caps Lock, Esc (BREAK), Tab (both shifts) and the punctuation.

What's on the keycap is whatever the system says the key typed, so it's right for any layout. Everything's done with
the Spectrum's keys: a character that needs extended mode ({, say) is both shifts and then its key, one after the other,
and anything typed meanwhile waits its turn.
"""
from collections import deque

CAPS, SYMBOL = 'CS', 'SS'
L_SHIFT, R_SHIFT, L_CTRL, R_CTRL, L_ALT, R_ALT = 0x400000E1, 0x400000E5, 0x400000E0, 0x400000E4, 0x400000E2, 0x400000E6
SHIFTS = {L_SHIFT: CAPS, R_SHIFT: CAPS, L_ALT: CAPS, R_ALT: CAPS, L_CTRL: SYMBOL, R_CTRL: SYMBOL}
MOD_SHIFT, MOD_CTRL, MOD_L_ALT, MOD_R_ALT = 0x0003, 0x00C0, 0x0100, 0x0200

KEYS = {0x0D: ['ENTER'], 0x40000058: ['ENTER'], 0x20: ['SPACE'], 0x08: [CAPS, '0'], 0x7F: [CAPS, '0'],
        0x1B: [CAPS, 'SPACE'], 0x09: [CAPS, SYMBOL], 0x40000039: [CAPS, '2'],
        0x40000050: [CAPS, '5'], 0x40000051: [CAPS, '6'], 0x40000052: [CAPS, '7'], 0x4000004F: [CAPS, '8']}
WITH_SYMBOL = {'!': '1', '@': '2', '#': '3', '$': '4', '%': '5', '&': '6', "'": '7', '(': '8', ')': '9', '_': '0',
               '<': 'R', '>': 'T', ';': 'O', '"': 'P', '^': 'H', '-': 'J', '+': 'K', '=': 'L', ':': 'Z', '\u00a3': 'X',
               '?': 'C', '/': 'V', '*': 'B', ',': 'N', '.': 'M'}
EXTENDED = {'[': 'Y', ']': 'U', '~': 'A', '|': 'S', '\\': 'D', '{': 'F', '}': 'G', '\u00a9': 'P'}
# for a system that doesn't say what a key typed: the shifted characters of a US keyboard
US_SHIFTED = dict(zip("1234567890-=[]\\;',./`", '!@#$%^&*()_+{}|:"<>?~'))

HOLD = 2        # frames a key stays down at least, so the ROM's scan can't miss a quick one
STEP = 3        # and in a sequence, where each has to be noticed, and then the letting go
PATIENCE = 2    # frames to wait to be told what a key typed
MEMORY = 6      # frames the ROM needs to see a key up, before it'll take it as pressed again


class Held:
    def __init__(self, keys, alone):
        self.keys, self.alone = keys, alone    # alone: these keys and no held shift, which has done its work
        self.since, self.let_go = None, False  # the first frame it was down in, and whether the person has let go


class Keyboard:
    """What the person is holding down, as Spectrum keys."""

    def __init__(self):
        self.let_go()

    def let_go(self):
        self.shifts = {}                       # keycode -> CS or SS
        self.held = {}                         # keycode -> Held
        self.steps = deque()                   # still to come, in order: [keys, frames, the frame it began, keycode, Held]
        self.waiting = None                    # (keycode, modifiers, frame): a key that hasn't said what it typed
        self.last_down = {}                    # Spectrum key -> the last frame it was down in
        self.typing, self.now = False, 0       # is it the ROM that's listening? and the frame it is

    # what happens at the person's keyboard
    def down(self, sym, mod, frame):
        """A key goes down. False if it's no key of ours."""
        self.settle()
        if sym in SHIFTS:
            self.shifts[sym] = SHIFTS[sym]
            return True
        if sym in KEYS:
            self.press(sym, KEYS[sym], len(KEYS[sym]) > 1)
            return True
        letter = 0 < sym < 128 and chr(sym).isalpha()
        digit = 0 < sym < 128 and chr(sym).isdigit()       # (so a French keyboard calls the key that types ")
        if mod & (MOD_CTRL | MOD_L_ALT) or letter and not mod & MOD_R_ALT:
            if not (letter or digit):
                return False
            self.press(sym, [chr(sym).upper()], False)     # the Spectrum's own key, with whatever shifts are held
            return True
        self.waiting = sym, mod, frame         # the rest depends on the layout: the next event says
        return True

    def text(self, c):
        """The character the last key typed, by the system's reckoning."""
        if self.waiting:
            (sym, mod, _), self.waiting = self.waiting, None
            self.type(sym, c) or self.guess(sym, mod)

    def up(self, sym):
        if self.waiting and self.waiting[0] == sym:
            self.settle()
        self.shifts.pop(sym, None)
        for h in [self.held.get(sym)] + [s[4] for s in self.steps if s[3] == sym]:
            if h:
                h.let_go = True

    # a picture of the keyboard, clicked
    def click(self, name):
        """A Spectrum key, by its name. The shifts stay down until the next key goes down with them; the two together
        are extended mode, and then they're let go."""
        if name in (CAPS, SYMBOL):
            if self.shifts.pop(('click', name), None):
                return
            self.shifts['click', name] = name
            if ('click', CAPS) in self.shifts and ('click', SYMBOL) in self.shifts:
                self.steps += [[[CAPS, SYMBOL], STEP, None, None, None], [[], STEP, None, None, None]]
                self.unshift()
        else:
            shifts = [n for n in (CAPS, SYMBOL) if ('click', n) in self.shifts]
            self.unshift()
            self.press('click', shifts + [name], bool(shifts))

    def unshift(self):
        self.shifts = {k: v for k, v in self.shifts.items() if not isinstance(k, tuple)}

    # what it comes to
    def settle(self):
        """The key that's waiting has waited long enough."""
        if self.waiting:
            (sym, mod, _), self.waiting = self.waiting, None
            self.guess(sym, mod)

    def guess(self, sym, mod):
        if 0 < sym < 128:
            c = chr(sym)
            if c.isalnum() and mod & MOD_R_ALT:            # (no character of its own there: so it's CAPS SHIFT)
                self.press(sym, [c.upper()], False)
            else:
                self.type(sym, US_SHIFTED.get(c, c) if mod & MOD_SHIFT else c)

    def type(self, sym, c):
        """Press what a Spectrum needs to type c. False if it can't."""
        if c in EXTENDED:
            for keys, frames in (([CAPS, SYMBOL], STEP), ([], STEP), ([SYMBOL, EXTENDED[c]], STEP), ([], STEP)):
                self.steps.append([keys, frames, None, None, None])
        elif c in WITH_SYMBOL:
            self.press(sym, [SYMBOL, WITH_SYMBOL[c]], True)
        elif c.isascii() and c.isalnum():
            self.press(sym, [CAPS, c] if c.isupper() else [c.upper()], True)
        else:
            return False
        return True

    def press(self, sym, keys, alone):
        h = Held(keys, alone)
        if self.typing:                        # the second l of hello: the ROM would think it was still the first
            before = next((s[0] for s in reversed(self.steps) if s[0]), None)
            gap = MEMORY - (self.now - self.last_down.get(keys[-1], -MEMORY)) if before is None else \
                MEMORY if keys[-1] in before else 0
            if gap > 0:
                self.steps.append([[], gap, None, None, None])
        if self.steps:                         # its turn will come
            shifts = [] if alone else sorted(set(self.shifts.values()))
            self.steps.append([keys + shifts, STEP, None, sym, h])
        else:
            self.held[sym] = h

    def names(self, frame, typing=False):
        """The Spectrum keys that are down in this frame. typing: the ROM's reading them, so a key pressed twice running
        needs its time between. (A game that reads them itself gets everything at once.)"""
        self.now, self.typing = frame, typing
        out = self.down_now(frame)
        self.last_down.update(dict.fromkeys(out, frame))
        return out

    def down_now(self, frame):
        if self.waiting and frame - self.waiting[2] >= PATIENCE:
            self.settle()
        while self.steps:
            keys, frames, began, sym, h = self.steps[0]
            if began is None:
                self.steps[0][2] = began = frame
            if frame - began < frames:
                return set(keys)
            self.steps.popleft()
            if h and not h.let_go:
                h.since = began
                self.held[sym] = h
        for sym in [s for s, h in self.held.items() if h.let_go and h.since is not None and frame - h.since >= HOLD]:
            del self.held[sym]
        out = set() if any(h.alone for h in self.held.values()) else set(self.shifts.values())
        for h in self.held.values():
            if h.since is None:
                h.since = frame
            out.update(h.keys)
        return out
