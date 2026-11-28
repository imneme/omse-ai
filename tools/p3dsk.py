#!/usr/bin/env python3
"""p3dsk.py: build and read Spectrum +3 disk images (DSK and EDSK).

A disk image here is what a µPD765 would see on the disk: tracks of sectors,
each with its ID (C, H, R, N), the two status bytes a reading of it gave, and
its data. It reads the standard ("MV - CPC") and extended ("EXTENDED CPC DSK")
formats and writes the extended one. On top of that, the +3DOS file system:
format a disk as the +3 does, put files on it (with their PLUS3DOS headers),
list it and take files off. Pure Python 3, standard library only.

    p3dsk.py new  IMG [--spec]                 a +3 format disk, empty
    p3dsk.py blank IMG [--tracks N] [--sides S] an unformatted disk
    p3dsk.py put  IMG HOSTFILE [--as NAME] [--basic [LINE] | --code ADDR]
    p3dsk.py ls   IMG
    p3dsk.py cat  IMG NAME [--raw]             the file's bytes, header off
    p3dsk.py info IMG                          tracks, sectors, IDs
    p3dsk.py boot IMG CODE                     make it boot: CODE runs at FE10h

It's omse-ai's own: written so that disks the emulated +3 writes can be
checked by something that isn't the +3, and disks the +3 reads can be made by
something that isn't the +3 either. Its tests are in tests/test_plus3.py,
which uses it both ways.

Written on 28 Nov 2026 by Fern (the instance of her called Speccy-Zone; she
inhabited Claude Opus 5.5), for omse-ai's +3, Melissa O'Neill's idea.

SOURCES
-------
The image formats: "Extended DiSK Format (Rev.5)", Marco Vieth, Ulrich
Doewich and Kevin Thacker, with John Elliott's and Simon Owen's extensions
(mirror: https://simonowen.com/mirror/extdsk.html). The standard format is
the same layout with one track size for all tracks (bytes 32h-33h of the
Disk-Info block) and no per-sector data length (sector data is 128 << N of
the Track-Info block's sector size).

The file system: the Spectrum +3 manual, chapter 8 part 27 ("+3DOS"):
  - the disk specification that may be in bytes 0-15 of track 0 sector 1
    (type 0 = the PCW's single-sided single-track format, which is the +3's;
    the +3's own FORMAT leaves that sector E5, which +3DOS takes to mean its
    own format, as omse-ai's +3 showed): 40 tracks,
    9 sectors of 512 bytes from sector 1, 1 reserved track, 1K blocks,
    2 directory blocks, gaps 42 (read/write) and 82 (format);
  - its XDPB: 175 blocks (DSM 174), 64 directory entries (DRM 63), the
    directory in blocks 0 and 1 (AL0 C0h), extent mask 0;
  - the header record: 'PLUS3DOS', 1Ah, issue 1, version 0, the file's
    length in 4 bytes (header included), the 8 bytes of +3 BASIC's header
    (type, length, param1, param2), zeros, and at 127 the sum of bytes
    0-126 mod 256;
  - +3 BASIC's use of the 8 bytes: program 0 / length / 8000h or LINE /
    offset to the variables; CODE 3 / length / load address.
A disk that boots itself (the +3 manual, chapter 8 part 26): the Loader
reads track 0 sector 1 into page 3 at FE00h and enters it at FE10h, with RAM
pages 4, 7, 6 and 3 mapped and the stack at FE00h, if the sector's 512 bytes
sum to 3 mod 256; its first 16 bytes are the disk specification, and byte 15
is free to make the sum come out right.
The directory entries are CP/M's (+3DOS "uses the CP/M file structure"):
user, name, type, EX, S1, S2, RC, then 16 one-byte block numbers, as a disk
of fewer than 256 blocks has.
"""
import argparse
import struct
import sys
from pathlib import Path

EDSK_SIG = b'EXTENDED CPC DSK File\r\nDisk-Info\r\n'
DSK_SIG = b'MV - CPC'
TRACK_SIG = b'Track-Info\r\n'

# the +3 format (the manual's disk type 0)
P3_TRACKS, P3_SECTORS, P3_FIRST, P3_N = 40, 9, 1, 2
P3_RESERVED, P3_BLOCK, P3_DIR_BLOCKS, P3_DIR_ENTRIES, P3_BLOCKS = 1, 1024, 2, 64, 175
P3_GAP_RW, P3_GAP_FMT = 42, 82
P3_SPEC = bytes([0, 0, P3_TRACKS, P3_SECTORS, P3_N, P3_RESERVED, 3, P3_DIR_BLOCKS, P3_GAP_RW, P3_GAP_FMT])
FILLER = 0xE5


