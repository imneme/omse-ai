# The +3

omse-ai's fourth machine is the Spectrum +3: the black +2A (docs/plus2a.md) with the floppy disk
controller and 3" drive it was designed around. `Speccy(model='+3')` boots one to its menu, with drive A:
empty. `insert_disk()` puts a DSK or EDSK image in, and +3 BASIC's `CAT`, `LOAD`, `SAVE` and `FORMAT`,
and the menu's Loader, use it as they would a real disk. A +2A can have the same interface fitted
(`fit_fdd()`), as the boards that add one to a +2A give it (Petr Simandl's, in "Back to the +3!", and
Alex-2-Graf's ZX-Spectrum-plus2A-fdd-interface): the +2A's ROM is the +3's, and finds the controller.

It was Melissa O'Neill's idea, the night after Garry Lancaster's +3e ran on omse-ai's +2A with a divMMC:
"the +3 needs a floppy disk. The divMMC is one way to sort of get, but supporting the hardware would be
good." The controller, `src/upd765.h`, is omse-ai's own.

## The controller as the +3 wires it

From Alex-2-Graf's schematic (`Export/FDD-3H-DIP.pdf`, a copy of the +3's disk circuit for a +2A),
MAME's `src/mame/sinclair/specpls3.cpp` and Fuse's `machines/specplus3.c`:

- A NEC µPD765A, clocked at 4 MHz (16 MHz through the SED9420 data separator, divided by four).
- **Ports**: the main status register at 2FFD, the data register at 3FFD, decoded as Fuse does
  ((a & F002) == 2000 and 3000). The gate array makes the strobes; A12 is the chip's A0.
- **Non-DMA, no interrupt**: DRQ isn't connected and DACK is held high; INT doesn't reach the CPU. +3DOS
  polls the main status register.
- **TC is tied low.** A read or write never gets a terminal count, so it runs to the sector numbered EOT
  and ends "abnormally", ST0 40h with ST1's end-of-cylinder bit (80h). +3DOS expects that.
- **US1 isn't connected.** US0 picks drive A (0) or B (1); units 2 and 3 are A and B again. The
  controller still keeps a present-cylinder register for each of its four units, so a seek on unit 2
  steps A's head by the difference from unit 2's register, wherever unit 0 left it.
