# The +2A

omse-ai's third machine is a black Spectrum +2A: Amstrad's 1987 redesign, with its gate array in place of
the ULA, four ROMs, a second paging port and no disk drive. `Speccy(model='+2a')` boots one to its menu.
It's there so that Garry Lancaster's +3e ROMs can run, with a divMMC used his way (below). It's also there
because a +2A is a different machine from a 128 in ways that programs notice.

## What it is

Each fact below comes from Fuse (`machines/specplus3.c`, `machines/machines_periph.c`, `spectrum.c`, and
libspectrum's `timings.c`, at fuse-emulator/fuse 0241da3). `tests/test_plus2a.py` holds the paging, the
special modes, the four ROMs, the lock, the port decoding, the AY and the contention. Each of those tests
was watched failing against a fault put in on purpose.

- **The frame** is the 128's, 228 T-states a line and 311 lines (70,908), at 3.5469 MHz. The interrupt
  is 32 T-states long (the 128's is 36).
- **Four 16K ROMs**: 0 the editor and menu, 1 the syntax checker, 2 +3DOS, and 3 48 BASIC. The ROM
  number is 7FFD bit 4, plus 1FFD bit 2 as its high bit. ROM 3 is byte-identical to the 48K ROM wherever
  omse-ai's tape and text traps look, so the traps work while it's in.
- **Port 7FFD** is decoded on A15 and A1 low *and A14 high*. The 128 needs only A15 and A1 low, so an
  OUT to 3FFD pages a 128 but not a +2A. Reading 7FFD never pages: the 128's read quirk is the 128's alone.
- **Port 1FFD**, decoded on A15-A12 = 0001 and A1 low. Bit 0 picks a special, all-RAM mode, and bits 2-1
  then choose the banks for the four 16K slots: 0 1 2 3, 4 5 6 7, 4 5 6 3, or 4 7 6 3. Out of the
  special modes, bit 2 is the ROM's high bit. Bit 3 is the disk motor and bit 4 the printer strobe.
  7FFD's lock bit (bit 5) holds 1FFD too.
- **The AY** is the 128's, on FFFD and BFFD.
- **Contention** is the gate array's own. Banks 4, 5, 6 and 7 are contended, wherever they're mapped,
  including at 0000h in a special mode. Only memory cycles are held: never an internal T-state, never an
  I/O cycle, whatever the port. The window is the 128's (from 14,361 T-states after the interrupt, 128 of
  each line's 228, for 192 lines), but the delays run 1, 0, 7, 6, 5, 4, 3, 2 across each 8 T-states.
  (Fuse's 76543210 table with an offset of 4.)
- **The floating bus is not modelled.** Unanswered ports read FFh. The real +2A returns the last byte its
  gate array moved, but only on ports of the form 0000xxxx xxxxxx01 and only while paging is unlocked.
  Fuse models that and calls its own model provisional. Breakspace tells a +2A from a 128 by it.

There's no disk drive and no FDC: the +2A's ROM finds none and says "Drive M: available" (its RAM disk).
`fit_fdd()` gives it the +3's controller and drive, as the boards that add one do, and then its own ROM
calls it a +3; `Speccy(model='+3')` is that machine. docs/plus3.md has the controller.

## Snapshots

A +2A saves a SNA in the 128's layout. The ROM bit is set when ROM 3 (48 BASIC) is in, so the snapshot
loads into 48 BASIC on a 128 too. A 128K SNA loads on a +2A the same way round: with its ROM bit set it
gets ROM 3, otherwise ROM 0, with 1FFD 0. A 48K SNA locks the +2A into ROM 3, bank 0. A +2A in a special
mode can't be saved as a SNA, because the format has no way to say so: `save_sna` raises an error.

## The ROMs

`roms/` (or `$OMSE_AI_ROMS`) wants `plus2a-0.rom` .. `plus2a-3.rom`: the +2A's own v4.1 ROM, 64K split into
four 16K parts. Failing those, it uses `plus3-0.rom` .. `plus3-3.rom`, the +3's v4.0, which runs on a +2A too
(Fuse ships them, and uses them for its +2A). `roms_plus2a=` takes four paths or one 64K image.

The ROMs are Amstrad's. Cliff Lawson, for Amstrad, on comp.sys.sinclair, 31 August 1999: emulators may
include images of the Spectrum ROMs, the 48, 128, +2, +2A and +3, provided the copyright messages are left
unaltered and nothing is charged for the ROM code. *Amstrad have kindly given their permission for the
redistribution of their copyrighted material but retain that copyright.* omse-ai still doesn't include
them, as it doesn't include the 48K and 128K ones.

## Garry Lancaster's +3e, with a divMMC

The +3e is Garry Lancaster's replacement for the +3 and +2A ROMs. It fixes the original ROMs' bugs and
adds hard-disk and card support to +3 BASIC: IDEDOS partitions, mapped to drive letters and used as
+3DOS uses floppies. The ROMs are Garry's and are free to download: his ZX Spectrum +3e homepage is at
garrylancaster.me.uk, which frames worldofspectrum.org/zxplus3e/. They're derived from Amstrad's code,
so Amstrad's permission above applies. omse-ai doesn't include them.

His ROM bundle (`p3eroms.zip`, v1.43) builds them for thirteen interfaces. The prefix `dvm` is the DivMMC:
`dvmen3eE.rom` (English, one 64K image) or `dvmen3e0.rom` .. `dvmen3e3.rom`. They drive the divMMC's SPI
port (E7, EB) themselves, so the divMMC's own firmware must stay out of the way. On a real divMMC that
means the EEPROM's write-enable jumper is on, which stops the interface from automapping. In omse-ai:

```python
zx = Speccy(model='+2a', roms_plus2a='dvmen3eE.rom')
zx.fit_divmmc(None, card='card.img', write_protect=False)
```

The +3e boots to its menu ("128 +2e"), reports "Physical drives: 0 floppy, 1 MMC", and works from +3
BASIC. In `tests/test_plus2a.py` it formats a blank card (`FORMAT TO 0,15`), makes a partition
(`NEW DATA "fern",4`), maps it (`MOVE "c:" IN "fern"`), saves a program to it and lists it. It finds the
program again after a power cycle. Those tests run only when `OMSE_AI_P3E` names the folder holding the
`dvmen3e` ROMs.
