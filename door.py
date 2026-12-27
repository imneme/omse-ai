#!/usr/bin/env python3
"""door.py: the other door of a Spectrum somebody has open in a window (./omse; docs/window.md).

In Python it's the Speccy class, by the same names, on their machine, at its own speed:

    from door import Door
    zx = Door('Fern')                  # knocks: they see your name, and let you in
    zx.say('May I?')                   # words under their picture
    zx.type('PRINT 6*7\\n')             # they see it typed
    print(zx.screen_text())
    zx.shot('now.png')

and as commands: door.py --as Fern  look | creak | person | screen | shot FILE | type TEXT | say TEXT | load FILE | button NAME
| heard | report | resume

`look` waits until the person says "look!" (Cmd+L), then says where the machine stopped and saves the picture, so run in
the background it's a doorbell. You knock once: being let in gives you a key, good until that window closes, and it's
kept in ~/.omse/keys.json for the next command.
"""
import argparse
import base64
import json
import os
import socket
import struct
import sys
import zlib
from pathlib import Path

PORT = 4882                                                # (4884, if they've invited the machine you're on)
KEYS = Path(os.environ.get('OMSE_KEYS', Path.home() / '.omse' / 'keys.json'))
VALUES = {'pc', 'frame', 'seconds', 'border', 'snowed', 'stalled', 'model', 'tape_playing'}


def _pack(v):
    if isinstance(v, (bytes, bytearray)):
        return {'$b': base64.b64encode(bytes(v)).decode()}
    return [_pack(x) for x in v] if isinstance(v, (list, tuple)) else v


def _unpack(v):
    if isinstance(v, dict):
        return base64.b64decode(v['$b']) if set(v) == {'$b'} else {k: _unpack(x) for k, x in v.items()}
    return [_unpack(x) for x in v] if isinstance(v, list) else v


def _keys():
    try:
        return dict(json.loads(KEYS.read_text()))
    except (OSError, ValueError):
        return {}