- **1FFD bit 3** runs both drives' motors. 7FFD's lock holds 1FFD whole, motor bit included (Fuse).
- **READY** comes from the drive, and the controller polls it between commands: a change raises an
  interrupt for each unit that sees it (MAME's `ready_polled`), which Sense Interrupt Status reports.
- **The drive**: one head, 40 tracks (and a few more the head can reach). Ready 400 ms after the motor
  starts with a disk in, not ready 300 ms after it stops; 300 rpm (Fuse's `fdd.c`). With no disk in, a 3"
  drive reads write-protected (the +3 manual). A drive that isn't there reads neither ready nor
  write-protected: that's how +3DOS's DD ASK 1 tells B: is missing (its code, at 1EDDh in ROM 2, is
  `and 60h` on ST3; the manual's prose has it the other way round).
- **How +3DOS finds the controller**: at 1F28h in ROM 2 it reads 2FFD and counts the controller there
  unless the byte is FFh. A +2A without one reads FFh.

## What each command does

From NEC's µPD765A/B datasheet, with MAME's `upd765.cpp` (BSD-3-Clause) and Fuse's `upd_fdc.c` where it's
silent. `tests/test_plus3.py` holds each one.

| Command | Here |
| --- | --- |
| Specify | taken; no result |
| Sense Drive Status | ST3: the unit and head given, RY, WP, T0, TS (a two-headed drive) |
| Sense Interrupt Status | the first unit with an interrupt waiting: ST0 and its PCN; none waiting is invalid (80h) |
| Seek, Recalibrate | no result; end with an interrupt (ST0 SE, or SE NR AT if not ready); the drive busy bit in the MSR until it's sensed; Recalibrate gives up after 77 steps (SE EC AT) |
| Read ID | the next ID to pass the head (the disk turns); MA on an unformatted track |
| Read Data, Read Deleted Data | sectors R to EOT, all of C, H, R, N matching; MT carries on to side 1; SK skips a sector with the other kind of mark, otherwise it's read and CM ends the command; a sector imaged with a data CRC error is read and ends with DE and DD |
| Write Data, Write Deleted Data | R to EOT, written whole; NW if the disk is write-protected |
| Format a Track | N, SC, GPL, D, then C H R N for each sector, in any order; the data fields are D; result ST0 ST1 ST2 0 0 0 N |
| Read a Track | from the index hole, every sector's data field in the order they pass, 128 << N bytes of the command's N (whatever the sector's own size); errors noted and read through; ND if a sector's ID isn't the command's (the last sector's, as MAME has it); done after EOT sectors with AT and EN; MA if there's no ID at all |
| Scan Equal, Low or Equal, High or Equal | R to EOT, R stepping by STP (1 or 2): each sector's data compared with the bytes the CPU sends, FFh on either side meeting any condition; the first sector that meets it ends the command (SH if every byte was equal, neither SH nor SN for a met inequality), R stepped on past it; none by EOT is SN, with AT and EN; a deleted mark makes its sector the last (SK 0) or is skipped (SK 1), CM either way |
| anything else | invalid: 80h (the 765B's Version command too) |

## What +3DOS does with it

Run on omse-ai, the +3's ROM (v4.0, and the +2A's v4.1) talks to the controller like this, as
`fdc_log()` records it:

- At boot: Specify (AFh 03h), then Sense Drive Status on unit 1, which is DD ASK 1 asking after drive B.
  The menu says "Drives A: and M: available.", or "Drives A:, B: and M: available." with B fitted.
- At the first CAT: the motor on, Recalibrate, Sense Interrupt Status until 80h (the READY changes and the
  seek end), a Read ID, then sector 1 of track 0 (where a disk specification may be), a seek to track 1
  and its first four sectors (the directory). Every read ends ST0 40h, ST1 80h: end of cylinder, no TC.
- FORMAT "a:" formats the 40 tracks with 4Dh 00h 02h 09h 52h E5h (512-byte sectors, 9 of them, gap 82,
  filled with E5h) and writes nothing else: **track 0 sector 1 stays E5h**. The manual says a disk's
  specification is recorded there, but the +3's own FORMAT doesn't write one, and +3DOS takes E5h there to
  mean its own format. (A blank, unformatted disk formats fine; Fuse pre-formats one, wondering in a
  comment whether a real +3 could.)
- A +2A's own ROM, finding the controller, calls the machine a +3: its menu says "128 +3" instead of
  "128 +2A", and "Drives A: and M: available." instead of "Drive M: available."

A disk can boot itself: the Loader first reads track 0 sector 1, and if its 512 bytes sum to 3 mod 256 it
loads the sector into RAM page 3 at FE00h and runs it from FE10h, with pages 4, 7, 6 and 3 mapped (the
+3 manual, chapter 8 part 26). `p3dsk.py boot IMG CODE` makes such a disk (`Disk.set_boot()`), and
`test_a_disk_that_boots_itself` boots one: omse-ai's own bootstrap, which pages in 48 BASIC and prints.

The messages are a real +3's: "Drive A: not ready - Retry, Ignore or Cancel?" with no disk in (and
"Drive not ready" after C), "Disk is write protected". The menu's Loader runs a program called DISK.

## Disks

A disk is what the controller would find: tracks of sectors, each with its ID, the two status bytes a
reading of it gave when it was imaged, and its data. That's what DSK and EDSK images hold, and
`insert_disk()` takes either, as a path or as bytes. `disk_bytes()` gives the disk back, with any writes,
as an EDSK; `save_disk(path)` writes it. A weak sector (an EDSK with several copies of it) gives the next
copy each time it's read. `insert_disk()` with no image puts in a blank, unformatted disk.

`tools/p3dsk.py` makes and reads +3 disks without the emulator: `new` (formatted as the +3's FORMAT
formats one, byte for byte; `--spec` adds a disk specification, as a PCW's disk has), `boot` (a
bootstrap the Loader runs),
`put` (with the PLUS3DOS header, as a BASIC program or CODE), `ls`, `cat` and `info`. Its sources are the
EDSK definition and the +3 manual's +3DOS chapter.

## Time

The controller runs in time, as the chip does, unless `fdc_timing(False)` asks for everything at once:

- The disk turns at 300 rpm: 6,250 bytes a turn at 250 kbps, a byte every 32 µs (113.5 T-states). Each
  track is laid out as IBM System 34 lays it out (gap 4a, sync, index mark, gap 1, then for each sector
  its sync, ID, gap 2, sync, data mark, data and gap 3), so a sector's ID and data come round at their
  places in the turn.
- Read ID waits for the next ID mark to pass the head. Read Data waits for each sector's ID, and each
  data byte is there (RQM, with EXM) as it comes off the disk. The CPU has until the next byte arrives to
  take it, or the read ends with an overrun (ST0 40h, ST1 10h). As the 765A has it, never on a sector's
  last byte (the 765B flags that one too). Write Data wants its bytes as the data field goes by.
- A sector that isn't there is given up at the second index hole: between one and two turns.
- Format waits for the index hole, wants each sector's C H R N as its ID is written, and is done at the
  next index hole.
- A seek steps every (16 - SRT) x 2 ms: the datasheet's times are for an 8 MHz clock and the +3's is
  4 MHz, so +3DOS's Specify (SRT Ah) steps every 12 ms (MAME's 500 x (16 - SRT) cycles at 250 kHz agrees).
  READY is polled every 2.048 ms between commands.
- The head loads in HLT x 4 ms, but only if it was unloaded: it stays loaded for HUT (32 ms a unit at
  4 MHz) after a read or write, so the next command doesn't wait for it (the datasheet).
- While it's looking for a sector the main status register shows only CB (10h); EXM and DIO come with the
  data, as MAME has it. +3DOS waits for RQM and then looks at EXM, so either way would do for it.

### Held to a real +3

CRASH issue 43 (August 1987, "The Fate of a New Machine") timed one of the first production +3s: "A 32K
code file takes 21 seconds to SAVE and 18 to LOAD, less than a third of the Swift's loading speed."
omse-ai's +3, its ROM doing the work, takes 19.7 s to SAVE and 17.6 s to LOAD the same, from ENTER to
the end of the last disk command (a stopwatch would run a little longer). Nothing was tuned to it: it
comes from the controller's timings and +3DOS's own speed. +3DOS reads a sector a turn, because between
one sector and asking for the next it spends 11 ms or more, and gap 3 gives it 3. `test_crash_43s_timings`
holds it, within a second or two.

With `fdc_timing(False)` the same LOAD takes about 4 s, all of it +3DOS's own work.

What isn't there: the brief drop of RQM after each command byte (the
datasheet's 12 µs; +3DOS waits that long anyway); a write's overrun leaving a half-written sector
(the sector keeps its old data); and the head moving step by step during a seek (it arrives at the end).
