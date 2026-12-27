"""picture.py: the Spectrum's keyboard, in a window of its own (Cmd+K), with the keys lighting as they go down.

The picture is Melissa O'Neill's: she drew it, after the Sinclair ZX Spectrum's own. The person's keys light yellow and a
visitor's cyan, and both fade slowly enough to follow, so when somebody types a { you can see how a Spectrum does it. A
click presses a key. The shifts stay down until the next key, or until they're clicked again.
"""
import ctypes
from pathlib import Path

W, H = 1462, 604
KEY_W, KEY_H = 94, 69
ROWS = [(84, '1234567890', (43, 175, 307, 439, 571, 703, 835, 965, 1095, 1223)),                  # each row's top, and where
        (218, 'QWERTYUIOP', (111, 243, 375, 507, 639, 771, 903, 1033, 1165, 1293)),               # its keys begin, measured
        (350, 'ASDFGHJKL', (151, 283, 415, 547, 679, 811, 943, 1075, 1203)),
        (484, 'ZXCVBNM', (215, 347, 479, 611, 743, 875, 1007))]
KEYS = {k: (x, y, KEY_W, KEY_H) for y, row, xs in ROWS for k, x in zip(row, xs)}
KEYS.update({'CS': (59, 484, 116, 69), 'SS': (1137, 484, 94, 69), 'SPACE': (1267, 484, 158, 69), 'ENTER': (1331, 350, 94, 69)})
PERSON, VISITOR = (255, 220, 40), (0, 230, 230)
FADE = 14                                                  # frames a key takes to go out


def key_at(x, y):
    """The key at a place in the picture, or None."""
    return next((k for k, (kx, ky, w, h) in KEYS.items() if kx <= x < kx + w and ky <= y < ky + h), None)


class KeyboardPicture:
    def __init__(self, sd, rect, scale=0.75):
        from PIL import Image
        self.sd, self.rect, self.glow, self.stale = sd, rect, {}, True
        self.win = sd.SDL_CreateWindow(b'The keyboard', 0x2FFF0000, 0x2FFF0000, int(W * scale), int(H * scale), 0x20 | 0x2000)
        self.ren = sd.SDL_CreateRenderer(self.win, -1, 0) if self.win else None
        if not self.ren:
            raise OSError('SDL: ' + sd.SDL_GetError().decode())
        self.id = sd.SDL_GetWindowID(self.win)
        sd.SDL_SetHint(b'SDL_RENDER_SCALE_QUALITY', b'1')  # (smooth: it's a drawing)
        self.tex = sd.SDL_CreateTexture(self.ren, 0x16362004, 0, W, H)
        sd.SDL_SetHint(b'SDL_RENDER_SCALE_QUALITY', b'0')
        r, g, b = Image.open(Path(__file__).with_name('keyboard.jpg')).convert('RGB').split()
        sd.SDL_UpdateTexture(self.tex, None, Image.merge('RGBA', (b, g, r, Image.new('L', (W, H), 255))).tobytes(), W * 4)
        sd.SDL_RenderSetLogicalSize(self.ren, W, H)
        sd.SDL_SetRenderDrawBlendMode(self.ren, 1)

    def lit(self, person, visitor):
        """What's lit now, a frame on from the last time: {(key, whose colour): how brightly, 0 to 1}"""
        now = {(k, c): 1.0 for keys, c in ((person, PERSON), (visitor, VISITOR)) for k in keys if k in KEYS}
        for k, v in self.glow.items():
            if k not in now and v > 1 / FADE:
                now[k] = v - 1 / FADE
        self.stale |= now != self.glow
        self.glow = now
        return now

    def draw(self, person, visitor):
        lit, sd = self.lit(person, visitor), self.sd
        if not self.stale:
            return
        sd.SDL_RenderCopy(self.ren, self.tex, None, None)
        for (k, colour), v in lit.items():
            sd.SDL_SetRenderDrawColor(self.ren, *colour, int(150 * v))
            sd.SDL_RenderFillRect(self.ren, ctypes.byref(self.rect(*KEYS[k])))
        sd.SDL_RenderPresent(self.ren)
        self.stale = False

    def close(self):
        self.sd.SDL_DestroyRenderer(self.ren)
        self.sd.SDL_DestroyWindow(self.win)