def _keep(port, key):
    """The key we were let in with, where only we can read it. (If it can't be kept, we knock again next time.)"""
    try:
        keys = {**_keys(), str(port): key}
        KEYS.parent.mkdir(parents=True, exist_ok=True)
        KEYS.unlink(missing_ok=True)
        with open(os.open(KEYS, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as f:
            json.dump(keys, f)
    except OSError:
        pass


class DoorError(RuntimeError):
    pass


class Door:
    def __init__(self, name, port=None, timeout=None):
        """Knock, as `name`, and wait to be let in (for `timeout` seconds, if you say so; and then for any answer)."""
        port = int(port or os.environ.get('OMSE_DOOR', PORT))
        try:
            self._s = socket.create_connection(('127.0.0.1', port), timeout=10)
        except OSError as e:
            raise DoorError(f'nobody has a Spectrum open here ({e.strerror or e})') from None
        self._s.settimeout(timeout)
        self._f = self._s.makefile('rb')
        self.hello = self._call('hello', name, key=_keys().get(str(port)))
        if self.hello.get('key'):
            _keep(port, self.hello.pop('key'))

    def _call(self, call, *args, **kw):
        try:
            self._s.sendall(json.dumps({'call': call, 'args': _pack(args), 'kw': kw}).encode() + b'\n')
            line = self._f.readline()
        except OSError as e:
            raise DoorError(str(e)) from None
        if not line:
            raise DoorError('the window was closed, or the door was shut')
        r = json.loads(line)
        if 'error' in r:
            raise DoorError(r['error'])
        return _unpack(r['ok'])

    def __getattr__(self, name):
        if name.startswith('_'):
            raise AttributeError(name)
        if name in VALUES:
            return self._call(name)
        return lambda *a, **kw: self._call(name, *a, **kw)

    def look(self):
        """Wait for the person to say look!, and hear where they stopped."""
        return self._call('look')

    def person(self):
        """Is anybody in the chair? {'last_key': seconds since they pressed one, or None; 'in_front': whether the window has
        the keyboard; 'holding': the Spectrum keys down now}"""
        return self._call('person')

    def creak(self):
        """Wait until the chair creaks: the next key that goes down on their side. Then what person() says."""
        return self._call('creak')

    def screen_text(self, udg_as=None):
        """The words on the screen. A UDG comes as its own letter in a circle (the first is \u24b6), which udgs() can draw."""
        return self._call('screen_text', udg_as=udg_as)

    def udgs(self, text=None):
        """What the UDGs look like: {'\u24b6': eight rows of '#' and '.'}, for those in `text` (or on the screen now)."""
        text = self.screen_text() if text is None else text
        data = self.read(self.peek16(23675), 21 * 8)
        return {chr(0x24B6 + n): [format(b, '08b').replace('0', '.').replace('1', '#') for b in data[8 * n:8 * n + 8]]
                for n in range(21) if chr(0x24B6 + n) in text}

    def insert_tape(self, tap):
        return self._call('insert_tape', tap if isinstance(tap, bytes) else Path(tap).read_bytes())

    def load_tap(self, tap, **kw):
        return self._call('load_tap', tap if isinstance(tap, bytes) else Path(tap).read_bytes(), **kw)

    def load_sna(self, sna):
        return self._call('load_sna', sna if isinstance(sna, bytes) else Path(sna).read_bytes())

    def shot(self, path, scale=2):
        """The picture as it is now, as a PNG on this side."""
        data, w, h = self._call('rgb')
        rows, wide = [], max(1, scale * 352 // w)           # (a Next's pixels are half as wide)
        for y in range(h):
            row = data[3 * y * w:3 * (y + 1) * w]
            if wide > 1:
                row = b''.join(row[k:k + 3] * wide for k in range(0, len(row), 3))
            rows += [b'\0' + row] * scale
        w = w * wide // scale

        def chunk(kind, body):
            return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body))
        Path(path).write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w * scale, h * scale, 8, 2, 0, 0, 0))
                               + chunk(b'IDAT', zlib.compress(b''.join(rows))) + chunk(b'IEND', b''))
        return path

    def close(self):
        self._s.close()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def main():
    a = argparse.ArgumentParser(description='The other door of a Spectrum somebody has open.')
    a.add_argument('--as', dest='name', default=os.environ.get('OMSE_NAME', 'somebody'), help='your name')
    a.add_argument('--port', type=int, help=f'theirs, if it isn\'t {PORT}')
    a.add_argument('what', choices='look creak person screen shot type say load button heard report resume'.split())
    a.add_argument('rest', nargs='?')
    o = a.parse_args()
    try:
        with Door(o.name, o.port) as zx:
            if o.what == 'look':
                where = zx.look()
                out = o.rest or 'look.png'
                zx.shot(out)
                print(f"look! frame {where['frame']}, {where['seconds']} s in, PC {where['pc']:04X}h. Picture: {out}. It's paused: resume when you're both done.")
                print(zx.screen_text().rstrip())
            elif o.what in ('person', 'creak'):
                p = zx.person() if o.what == 'person' else zx.creak()
                ago = p['last_key']
                print('No key has been pressed yet.' if ago is None else f'A key went down {ago:.0f} seconds ago.' if ago >= 1 else 'A key just went down.',
                      'The window is in front.' if p['in_front'] else 'The window is behind something.')
            elif o.what == 'screen':
                text = zx.screen_text().rstrip()
                print(text)
                for ch, rows in zx.udgs(text).items():
                    print(f'\n{ch} is drawn as\n  ' + '\n  '.join(rows))
            elif o.what == 'shot':
                print(zx.shot(o.rest or 'now.png'))
            elif o.what == 'type':
                zx.type((o.rest or '').encode().decode('unicode_escape'))
            elif o.what == 'say':
                zx.say(o.rest or '')
            elif o.what == 'load':
                (zx.load_sna if o.rest.lower().endswith('.sna') else zx.load_tap)(o.rest)
            elif o.what == 'button':
                print(zx.button(o.rest or ''))
            elif o.what == 'heard':
                for ago, long, hz in zx.heard(10):
                    print(f'{ago:6.2f} s ago  {long:5.2f} s  {hz:7.1f} Hz')
            elif o.what == 'report':
                print(zx.report())
            elif o.what == 'resume':
                zx.resume()
    except DoorError as e:
        sys.exit(str(e))


if __name__ == '__main__':
    main()