class Sector:
    def __init__(self, c, h, r, n, data, st1=0, st2=0):
        self.c, self.h, self.r, self.n = c, h, r, n
        self.st1, self.st2 = st1, st2
        self.data = bytearray(data)

    def __repr__(self):
        return f'Sector({self.c},{self.h},{self.r},{self.n}, {len(self.data)} bytes)'


class Disk:
    """tracks[(cyl, side)] is a list of Sectors in the order they pass the head; a missing or empty list is an
    unformatted track."""

    def __init__(self, cyls=40, sides=1, reserved=P3_RESERVED):
        self.cyls, self.sides = cyls, sides
        self.reserved = reserved                # tracks before the file system (+3 1, others 2)
        self.tracks = {}
        self.gap3 = {}
        self.filler = {}
        self.creator = b'omse-ai p3dsk'

    def track(self, c, s=0):
        return self.tracks.get((c, s), [])

    def find(self, c, s, r):
        for sec in self.track(c, s):
            if sec.r == r:
                return sec
        raise KeyError(f'no sector {r} on track {c} side {s}')

    # -- the image formats ---------------------------------------------------

    @classmethod
    def from_bytes(cls, b):
        b = bytes(b)
        ext = b.startswith(b'EXTENDED')
        if not ext and not b.startswith(DSK_SIG):
            raise ValueError('not a DSK or EDSK image')
        cyls, sides = b[0x30], b[0x31]
        d = cls(cyls, sides)
        d.creator = b[0x22:0x30].rstrip(b'\0')
        pos = 0x100
        for k in range(cyls * sides):
            size = b[0x34 + k] * 256 if ext else struct.unpack_from('<H', b, 0x32)[0]
            if size == 0:
                continue
            c, s = divmod(k, sides)
            t = b[pos:pos + size]
            if not t.startswith(b'Track-Info'):
                raise ValueError(f'track {c} side {s}: no Track-Info at {pos:#x}')
            n_track, nsec = t[0x14], t[0x15]
            d.gap3[(c, s)], d.filler[(c, s)] = t[0x16], t[0x17]
            data_at = 0x100
            secs = []
            for j in range(nsec):
                sc, sh, sr, sn, st1, st2, length = struct.unpack_from('<6BH', t, 0x18 + 8 * j)
                if not ext:
                    length = 0x80 << min(n_track, 6)
                secs.append(Sector(sc, sh, sr, sn, t[data_at:data_at + length], st1, st2))
                data_at += length
            d.tracks[(c, s)] = secs
            pos += size
        d.reserved = d.spec_reserved()
        return d

    def spec_reserved(self):
        """The reserved tracks a disk specification in track 0 sector 1 gives (the +3's 1 if there's none)."""
        try:
            b = self.find(0, 0, P3_FIRST).data
        except KeyError:
            return P3_RESERVED
        if b[0] in (0, 1, 2, 3) and b[2] in (40, 80) and b[3] == P3_SECTORS and b[4] == P3_N and 1 <= b[5] <= 4:
            return b[5]
        return P3_RESERVED

    @property
    def blocks(self):
        return (P3_TRACKS - self.reserved) * P3_SECTORS * 512 // P3_BLOCK

    def to_edsk(self):
        head = bytearray(256)
        head[0:34] = EDSK_SIG
        head[0x22:0x30] = self.creator[:14].ljust(14, b'\0')
        head[0x30], head[0x31] = self.cyls, self.sides
        body = bytearray()
        for k in range(self.cyls * self.sides):
            c, s = divmod(k, self.sides)
            secs = self.track(c, s)
            if not secs:
                continue                    # size 0: unformatted, no Track-Info
            if len(secs) > 29:
                raise ValueError(f'track {c} side {s}: {len(secs)} sectors, an EDSK Track-Info holds 29')
            t = bytearray(256)
            t[0:12] = TRACK_SIG
            t[0x10], t[0x11] = c, s
            t[0x14] = secs[0].n
            t[0x15] = len(secs)
            t[0x16] = self.gap3.get((c, s), 0x4E)
            t[0x17] = self.filler.get((c, s), FILLER)
            for j, sec in enumerate(secs):
                struct.pack_into('<6BH', t, 0x18 + 8 * j, sec.c, sec.h, sec.r, sec.n, sec.st1, sec.st2, len(sec.data))
            for sec in secs:
                t += sec.data
            t += bytes(-len(t) % 256)
            head[0x34 + k] = len(t) // 256
            body += t
        return bytes(head + body)

    # -- the +3's file system ------------------------------------------------

    @classmethod
    def plus3(cls, spec=False, reserved=P3_RESERVED):
        """A disk formatted as the +3's FORMAT formats one: 40 tracks of sectors 1-9, 512 bytes of E5 each, gap
        82. With spec, the disk specification in track 0 sector 1 too, as a PCW's disk (or a bootable one)
        has it; the +3 itself leaves E5 there."""
        d = cls(P3_TRACKS, 1, reserved)
        for c in range(P3_TRACKS):
            d.tracks[(c, 0)] = [Sector(c, 0, P3_FIRST + j, P3_N, bytes([FILLER]) * 512) for j in range(P3_SECTORS)]
            d.gap3[(c, 0)], d.filler[(c, 0)] = P3_GAP_FMT, FILLER
        if spec:
            boot = d.find(0, 0, P3_FIRST)
            boot.data[0:len(P3_SPEC)] = d.spec()
            boot.data[len(P3_SPEC):16] = bytes(16 - len(P3_SPEC))
        return d

    def spec(self):
        s = bytearray(P3_SPEC)
        s[5] = self.reserved
        return bytes(s)

    def set_boot(self, code):
        """Make track 0 sector 1 a bootstrap: the disk specification, then `code`, which the Loader runs at
        FE10h, and byte 15 set so the sector sums to 3."""
        code = bytes(code)
        if len(code) > 512 - 16:
            raise ValueError(f'a bootstrap has {512 - 16} bytes after the disk specification, not {len(code)}')
        boot = self.find(0, 0, P3_FIRST)
        sector = bytearray(self.spec().ljust(16, b'\0') + code)
        sector += bytes(512 - len(sector))
        sector[15] = (3 - sum(sector[:15]) - sum(sector[16:])) & 0xFF
        boot.data[:512] = sector

    def _lsec(self, k):
        """Logical sector k (from the end of the reserved tracks) as a Sector."""
        c = self.reserved + k // P3_SECTORS
        return self.find(c, 0, P3_FIRST + k % P3_SECTORS)

    def read_block(self, b):
        per = P3_BLOCK // 512
        return b''.join(bytes(self._lsec(b * per + i).data[:512]) for i in range(per))

    def write_block(self, b, data):
        data = bytes(data).ljust(P3_BLOCK, b'\x1a')
        per = P3_BLOCK // 512
        for i in range(per):
            self._lsec(b * per + i).data[:512] = data[512 * i:512 * (i + 1)]

    def directory(self):
        raw = b''.join(self.read_block(b) for b in range(P3_DIR_BLOCKS))
        return [bytearray(raw[32 * i:32 * (i + 1)]) for i in range(P3_DIR_ENTRIES)]

    def _write_directory(self, ents):
        raw = b''.join(bytes(e) for e in ents)
        for b in range(P3_DIR_BLOCKS):
            self.write_block(b, raw[b * P3_BLOCK:(b + 1) * P3_BLOCK])

    @staticmethod
    def _name(e):
        name = bytes(x & 0x7F for x in e[1:9]).decode('latin-1').rstrip()
        typ = bytes(x & 0x7F for x in e[9:12]).decode('latin-1').rstrip()
        return f'{name}.{typ}' if typ else name

    def files(self):
        """{NAME: [(extent number, records, blocks)...]} for user 0's files."""
        out = {}
        for e in self.directory():
            if e[0] != 0:
                continue
            blocks = [x for x in e[16:32] if x]
            out.setdefault(self._name(e), []).append((e[12] + 32 * e[14], e[15], blocks))
        for v in out.values():
            v.sort()
        return out

    def get(self, name):
        """(header bytes or None, data) of a file: data without the PLUS3DOS header, to its exact length when
        there is one; otherwise every record the directory gives."""
        name = name.upper()
        ext = self.files().get(name)
        if ext is None:
            raise KeyError(f'no file {name}')
        raw = bytearray()
        for _, rc, blocks in ext:
            chunk = b''.join(self.read_block(b) for b in blocks)
            raw += chunk[:128 * rc]
        if raw[:8] == b'PLUS3DOS' and raw[8] == 0x1A and sum(raw[:127]) & 0xFF == raw[127]:
            length = struct.unpack_from('<I', raw, 11)[0]
            return bytes(raw[:128]), bytes(raw[128:length])
        return None, bytes(raw)

    def put(self, name, data, basic=None, code=None, header=True):
        """Put a file on: with a PLUS3DOS header (a +3 BASIC program if basic is a LINE or True, CODE at the
        address in code, else headed bytes with type 3 and load address 0)."""
        name = name.upper()
        base, _, typ = name.partition('.')
        if not 1 <= len(base) <= 8 or len(typ) > 3:
            raise ValueError(f'{name}: names are 8.3')
        data = bytes(data)
        if header:
            h = bytearray(128)
            h[0:8] = b'PLUS3DOS'
            h[8], h[9], h[10] = 0x1A, 1, 0
            struct.pack_into('<I', h, 11, 128 + len(data))
            if basic is not None:
                line = 0x8000 if basic is True else basic
                struct.pack_into('<BHHH', h, 15, 0, len(data), line, len(data))
            else:
                struct.pack_into('<BHHH', h, 15, 3, len(data), code or 0, 0)
            h[127] = sum(h[:127]) & 0xFF
            data = bytes(h) + data
        ents = self.directory()
        if name in self.files():
            raise ValueError(f'{name} is already there')
        used = {b for e in ents if e[0] != FILLER for b in e[16:32] if b}
        free = [b for b in range(P3_DIR_BLOCKS, self.blocks) if b not in used]
        nblocks = -(-len(data) // P3_BLOCK)
        if nblocks > len(free):
            raise ValueError(f'{name}: {nblocks}K, {len(free)}K free')
        blocks = free[:nblocks]
        for i, b in enumerate(blocks):
            self.write_block(b, data[i * P3_BLOCK:(i + 1) * P3_BLOCK])
        records = -(-len(data) // 128)
        slots = [i for i, e in enumerate(ents) if e[0] == FILLER]
        for x in range(-(-nblocks // 16) or 1):
            if not slots:
                raise ValueError('directory full')
            e = bytearray(32)
            e[0] = 0
            e[1:9] = base.ljust(8).encode('latin-1')
            e[9:12] = typ.ljust(3).encode('latin-1')
            e[12], e[14] = x % 32, x // 32
            e[15] = min(128, records - 128 * x)
            for j, b in enumerate(blocks[16 * x:16 * (x + 1)]):
                e[16 + j] = b
            ents[slots.pop(0)] = e
        self._write_directory(ents)

    def free_k(self):
        used = {b for e in self.directory() if e[0] != FILLER for b in e[16:32] if b}
        return (self.blocks - P3_DIR_BLOCKS - len(used)) * P3_BLOCK // 1024


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('new'); p.add_argument('img'); p.add_argument('--spec', action='store_true')
    p = sub.add_parser('blank'); p.add_argument('img')
    p.add_argument('--tracks', type=int, default=40); p.add_argument('--sides', type=int, default=1)
    p = sub.add_parser('put'); p.add_argument('img'); p.add_argument('host'); p.add_argument('--as', dest='name')
    g = p.add_mutually_exclusive_group()
    g.add_argument('--basic', nargs='?', type=int, const=-1); g.add_argument('--code', type=lambda s: int(s, 0))
    p = sub.add_parser('ls'); p.add_argument('img')
    p = sub.add_parser('cat'); p.add_argument('img'); p.add_argument('name'); p.add_argument('--raw', action='store_true')
    p = sub.add_parser('info'); p.add_argument('img')
    p = sub.add_parser('boot'); p.add_argument('img'); p.add_argument('code')
    a = ap.parse_args(argv)
    if a.cmd == 'new':
        Path(a.img).write_bytes(Disk.plus3(spec=a.spec).to_edsk())
    elif a.cmd == 'blank':
        Path(a.img).write_bytes(Disk(a.tracks, a.sides).to_edsk())
    elif a.cmd == 'put':
        d = Disk.from_bytes(Path(a.img).read_bytes())
        basic = None if a.basic is None else (True if a.basic == -1 else a.basic)
        d.put(a.name or Path(a.host).name, Path(a.host).read_bytes(), basic=basic, code=a.code)
        Path(a.img).write_bytes(d.to_edsk())
    elif a.cmd == 'ls':
        d = Disk.from_bytes(Path(a.img).read_bytes())
        for name in sorted(d.files()):
            h, data = d.get(name)
            kind = {0: 'BASIC', 1: 'num array', 2: 'chr array', 3: 'CODE'}.get(h[15], '?') if h else 'no header'
            print(f'{name:12}  {len(data):6}  {kind}')
        print(f'{d.free_k()}K free')
    elif a.cmd == 'cat':
        d = Disk.from_bytes(Path(a.img).read_bytes())
        h, data = d.get(a.name)
        sys.stdout.buffer.write((h or b'') + data if a.raw else data)
    elif a.cmd == 'boot':
        d = Disk.from_bytes(Path(a.img).read_bytes())
        d.set_boot(Path(a.code).read_bytes())
        Path(a.img).write_bytes(d.to_edsk())
    elif a.cmd == 'info':
        d = Disk.from_bytes(Path(a.img).read_bytes())
        print(f'{d.cyls} tracks, {d.sides} side(s), creator {d.creator.decode("latin-1")!r}')
        for (c, s), secs in sorted(d.tracks.items()):
            ids = ' '.join(f'{x.c}/{x.h}/{x.r}/{x.n}' for x in secs)
            print(f'  {c:2}/{s}: {len(secs)} sectors  {ids}')


if __name__ == '__main__':
    main()
