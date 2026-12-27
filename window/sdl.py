"""sdl.py: the few pieces of SDL2 a window needs, through ctypes, so there's nothing to pip install."""
import ctypes
import ctypes.util
import os
import sys

P, I, U32, U8 = ctypes.c_void_p, ctypes.c_int, ctypes.c_uint32, ctypes.c_uint8
QUIT, WINDOWEVENT, KEYDOWN, KEYUP, TEXTINPUT, DROPFILE = 0x100, 0x200, 0x300, 0x301, 0x303, 0x1000
BUTTONDOWN, BUTTONUP = 0x401, 0x402
EXPOSED, FOCUS_GAINED, FOCUS_LOST, CLOSE = 3, 12, 13, 14
KMOD_SHIFT, KMOD_CTRL, KMOD_GUI = 0x0003, 0x00C0, 0x0C00


class Spec(ctypes.Structure):
    _fields_ = [('freq', I), ('format', ctypes.c_uint16), ('channels', U8), ('silence', U8), ('samples', ctypes.c_uint16),
                ('padding', ctypes.c_uint16), ('size', U32), ('callback', P), ('userdata', P)]


class Rect(ctypes.Structure):
    _fields_ = [('x', I), ('y', I), ('w', I), ('h', I)]


def load():
    names = [os.environ.get('SDL2_LIB'), '/opt/homebrew/lib/libSDL2.dylib', '/usr/local/lib/libSDL2.dylib',
             ctypes.util.find_library('SDL2'), ctypes.util.find_library('SDL2-2.0')]
    lib = None
    for n in filter(None, names):
        try:
            lib = ctypes.CDLL(n)
            break
        except OSError:
            continue
    if lib is None:
        sys.exit('This needs SDL2. On a Mac: brew install sdl2. On Debian or Ubuntu: sudo apt install libsdl2-2.0-0.')
    S = ctypes.c_char_p
    for name, args, res in [
            ('SDL_Init', [U32], I), ('SDL_Quit', [], None), ('SDL_GetError', [], S), ('SDL_SetHint', [S, S], I),
            ('SDL_CreateWindow', [S, I, I, I, I, U32], P), ('SDL_SetWindowTitle', [P, S], None),
            ('SDL_DestroyWindow', [P], None),
            ('SDL_CreateRenderer', [P, I, U32], P), ('SDL_RenderSetLogicalSize', [P, I, I], I),
            ('SDL_CreateTexture', [P, U32, I, I, I], P), ('SDL_UpdateTexture', [P, P, ctypes.c_char_p, I], I),
            ('SDL_RenderClear', [P], I), ('SDL_RenderCopy', [P, P, P, P], I), ('SDL_RenderPresent', [P], None),
            ('SDL_PollEvent', [P], I), ('SDL_PushEvent', [P], I), ('SDL_Delay', [U32], None), ('SDL_free', [P], None),
            ('SDL_OpenAudioDevice', [S, I, P, P, I], U32), ('SDL_PauseAudioDevice', [U32, I], None),
            ('SDL_QueueAudio', [U32, P, U32], I), ('SDL_GetQueuedAudioSize', [U32], U32),
            ('SDL_ClearQueuedAudio', [U32], None), ('SDL_CloseAudioDevice', [U32], None),
            ('SDL_StartTextInput', [], None), ('SDL_GetWindowID', [P], U32), ('SDL_RaiseWindow', [P], None),
            ('SDL_SetRenderDrawBlendMode', [P, I], I), ('SDL_SetRenderDrawColor', [P, U8, U8, U8, U8], I),
            ('SDL_RenderFillRect', [P, P], I), ('SDL_RenderReadPixels', [P, P, U32, P, I], I), ('SDL_DestroyRenderer', [P], None)]:
        f = getattr(lib, name)
        f.argtypes, f.restype = args, res
    return lib


class Event:
    """One SDL_Event, read by its offsets (SDL2's headers fix them)."""

    def __init__(self):
        self.raw = (ctypes.c_uint8 * 64)()

    def _at(self, off, kind):
        return kind.from_buffer(self.raw, off).value

    type = property(lambda s: s._at(0, U32))
    window = property(lambda s: s._at(8, U32))
    window_event = property(lambda s: s._at(12, U8))
    x = property(lambda s: s._at(20, I))
    y = property(lambda s: s._at(24, I))
    repeat = property(lambda s: s._at(13, U8))
    scancode = property(lambda s: s._at(16, I))
    sym = property(lambda s: s._at(20, I))
    mod = property(lambda s: s._at(24, ctypes.c_uint16))
    file_ptr = property(lambda s: s._at(8, P))
    text = property(lambda s: bytes(s.raw[12:44]).split(b'\0')[0].decode('utf-8', 'replace'))

    @classmethod
    def key(cls, down, sym, mod=0):
        """A made-up key event, for the tests."""
        e = cls()
        U32.from_buffer(e.raw, 0).value = KEYDOWN if down else KEYUP
        I.from_buffer(e.raw, 20).value = sym
        ctypes.c_uint16.from_buffer(e.raw, 24).value = mod
        return e

    @classmethod
    def typed(cls, c):
        """And what the system says a key typed."""
        e = cls()
        U32.from_buffer(e.raw, 0).value = TEXTINPUT
        e.raw[12:12 + len(c.encode())] = c.encode()
        return e
