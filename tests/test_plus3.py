"""The Spectrum +3: a +2A with a µPD765A floppy disk controller and a 3" drive, as omse-ai's model '+3'
(and a +2A with the same interface fitted: fit_fdd(), as Alex-2-Graf's and Petr Simandl's boards do).

What the controller must do, each from its source (docs/plus3.md has them all):
  - NEC's µPD765A/B datasheet: the phases and the main status register; ST0-ST3; an invalid command
    answers 80h; Seek and Recalibrate end with an interrupt that Sense Interrupt Status reports (ST0, PCN);
    Read Data reads sectors R to EOT, all of C, H, R, N matching; a sector not found is ND; a deleted mark
    is CM (and with SK skipped); Format takes C, H, R, N for each sector.
  - The +3's wiring (Alex-2-Graf's ZX-Spectrum-plus2A-fdd-interface schematic, which copies it; MAME's
    specpls3.cpp; Fuse's specplus3.c): 2FFD the status register, 3FFD the data register (A12 is A0); TC
    tied low, so a read runs to EOT and ends "end of cylinder" (ST0 40h, ST1 80h); US1 not connected, so
    unit 2 is drive A again (and unit 3 is B); 1FFD bit 3 runs the motor; READY polled, so a drive
    becoming ready (or not) raises an interrupt for each unit that sees it.
  - MAME's upd765.cpp and Fuse's upd_fdc.c, where the datasheet is silent: Sense Interrupt with nothing
    pending is invalid; at EOT C, H, R, N come back unchanged; Format's result is ST0 ST1 ST2 0 0 0 N.
  - The +3 ROM itself: DD ASK 1 counts unit 1 missing when ST3 has neither RY nor WP, so a 3" drive with
    no disk reads write-protected and an absent drive reads neither.
  - The drive, as Fuse has it: ready two turns (400 ms) after the motor starts with a disk in, not ready
    300 ms after it stops; a turn is 200 ms.
Disk images are made and read by tools/p3dsk.py, which knows nothing of the emulator.
"""
import ctypes
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
import speccy                                           # noqa: E402
from speccy import Speccy, ROMError                     # noqa: E402
import p3dsk                                            # noqa: E402
from p3dsk import Disk, Sector                          # noqa: E402

OUT = ROOT / 'tests' / 'out'
OUT.mkdir(parents=True, exist_ok=True)

MSR_IDLE, MSR_CMD, MSR_EXEC_RD, MSR_EXEC_WR, MSR_RESULT = 0x80, 0x90, 0xF0, 0xB0, 0xD0
READ, WRITE, READ_ID, FORMAT, RECAL, SEEK, SENSE_INT, SENSE_DRIVE, SPECIFY = 0x46, 0x45, 0x4A, 0x4D, 0x07, 0x0F, 0x08, 0x04, 0x03
FRAME_MS = 70908 / 3546900 * 1000           # a +2A/+3 frame, 19.99 ms


def have_plus3():
    try:
        speccy.plus3_roms()
        return True
    except (ROMError, AttributeError):
        return False


def pattern(c, h, r, n=2, size=None):
    """Every sector of a test disk different, and every byte of it."""
    size = size or (128 << n)
    return bytes((c * 37 + h * 101 + r * 11 + i * 7 + (i >> 8)) & 0xFF for i in range(size))


def test_disk(cyls=40, sides=1, sectors=9, first=1, n=2):
    d = Disk(cyls, sides)
    for c in range(cyls):
        for h in range(sides):
            d.tracks[(c, h)] = [Sector(c, h, first + j, n, pattern(c, h, first + j, n)) for j in range(sectors)]
    return d


def basic_line(num, body):
    return num.to_bytes(2, 'big') + (len(body) + 1).to_bytes(2, 'little') + body + b'\r'


def frames_for(ms):
    return int(ms / FRAME_MS) + 2


class Talk:
    """Talking to the µPD765A on its own, the machine parked in DI: JR $ at 8000h so nothing else touches
    the ports, waiting on what the chip says (RQM, EXM, the drive busy bits) as +3DOS does, so the same
    tests hold timed or not."""

    timed = True

    def setUp(self):
        self.zx = Speccy(model='+3')
        self.zx.fdc_timing(self.timed)
        self.park()

    def tick(self, t):
        self.zx.lib.zx_run_tstates(self.zx.z, int(t))

    def now(self):
        return self.zx.lib.zx_tstates(self.zx.z)

    def wait_for(self, mask, value, what, budget=2 * 3546900):
        t0 = self.now()
        while self.zx.fdc_status() & mask != value:
            if self.now() - t0 > budget:
                self.fail(f'waited {budget} T-states for {what}; MSR {self.zx.fdc_status():02x}')
            self.tick(20)

    def put_exec(self, data):
        """Bytes for the execution phase (Write Data's data, Format's IDs), each when RQM asks for it."""
        for b in data:
            self.wait_for(0xF0, MSR_EXEC_WR, 'the controller to want a byte')
            self.zx.fdc_out(b)

    def park(self):
        zx = self.zx
        snap = OUT / 'plus3-park.sna'
        zx.save_sna(snap)
        d = bytearray(snap.read_bytes())
        d[27 + 0x4000:27 + 0x4003] = b'\xF3\x18\xFE'          # DI; JR $ at 8000h (bank 2)
        d[49179:49181] = (0x8000).to_bytes(2, 'little')
        snap.write_bytes(bytes(d))
        zx.load_sna(snap)

    # -- talking to it -------------------------------------------------------

    def cmd(self, *bytes_):
        zx = self.zx
        for k, b in enumerate(bytes_):
            want = MSR_IDLE if k == 0 else MSR_CMD
            self.assertEqual(zx.fdc_status() & 0xF0, want & 0xF0, f'MSR before command byte {k}')
            zx.fdc_out(b)

    def result(self, n=None):
        """The result phase's bytes, once the execution phase (if any) is over."""
        zx = self.zx
        t0 = self.now()
        while zx.fdc_status() & 0xF0 not in (MSR_RESULT, MSR_IDLE):
            if zx.fdc_status() & 0xF0 == MSR_EXEC_RD:
                self.fail('result() with data still to read')
            if self.now() - t0 > 2 * 3546900:
                self.fail(f'no result phase; MSR {zx.fdc_status():02x}')
            self.tick(200)
        out = []
        while zx.fdc_status() & 0xF0 == MSR_RESULT:
            out.append(zx.fdc_in())
        if n is not None:
            self.assertEqual(len(out), n, f'result bytes {[hex(x) for x in out]}')
        return out

    def read_exec(self, gap=0):
        """Every byte of the execution phase, each taken when RQM says it's there (gap: T-states to dawdle
        after each one)."""
        zx = self.zx
        data = bytearray()
        t0 = self.now()
        while True:
            s = zx.fdc_status() & 0xF0
            if s == MSR_EXEC_RD:
                data.append(zx.fdc_in())
                if gap:
                    self.tick(gap)
            elif s in (MSR_RESULT, MSR_IDLE):
                return bytes(data)
            elif self.now() - t0 > 2 * 3546900:
                self.fail(f'execution phase never ended; MSR {zx.fdc_status():02x}')
            else:
                self.tick(10)

    def motor(self, on, wait=True):
        zx = self.zx
        zx.port_out(0x1FFD, 0x08 if on else 0x00)
        if wait:
            zx.run(frames_for(400 if on else 300))

    def sense_all(self):
        """Sense Interrupt Status until there's nothing more: while a drive's busy bit says it's still
        stepping, wait for it."""
        got = []
        for _ in range(400):
            self.cmd(SENSE_INT)
            r = self.result()
            if r == [0x80]:
                if not self.zx.fdc_status() & 0x0F:
                    return got
                self.tick(3546900 // 200)        # 5 ms
                continue
            self.assertEqual(len(r), 2)
            got.append(tuple(r))
            self.assertLess(len(got), 8, f'Sense Interrupt Status never ran out: {got}')
        self.fail(f'a seek never ended: {got}')

    def ready_with(self, disk, drive='a', wp=False):
        self.zx.insert_disk(disk.to_edsk(), drive=drive, write_protect=wp)
        self.motor(True)
        self.sense_all()                 # the ready-change interrupts


@unittest.skipUnless(have_plus3(), 'needs the +3 ROMs (plus3-0.rom .. plus3-3.rom, or the +2A ones)')
class Controller(Talk, unittest.TestCase):
    """What each command does (timed, as the chip is: the same tests run untimed in ControllerInstant)."""

    # -- the tests -----------------------------------------------------------

    def test_idle_status(self):
        self.assertEqual(self.zx.fdc_status(), MSR_IDLE)

    def test_ports_decode_on_a12_and_a13(self):
        """2FFD the status, 3FFD the data; decoded as Fuse does, (a & F002) == 2000 / 3000."""
        zx = self.zx
        self.assertEqual(zx.port_in(0x2FFD), MSR_IDLE)
        self.assertEqual(zx.port_in(0x2001), MSR_IDLE)          # A1 low, A12 low, A13 high
        zx.port_out(0x3FFD, SENSE_INT)
        self.assertEqual(zx.port_in(0x2FFD), MSR_RESULT)
        self.assertEqual(zx.port_in(0x3001), 0x80)              # nothing pending: invalid
        self.assertEqual(zx.port_in(0x2FFD), MSR_IDLE)

    def test_a_plus2a_has_no_controller_until_one_is_fitted(self):
        zx = Speccy(model='+2a')
        self.assertEqual(zx.port_in(0x2FFD), 0xFF)
        zx.fit_fdd()
        self.assertEqual(zx.port_in(0x2FFD), MSR_IDLE)

    def test_invalid_command(self):
        for code in (0x00, 0x10, 0x1F):                         # 10h is the 765B's Version: a 765A says 80h
            self.cmd(code)
            self.assertEqual(self.result(1), [0x80])
            self.assertEqual(self.zx.fdc_status(), MSR_IDLE)

    def test_sense_interrupt_with_nothing_pending_is_invalid(self):
        self.cmd(SENSE_INT)
        self.assertEqual(self.result(), [0x80])

    def test_specify_has_no_result(self):
        self.cmd(SPECIFY, 0xAF, 0x03)
        self.assertEqual(self.zx.fdc_status(), MSR_IDLE)

    def test_ready_after_spin_up_raises_an_interrupt_for_each_unit_seeing_drive_a(self):
        self.zx.insert_disk(test_disk().to_edsk())
        self.motor(True, wait=False)
        self.zx.run(frames_for(200))
        self.assertEqual(self.sense_all(), [])                  # not up to speed yet
        self.zx.run(frames_for(250))
        self.assertEqual(self.sense_all(), [(0xC0, 0), (0xC2, 0)])
        self.motor(False)
        self.assertEqual(self.sense_all(), [(0xC8, 0), (0xCA, 0)])   # ready changed, now not ready

    def test_no_disk_never_ready(self):
        self.motor(True)
        self.assertEqual(self.sense_all(), [])

    def test_sense_drive_status(self):
        zx = self.zx
        self.cmd(SENSE_DRIVE, 0)                                # drive A, no disk: write-protected (a 3" drive)
        st3 = self.result(1)[0]
        self.assertEqual(st3 & 0x60, 0x40)
        self.cmd(SENSE_DRIVE, 1)                                # drive B isn't there: neither RY nor WP
        self.assertEqual(self.result(1)[0] & 0x63, 0x01)
        self.ready_with(test_disk())
        self.cmd(SENSE_DRIVE, 0)
        st3 = self.result(1)[0]
        self.assertEqual(st3 & 0x70, 0x30, hex(st3))           # ready, track 0, not protected
        self.cmd(SENSE_DRIVE, 6)                                # unit 2, head 1: the bits it was given back
        self.assertEqual(self.result(1)[0] & 0x37, 0x36)
        zx.eject_disk()
        zx.insert_disk(test_disk().to_edsk(), write_protect=True)
        self.cmd(SENSE_DRIVE, 0)
        self.assertTrue(self.result(1)[0] & 0x40)

    def test_recalibrate_and_seek(self):
        self.ready_with(test_disk())
        self.cmd(SEEK, 0, 5)
        self.assertEqual(self.zx.fdc_status(), MSR_IDLE | 0x01)  # drive 0 busy until it's sensed
        self.assertEqual(self.sense_all(), [(0x20, 5)])
        self.assertEqual(self.zx.fdc_status(), MSR_IDLE)
        self.cmd(RECAL, 0)
        self.assertEqual(self.sense_all(), [(0x20, 0)])
        self.assertEqual(self.zx.fdc_state()['cyl'][0], 0)

    def test_seek_not_ready(self):
        self.cmd(SEEK, 0, 5)                                     # no disk, motor off
        self.assertEqual(self.sense_all(), [(0x68, 0)])          # SE | NR | AT, the head unmoved (MAME's seek_start)

    def test_unit_two_is_drive_a_with_its_own_cylinder_register(self):
        """US1 isn't wired: unit 2 moves drive A's head, but the controller keeps a PCN for each unit, so a
        seek on unit 2 from its PCN 0 to 7 steps A's head 7 further in from wherever it was."""
        self.ready_with(test_disk())
        self.cmd(SEEK, 0, 5)
        self.cmd(SEEK, 2, 7)
        self.assertEqual(sorted(self.sense_all()), [(0x20, 5), (0x22, 7)])
        self.assertEqual(self.zx.fdc_state()['cyl'][0], 12)
        self.cmd(READ_ID, 0)
        r = self.result(7)
        self.assertEqual(r[3], 12)

    def test_read_id(self):
        self.ready_with(test_disk())
        self.cmd(SEEK, 0, 3)
        self.sense_all()
        seen = set()
        for _ in range(20):
            self.cmd(READ_ID, 0)
            st0, st1, st2, c, h, r, n = self.result(7)
            self.assertEqual((st0, st1, st2, c, h, n), (0, 0, 0, 3, 0, 2))
            seen.add(r)
            self.zx.run(1)
        self.assertGreater(len(seen), 1)                         # the disk turns: not always the same sector
        self.assertTrue(seen <= set(range(1, 10)))

    def test_read_id_not_ready(self):
        self.cmd(READ_ID, 0)
        st0, st1, *_ = self.result(7)
        self.assertEqual(st0 & 0xF8, 0x48)

    def test_read_id_unformatted_track(self):
        d = test_disk()
        del d.tracks[(4, 0)]
        self.ready_with(d)
        self.cmd(SEEK, 0, 4)
        self.sense_all()
        self.cmd(READ_ID, 0)
        st0, st1, *_ = self.result(7)
        self.assertEqual((st0 & 0xC0, st1 & 0x01), (0x40, 0x01))   # AT, missing address mark

    def test_read_one_sector_ends_at_eot_without_tc(self):
        self.ready_with(test_disk())
        self.cmd(SEEK, 0, 2)
        self.sense_all()
        self.cmd(READ, 0, 2, 0, 5, 2, 5, 0x2A, 0xFF)
        self.assertIn(self.zx.fdc_status(), (0x10, MSR_EXEC_RD))   # looking for it, or reading it
        data = self.read_exec()
        self.assertEqual(data, pattern(2, 0, 5))
        self.assertEqual(self.result(7), [0x40, 0x80, 0x00, 2, 0, 5, 2])

    def test_read_whole_track(self):
        self.ready_with(test_disk())
        self.cmd(READ, 0, 0, 0, 1, 2, 9, 0x2A, 0xFF)
        data = self.read_exec()
        self.assertEqual(data, b''.join(pattern(0, 0, r) for r in range(1, 10)))
        self.assertEqual(self.result(7), [0x40, 0x80, 0x00, 0, 0, 9, 2])

    def test_read_on_unit_two_reads_drive_a(self):
        self.ready_with(test_disk())
        self.cmd(READ, 2, 0, 0, 3, 2, 3, 0x2A, 0xFF)
        self.assertEqual(self.read_exec(), pattern(0, 0, 3))
        self.assertEqual(self.result(7)[0], 0x42)

    def test_read_not_found(self):
        self.ready_with(test_disk())
        self.cmd(READ, 0, 0, 0, 0x20, 2, 0x20, 0x2A, 0xFF)
        self.assertEqual(self.read_exec(), b'')
        st0, st1, st2, *_ = self.result(7)
        self.assertEqual((st0, st1 & 0x04), (0x40, 0x04))

    def test_read_wrong_cylinder(self):
        """The head is at 0 and the command asks for C=4: sectors pass with R matching but C wrong."""
        self.ready_with(test_disk())
        self.cmd(READ, 0, 4, 0, 1, 2, 1, 0x2A, 0xFF)
        self.read_exec()
        st0, st1, st2, *_ = self.result(7)
        self.assertEqual((st0, st1 & 0x04, st2 & 0x12), (0x40, 0x04, 0x10))

    def test_read_needs_n_to_match(self):
        self.ready_with(test_disk())
        self.cmd(READ, 0, 0, 0, 1, 3, 1, 0x2A, 0xFF)              # the sector is N=2
        self.assertEqual(self.read_exec(), b'')
        self.assertEqual(self.result(7)[1] & 0x04, 0x04)

    def test_read_not_ready(self):
        self.cmd(READ, 0, 0, 0, 1, 2, 1, 0x2A, 0xFF)
        self.assertEqual(self.read_exec(), b'')
        self.assertEqual(self.result(7)[0], 0x48)

    def test_read_deleted_mark(self):
        d = test_disk()
        d.find(0, 0, 3).st2 = 0x40                               # a deleted data address mark (EDSK: ST2 CM)
        self.ready_with(d)
        self.cmd(READ, 0, 0, 0, 2, 2, 5, 0x2A, 0xFF)              # SK=0: read 2, then 3 with CM, stop
        data = self.read_exec()
        self.assertEqual(data, pattern(0, 0, 2) + pattern(0, 0, 3))
        st0, st1, st2, c, h, r, n = self.result(7)
        self.assertEqual((st2 & 0x40, r), (0x40, 3))
        self.cmd(READ | 0x20, 0, 0, 0, 2, 2, 5, 0x2A, 0xFF)       # SK=1: 3 skipped
        data = self.read_exec()
        self.assertEqual(data, pattern(0, 0, 2) + pattern(0, 0, 4) + pattern(0, 0, 5))

    def test_read_data_error(self):
        d = test_disk()
        s = d.find(0, 0, 6)
        s.st1, s.st2 = 0x20, 0x20                                # CRC error in the data field
        self.ready_with(d)
        self.cmd(READ, 0, 0, 0, 5, 2, 9, 0x2A, 0xFF)
        data = self.read_exec()
        self.assertEqual(data, pattern(0, 0, 5) + pattern(0, 0, 6))
        st0, st1, st2, c, h, r, n = self.result(7)
        self.assertEqual((st0, st1, st2, r), (0x40, 0x20, 0x20, 6))

    def test_stored_end_of_cylinder_flags_are_not_errors(self):
        """Dumps often record ST1 EN on a track's last sector (read without TC); it isn't the sector's."""
        d = test_disk()
        d.find(0, 0, 9).st1 = 0x80
        self.ready_with(d)
        self.cmd(READ, 0, 0, 0, 8, 2, 9, 0x2A, 0xFF)
        self.assertEqual(len(self.read_exec()), 1024)
        self.assertEqual(self.result(7)[:3], [0x40, 0x80, 0x00])

    def test_multi_track_on_a_double_sided_drive(self):
        zx = self.zx
        zx.fit_fdd(drives=2)
        self.ready_with(test_disk(80, 2), drive='b')
        self.cmd(READ | 0x80, 1, 0, 0, 8, 2, 9, 0x2A, 0xFF)
        data = self.read_exec()
        want = pattern(0, 0, 8) + pattern(0, 0, 9) + b''.join(pattern(0, 1, r) for r in range(1, 10))
        self.assertEqual(data, want)
        # at side 1's EOT the head flips back and R goes to 1, as MAME's read_data_continue has it (the
        # datasheet's table is for a read ended by TC, which the +3 never gives; +3DOS doesn't use MT)
        self.assertEqual(self.result(7), [0x45, 0x80, 0x00, 0, 0, 1, 2])

    def test_single_sided_drive_reads_side_zero_whatever_the_head(self):
        """The +3's drive has one head: SIDE does nothing, so asking for H=1 finds side 0's IDs (H=0)."""
        self.ready_with(test_disk())
        self.cmd(READ, 4, 0, 1, 1, 2, 1, 0x2A, 0xFF)
        self.assertEqual(self.read_exec(), b'')
        self.assertEqual(self.result(7)[1] & 0x04, 0x04)
        self.cmd(READ, 4, 0, 0, 1, 2, 1, 0x2A, 0xFF)              # HD=1, H=0: side 0's sector
        self.assertEqual(self.read_exec(), pattern(0, 0, 1))

    def test_write_then_read(self):
        zx = self.zx
        self.ready_with(test_disk())
        self.cmd(WRITE, 0, 0, 0, 4, 2, 4, 0x2A, 0xFF)
        self.assertIn(zx.fdc_status(), (0x10, MSR_EXEC_WR))
        new = bytes(range(256)) * 2
        self.put_exec(new)
        self.assertEqual(self.result(7), [0x40, 0x80, 0x00, 0, 0, 4, 2])
        self.cmd(READ, 0, 0, 0, 3, 2, 5, 0x2A, 0xFF)
        self.assertEqual(self.read_exec(), pattern(0, 0, 3) + new + pattern(0, 0, 5))
        self.result(7)
        self.assertEqual(bytes(Disk.from_bytes(zx.disk_bytes()).find(0, 0, 4).data), new)

    def interleaved(self):
        d = test_disk()
        order = [1, 6, 2, 7, 3, 8, 4, 9, 5]
        d.tracks[(0, 0)] = [Sector(0, 0, r, 2, pattern(0, 0, r)) for r in order]
        return d, order

    def test_read_track_reads_in_the_order_they_pass_from_the_index_hole(self):
        d, order = self.interleaved()
        d.tracks[(0, 0)][3].st1 = d.tracks[(0, 0)][3].st2 = 0x20     # a data CRC error: read through
        self.ready_with(d)
        self.zx.run(3)                                  # wherever the disk is in its turn
        self.cmd(0x42, 0, 0, 0, 1, 2, 9, 0x2A, 0xFF)    # Read a Track, R 1 N 2 EOT 9
        self.assertEqual(self.read_exec(), b''.join(pattern(0, 0, r) for r in order))
        st0, st1, st2, c, h, r, n = self.result(7)
        self.assertEqual((st0, st1 & 0xA4, st2 & 0x20), (0x40, 0xA4, 0x20))   # AT; EN, DE, ND (R 5 isn't R 1); DD
        self.assertEqual((c, h, r, n), (0, 0, 1, 2))

    def test_read_track_takes_the_commands_n(self):
        d, order = self.interleaved()
        self.ready_with(d)
        self.cmd(0x42, 0, 0, 0, 1, 1, 3, 0x2A, 0xFF)    # N 1: 256 bytes of each; EOT 3: three sectors
        self.assertEqual(self.read_exec(), b''.join(pattern(0, 0, r)[:256] for r in order[:3]))
        self.assertEqual(self.result(7)[:2], [0x40, 0x84])

    def test_read_track_unformatted(self):
        d = test_disk()
        del d.tracks[(0, 0)]
        self.ready_with(d)
        self.cmd(0x42, 0, 0, 0, 1, 2, 9, 0x2A, 0xFF)
        self.assertEqual(self.read_exec(), b'')
        self.assertEqual(self.result(7)[:2], [0x40, 0x01])

    def scan(self, code, key, r=1, eot=9, stp=1, sectors=9):
        """A Scan of track 0 from R, the CPU sending key for each sector; returns the result."""
        self.cmd(code, 0, 0, 0, r, 2, eot, 0x2A, stp)
        sent = 0
        t0 = self.now()
        while self.zx.fdc_status() & 0xF0 not in (MSR_RESULT, MSR_IDLE):
            if self.zx.fdc_status() & 0xF0 == MSR_EXEC_WR:
                self.zx.fdc_out(key[sent % 512])
                sent += 1
            else:
                self.tick(10)
            self.assertLess(self.now() - t0, 2 * 3546900)
        return self.result(7), sent

    def test_scan_equal_finds_the_sector(self):
        self.ready_with(test_disk())
        res, sent = self.scan(0x51, pattern(0, 0, 3))
        self.assertEqual(sent, 3 * 512)                 # sectors 1, 2, then 3 matched: no further
        self.assertEqual(res, [0x00, 0x00, 0x08, 0, 0, 4, 2])   # SH; R stepped on past it

    def test_scan_equal_not_found_by_eot(self):
        self.ready_with(test_disk())
        res, sent = self.scan(0x51, bytes([0x5A]) * 512)
        self.assertEqual(sent, 9 * 512)
        self.assertEqual(res[:3], [0x40, 0x80, 0x04])   # AT, EN, SN

    def test_scan_ff_matches_anything(self):
        self.ready_with(test_disk())
        res, sent = self.scan(0x51, b'\xFF' * 512)
        self.assertEqual((sent, res[2], res[5]), (512, 0x08, 2))

    def test_scan_low_and_high_or_equal(self):
        self.ready_with(test_disk())
        res, sent = self.scan(0x59, b'\xFE' * 512)      # every disk byte <= FEh (FFh is a mask): met, not equal
        self.assertEqual((sent, res[0], res[2] & 0x0C), (512, 0x00, 0x00))
        res, sent = self.scan(0x5D, b'\x00' * 512)      # every disk byte >= 0: met
        self.assertEqual((sent, res[2] & 0x0C), (512, 0x00))
        res, sent = self.scan(0x5D, b'\xFE' * 512)      # >= FEh: not on any sector
        self.assertEqual((sent, res[2] & 0x0C), (9 * 512, 0x04))

    def test_a_scan_hit_is_not_spoilt_by_what_comes_after(self):
        d = test_disk()
        d.find(0, 0, 5).st2 = 0x01                      # sector 5 has no data mark
        self.ready_with(d)
        res, sent = self.scan(0x51, pattern(0, 0, 3))
        self.assertEqual(res, [0x00, 0x00, 0x08, 0, 0, 4, 2])

    def test_scan_steps_by_stp(self):
        self.ready_with(test_disk())
        res, sent = self.scan(0x51, pattern(0, 0, 4), stp=2)   # 1, 3, 5, 7, 9: never 4
        self.assertEqual((sent, res[2] & 0x0C), (5 * 512, 0x04))
        res, sent = self.scan(0x51, pattern(0, 0, 5), stp=2)
        self.assertEqual((sent, res[2], res[5]), (3 * 512, 0x08, 7))

    def test_write_protected(self):
        self.ready_with(test_disk(), wp=True)
        self.cmd(WRITE, 0, 0, 0, 4, 2, 4, 0x2A, 0xFF)
        st0, st1, *_ = self.result(7)
        self.assertEqual((st0, st1), (0x40, 0x02))
        self.cmd(FORMAT, 0, 2, 9, 0x52, 0xE5)
        st0, st1, *_ = self.result(7)
        self.assertEqual((st0, st1), (0x40, 0x02))

    def test_format_a_track(self):
        zx = self.zx
        self.ready_with(Disk(40, 1))                             # unformatted
        self.cmd(SEEK, 0, 7)
        self.sense_all()
        order = [1, 6, 2, 7, 3, 8, 4, 9, 5]
        self.cmd(FORMAT, 0, 2, 9, 0x52, 0xE5)
        self.put_exec(bytes(b for r in order for b in (7, 0, r, 2)))
        self.assertEqual(self.result(7), [0x00, 0x00, 0x00, 0, 0, 0, 2])
        d = Disk.from_bytes(zx.disk_bytes())
        secs = d.track(7, 0)
        self.assertEqual([s.r for s in secs], order)
        self.assertTrue(all(bytes(s.data) == b'\xE5' * 512 and (s.c, s.h, s.n) == (7, 0, 2) for s in secs))
        self.cmd(READ, 0, 7, 0, 6, 2, 6, 0x2A, 0xFF)
        self.assertEqual(self.read_exec(), b'\xE5' * 512)


@unittest.skipUnless(have_plus3(), 'needs the +3 ROMs (plus3-0.rom .. plus3-3.rom, or the +2A ones)')
class ControllerInstant(Controller):
    """The same, with fdc_timing(False): every byte there at once, seeks over at once (for speed)."""
    timed = False

@unittest.skipUnless(have_plus3(), 'needs the +3 ROMs (plus3-0.rom .. plus3-3.rom, or the +2A ones)')
class Timing(Talk, unittest.TestCase):
    """The controller in time: the disk turns at 300 rpm (6250 bytes a turn, a byte every 32 µs at 250 kbps),
    a step takes (16 - SRT) x 2 ms at the +3's 4 MHz (the datasheet's times are for 8 MHz), and the CPU has
    until the next byte comes off the disk to take the last one, or it's an overrun."""

    T_BYTE = 3546900 * 32e-6               # 113.5 T-states
    T_TURN = 3546900 // 5                  # 200 ms

    def test_a_pending_ready_change_doesnt_end_a_seek_early(self):
        """Found by a CP/M BIOS that turns the motor off when idle: the READY change when it comes back on is
        pending when the next seek starts. Sense Interrupt must report that, and the seek's end only once the
        head has got there (MAME: the seek's end replaces what's pending, when it ends)."""
        self.zx.insert_disk(test_disk().to_edsk())
        self.cmd(SPECIFY, 0xAF, 0x03)                  # 12 ms a step
        self.motor(True)                                # ready: C0h and C2h pending, not sensed
        self.cmd(SEEK, 0, 10)
        self.cmd(SENSE_INT)
        self.assertEqual(self.result(), [0xC0, 0])      # the READY change, not "seek ended"
        self.tick(0.050 * 3546900)
        self.cmd(SENSE_INT)
        self.assertEqual(self.result(), [0xC2, 0])
        self.cmd(SENSE_INT)
        self.assertEqual(self.result(), [0x80])         # still stepping
        self.tick(0.080 * 3546900)
        self.assertEqual(self.sense_all(), [(0x20, 10)])
        self.assertEqual(self.zx.fdc_state()['cyl'][0], 10)

    def test_seek_takes_its_steps(self):
        self.ready_with(test_disk())
        self.cmd(SPECIFY, 0xAF, 0x03)           # SRT A: 6 ms at 8 MHz, 12 ms a step at the +3's 4 MHz
        t0 = self.now()
        self.cmd(SEEK, 0, 10)
        self.assertEqual(self.zx.fdc_status(), MSR_IDLE | 0x01)
        self.tick(0.100 * 3546900)             # 100 ms: 8 steps of 10
        self.cmd(SENSE_INT)
        self.assertEqual(self.result(), [0x80])
        self.tick(0.030 * 3546900)
        self.assertEqual(self.sense_all(), [(0x20, 10)])

    def test_read_id_waits_for_the_next_id(self):
        self.ready_with(test_disk())
        self.cmd(READ_ID, 0)
        while self.zx.fdc_status() & 0xF0 != MSR_RESULT:
            self.tick(50)
        first = self.result(7)[5]
        t0 = self.now()
        self.cmd(READ_ID, 0)
        while self.zx.fdc_status() & 0xF0 != MSR_RESULT:
            self.tick(50)
        second = self.result(7)[5]
        self.assertEqual(second, first % 9 + 1)                    # the next sector round
        self.assertLess(self.now() - t0, 700 * self.T_BYTE)        # within a sector's length

    def test_read_data_bytes_come_a_byte_time_apart(self):
        self.ready_with(test_disk())
        self.cmd(READ, 0, 0, 0, 5, 2, 5, 0x2A, 0xFF)
        times = []
        data = bytearray()
        while self.zx.fdc_status() & 0xF0 not in (MSR_RESULT, MSR_IDLE):
            if self.zx.fdc_status() & 0xF0 == MSR_EXEC_RD:
                times.append(self.now())
                data.append(self.zx.fdc_in())
            self.tick(10)
        self.assertEqual(bytes(data), pattern(0, 0, 5))
        spans = [b - a for a, b in zip(times, times[1:])]
        self.assertTrue(all(100 <= s <= 130 for s in spans), (min(spans), max(spans)))
        self.assertEqual(self.result(7), [0x40, 0x80, 0x00, 0, 0, 5, 2])

    def test_overrun(self):
        self.ready_with(test_disk())
        self.cmd(READ, 0, 0, 0, 5, 2, 5, 0x2A, 0xFF)
        data = self.read_exec(gap=300)                             # slower than the disk
        st0, st1, *_ = self.result(7)
        self.assertEqual((st0 & 0xC0, st1 & 0x10), (0x40, 0x10))   # AT, OR
        self.assertLess(len(data), 512)

    def test_no_overrun_on_a_sectors_last_byte(self):
        """The 765A doesn't set OR for a late final byte of a sector (the datasheet's A/B difference)."""
        self.ready_with(test_disk())
        self.cmd(READ, 0, 0, 0, 5, 2, 6, 0x2A, 0xFF)
        data = bytearray()
        while self.zx.fdc_status() & 0xF0 not in (MSR_RESULT, MSR_IDLE):
            if self.zx.fdc_status() & 0xF0 == MSR_EXEC_RD:
                if len(data) == 511:
                    self.tick(30 * self.T_BYTE)        # dawdle before taking sector 5's last byte
                data.append(self.zx.fdc_in())
            self.tick(10)
        self.assertEqual(bytes(data), pattern(0, 0, 5) + pattern(0, 0, 6))
        self.assertEqual(self.result(7), [0x40, 0x80, 0x00, 0, 0, 6, 2])

    def test_head_load_time(self):
        self.ready_with(test_disk())
        self.cmd(SPECIFY, 0xAF, 0x51)                  # HLT 28h: 80 x 2 ms at 4 MHz = 160 ms; HUT F: 480 ms
        hlt = 0.160 * 3546900
        t0 = self.now()
        self.cmd(READ_ID, 0)
        self.result(7)
        self.assertGreater(self.now() - t0, hlt)
        self.assertLess(self.now() - t0, hlt + 700 * self.T_BYTE)
        t0 = self.now()                                 # the head's still loaded: no wait for it
        self.cmd(READ_ID, 0)
        self.result(7)
        self.assertLess(self.now() - t0, 700 * self.T_BYTE)
        self.tick(0.500 * 3546900)                      # past HUT: unloaded, so loaded again
        t0 = self.now()
        self.cmd(READ_ID, 0)
        self.result(7)
        self.assertGreater(self.now() - t0, hlt)

    def test_not_found_takes_two_index_holes(self):
        self.ready_with(test_disk())
        t0 = self.now()
        self.cmd(READ, 0, 0, 0, 0x20, 2, 0x20, 0x2A, 0xFF)
        self.tick(self.T_TURN * 0.9)
        self.assertEqual(self.zx.fdc_status() & 0xF0, 0x10)        # still looking: busy only (EXM comes with the data, as MAME has it)
        while self.zx.fdc_status() & 0xF0 != MSR_RESULT:
            self.tick(1000)
        self.assertGreater(self.now() - t0, self.T_TURN)
        self.assertLess(self.now() - t0, 2.2 * self.T_TURN)
        self.assertEqual(self.result(7)[1] & 0x04, 0x04)

    def test_ready_is_polled_every_2048_us(self):
        """The datasheet: each drive polled every 1.024 ms, 2.048 ms with a 4 MHz clock (the +3's)."""
        self.zx.insert_disk(test_disk().to_edsk())
        self.zx.port_out(0x1FFD, 0x08)
        ready = self.now() + 3546900 * 400 // 1000           # the drive's two turns
        period = 3546900 * 2048 // 1000000
        poll = -(-ready // period) * period                     # the first poll that can see it
        while self.now() < ready + 10:
            self.tick(10)
        if self.now() < poll:
            self.cmd(SENSE_INT)
            self.assertEqual(self.result(), [0x80])             # ready, but not polled yet
        while self.now() < poll + 10:
            self.tick(10)
        self.assertEqual(self.sense_all(), [(0xC0, 0), (0xC2, 0)])

    def test_format_starts_and_ends_at_the_index_hole(self):
        t_in = self.now()
        self.ready_with(Disk(40, 1))
        self.zx.run(3)                                          # somewhere in the turn
        self.cmd(FORMAT, 0, 2, 9, 0x52, 0xE5)
        self.put_exec(bytes(b for r in range(1, 10) for b in (0, 0, r, 2)))
        while self.zx.fdc_status() & 0xF0 != MSR_RESULT:
            self.tick(20)
        phase = (self.now() - t_in) % self.T_TURN               # where in the turn it ended
        self.assertLess(min(phase, self.T_TURN - phase), 200, phase)

    def test_format_takes_a_turn(self):
        self.ready_with(Disk(40, 1))
        t0 = self.now()
        self.cmd(FORMAT, 0, 2, 9, 0x52, 0xE5)
        for r in range(1, 10):
            for b in (0, 0, r, 2):
                while not self.zx.fdc_status() & 0x80:
                    self.tick(20)
                self.zx.fdc_out(b)
        while self.zx.fdc_status() & 0xF0 != MSR_RESULT:
            self.tick(1000)
        self.result(7)
        self.assertGreater(self.now() - t0, self.T_TURN * 0.95)


def menu_then_plus3_basic(zx):
    zx.tap('DOWN')
    zx.run(10)
    zx.tap('ENTER')
    zx.run(80)


def command(zx, text, frames):
    zx.type(text, verify=False)
    zx.tap('ENTER')
    zx.run(frames)


def screen(zx):
    return '\n'.join(' '.join(row.split()) for row in zx.screen_text().splitlines() if row.strip())


@unittest.skipUnless(have_plus3(), 'needs the +3 ROMs (plus3-0.rom .. plus3-3.rom, or the +2A ones)')
class Plus3(unittest.TestCase):
    """The +3's own ROM using the drive: +3DOS against disks p3dsk made, and p3dsk against disks +3DOS made."""

    def boot(self, disk=None, model='+3', drives=None, wp=False):
        zx = Speccy(model=model, boot_frames=0)
        if drives:
            zx.fit_fdd(drives)
        if disk is not None:
            zx.insert_disk(disk if isinstance(disk, bytes) else disk.to_edsk(), write_protect=wp)
        zx.run(200)
        return zx

    def test_menu_finds_drive_a(self):
        zx = self.boot()
        self.assertIn('128 +3', screen(zx))
        self.assertIn('Drives A: and M: available.', screen(zx))

    def test_menu_finds_drive_b_when_there_is_one(self):
        self.assertIn('Drives A:, B: and M: available.', screen(self.boot(drives=2)))

    def test_a_plus2a_with_the_interface_calls_itself_a_plus3(self):
        """The +2A's own ROM (v4.1) names the machine by whether it finds a controller (ROM 2 at 1F28h: 2FFD
        not FFh)."""
        bare = self.boot(model='+2a')
        self.assertIn('128 +2A', screen(bare))
        self.assertIn('Drive M: available.', screen(bare))
        fitted = self.boot(model='+2a', drives=1)
        self.assertIn('128 +3', screen(fitted))
        self.assertIn('Drives A: and M: available.', screen(fitted))

    def p3dsk_disk(self, name='HELLO', text=b'Hello from drive A:', line=10):
        d = Disk.plus3()
        d.put(name, basic_line(10, b'\xf5"' + text + b'"'), basic=line)
        return d

    def test_cat_lists_a_disk_p3dsk_made(self):
        zx = self.boot(self.p3dsk_disk())
        menu_then_plus3_basic(zx)
        command(zx, 'cat', 400)
        s = screen(zx)
        self.assertIn('HELLO . 1K', s)
        self.assertIn('172K free', s)

    def test_load_runs_a_program_p3dsk_put_there(self):
        zx = self.boot(self.p3dsk_disk())
        menu_then_plus3_basic(zx)
        command(zx, 'load "hello"', 500)              # its header says LINE 10
        self.assertIn('Hello from drive A:', screen(zx))
        self.assertIn('0 OK, 10:1', screen(zx))

    def test_the_loader_runs_a_disk_called_disk(self):
        zx = self.boot(self.p3dsk_disk('DISK', b'Booted by the Loader'))
        zx.tap('ENTER')                                 # Loader is the first item
        zx.run(600)
        self.assertIn('Booted by the Loader', screen(zx))

    # A bootstrap of omse-ai's own, at FE10h (the +3 manual, ch. 8 pt 26: the Loader enters it with RAM pages
    # 4, 7, 6, 3 mapped and the stack at FE00h): 7FFD first (page 3, where it runs, stays at C000h; ROM's low
    # bit 1), then 1FFD out of the special mode (ROM 3, 48 BASIC); BANKM and BANK678 to match; IY for the
    # ROM; stream 2 opened; the message printed with RST 10h; then the border, for ever.
    BOOT = bytes([
        0xF3,                         # FE10 DI
        0x3E, 0x13,                   # FE11 LD A,13h
        0x01, 0xFD, 0x7F,             # FE13 LD BC,7FFDh
        0xED, 0x79,                   # FE16 OUT (C),A
        0x3E, 0x04,                   # FE18 LD A,04h
        0x06, 0x1F,                   # FE1A LD B,1Fh       (BC = 1FFDh)
        0xED, 0x79,                   # FE1C OUT (C),A      (now ROM 3, pages 5, 2, 3)
        0x32, 0x67, 0x5B,             # FE1E LD (5B67h),A   BANK678
        0x3E, 0x13,                   # FE21 LD A,13h
        0x32, 0x5C, 0x5B,             # FE23 LD (5B5Ch),A   BANKM
        0xFD, 0x21, 0x3A, 0x5C,       # FE26 LD IY,5C3Ah
        0x3E, 0x02,                   # FE2A LD A,2
        0xCD, 0x01, 0x16,             # FE2C CALL 1601h     CHAN-OPEN
        0x21, 0x43, 0xFE,             # FE2F LD HL,FE43h
        0x7E,                         # FE32 LD A,(HL)
        0xFE, 0xFF,                   # FE33 CP FFh
        0x28, 0x04,                   # FE35 JR Z,FE3Bh
        0xD7,                         # FE37 RST 10h
        0x23,                         # FE38 INC HL
        0x18, 0xF7,                   # FE39 JR FE32h
        0xED, 0x5F,                   # FE3B LD A,R
        0xE6, 0x07,                   # FE3D AND 7
        0xD3, 0xFE,                   # FE3F OUT (FEh),A
        0x18, 0xF8,                   # FE41 JR FE3Bh
    ]) + bytes([22, 10, 4]) + b'This disk boots itself.' + bytes([22, 12, 2]) + b'Its own code, run at FE10h.' + b'\xFF'

    def test_a_disk_that_boots_itself(self):
        d = Disk.plus3()
        d.set_boot(self.BOOT)
        self.assertEqual(sum(d.find(0, 0, 1).data) & 0xFF, 3)
        zx = self.boot(d)
        zx.tap('ENTER')                                 # Loader
        zx.run(400)
        s = screen(zx)
        self.assertIn('This disk boots itself.', s)
        self.assertIn('Its own code, run at FE10h.', s)
        self.assertTrue(0xFE3B <= zx.pc <= 0xFE42, hex(zx.pc))
        d.find(0, 0, 1).data[100] ^= 1                  # the sum's no longer 3: not a bootstrap
        zx = self.boot(d)
        zx.tap('ENTER')
        zx.run(400)
        self.assertNotIn('This disk boots itself.', screen(zx))

    def test_format_writes_what_p3dsk_calls_a_plus3_disk(self):
        zx = self.boot(None)
        zx.insert_disk(None)                            # blank: not even formatted
        menu_then_plus3_basic(zx)
        command(zx, 'format "a:"', 2500)
        self.assertIn('0 OK, 0:1', screen(zx))
        got, want = Disk.from_bytes(zx.disk_bytes()), Disk.plus3()
        for c in range(40):
            self.assertEqual([(s.c, s.h, s.r, s.n, bytes(s.data)) for s in got.track(c)],
                             [(s.c, s.h, s.r, s.n, bytes(s.data)) for s in want.track(c)], f'track {c}')
            self.assertEqual(got.gap3[(c, 0)], 82)
        formats = [e for e in zx.fdc_log() if e[1][:1] == b'\x4d']
        self.assertEqual(len(formats), 40)
        self.assertEqual(formats[0][1], bytes([0x4D, 0, 2, 9, 82, 0xE5]))

    def test_save_survives_a_power_cycle_and_p3dsk_reads_it(self):
        zx = self.boot(None)
        zx.insert_disk(Disk.plus3().to_edsk())
        menu_then_plus3_basic(zx)
        command(zx, '10 print "Saved by the +3 itself"', 30)
        command(zx, 'save "fern"', 800)
        command(zx, 'cat', 500)
        self.assertIn('FERN . 1K', screen(zx))
        image = zx.disk_bytes()
        zx.lib.zx_reset(zx.z)                           # the disk stays in the drive
        zx.run(200)
        menu_then_plus3_basic(zx)
        command(zx, 'load "fern"', 600)
        command(zx, 'run', 100)
        self.assertIn('Saved by the +3 itself', screen(zx))
        header, data = Disk.from_bytes(image).get('FERN')
        self.assertEqual(data, basic_line(10, b'\xf5"Saved by the +3 itself"'))
        self.assertEqual((header[15], int.from_bytes(header[16:18], 'little')), (0, len(data)))
        self.assertGreaterEqual(int.from_bytes(header[18:20], 'little'), 0x8000)   # no LINE

    def test_crash_43s_timings(self):
        """CRASH 43 (August 1987, "The Fate of a New Machine"), on one of the first production +3s: "A 32K code
        file takes 21 seconds to SAVE and 18 to LOAD". Measured here from ENTER to the end of the last disk
        command (CRASH's stopwatch will have run a little longer). +3DOS reads a sector a turn: it spends more
        than gap 3's 3 ms between one sector and asking for the next."""
        import ctypes
        zx = self.boot(Disk.plus3())
        menu_then_plus3_basic(zx)
        command(zx, 'clear 32767', 50)
        data = bytes((i * 7 + (i >> 8)) & 0xFF for i in range(32768))
        zx.write(32768, data[:16384])
        ctypes.memmove(zx.lib.zx_bank(zx.z, 0), data[16384:], 16384)   # C000h is bank 0 to BASIC

        def timed(text):
            zx.type(text, verify=False)
            zx.tap('ENTER')
            t0, n0, still = zx.lib.zx_tstates(zx.z), len(zx.fdc_log()), 0
            while still < 100:
                zx.run(5)
                n = len(zx.fdc_log())
                still, n0 = (still + 5 if n == n0 else 0), n
            return (max(e[4] for e in zx.fdc_log() if e[0] >= t0) - t0) / zx.clock

        save = timed('save "crash" code 32768,32768')
        zx.write(32768, bytes(16384))
        ctypes.memmove(zx.lib.zx_bank(zx.z, 0), bytes(16384), 16384)
        zx.run(250)                                     # the motor's off again
        load = timed('load "crash" code')
        got = bytes(zx.read(32768, 16384)) + ctypes.string_at(zx.lib.zx_bank(zx.z, 0), 16384)
        self.assertEqual(got, data)
        self.assertTrue(17 <= save <= 22, save)
        self.assertTrue(15 <= load <= 19, load)

    def test_no_disk(self):
        zx = self.boot()
        menu_then_plus3_basic(zx)
        command(zx, 'cat', 400)
        self.assertIn('Drive A: not ready - Retry,', screen(zx))
        zx.tap('C')
        zx.run(100)
        self.assertIn('Drive not ready, 0:1', screen(zx))

    def test_write_protected(self):
        zx = self.boot(Disk.plus3(), wp=True)
        menu_then_plus3_basic(zx)
        command(zx, '10 print 1', 30)
        command(zx, 'save "x"', 500)
        self.assertIn('Disk is write protected, 0:1', screen(zx))


@unittest.skipUnless(have_plus3(), 'needs the +3 ROMs (plus3-0.rom .. plus3-3.rom, or the +2A ones)')
class Images(unittest.TestCase):
    """What goes in comes out: an EDSK made by p3dsk is the same EDSK after a trip through the drive."""

    def test_round_trip(self):
        zx = Speccy(model='+3')
        d = test_disk(40, 1)
        d.find(3, 0, 2).st2 = 0x40
        zx.insert_disk(d.to_edsk())
        back = Disk.from_bytes(zx.disk_bytes())
        for key, secs in d.tracks.items():
            got = back.track(*key)
            self.assertEqual([(s.c, s.h, s.r, s.n, s.st1, s.st2, bytes(s.data)) for s in secs],
                             [(s.c, s.h, s.r, s.n, s.st1, s.st2, bytes(s.data)) for s in got])

    def test_standard_dsk_loads(self):
        d = test_disk(2, 1)
        e = d.to_edsk()
        std = bytearray(e[:0x100])
        std[0:34] = b'MV - CPCEMU Disk-File\r\nDisk-Info\r\n'
        size = 256 + 9 * 512
        std[0x32:0x34] = size.to_bytes(2, 'little')
        std[0x34:0x100] = bytes(0x100 - 0x34)
        std += e[0x100:0x100 + 2 * size]
        zx = Speccy(model='+3')
        self.assertEqual(zx.insert_disk(bytes(std)), None)
        back = Disk.from_bytes(zx.disk_bytes())
        self.assertEqual(bytes(back.find(1, 0, 9).data), pattern(1, 0, 9))

    def test_bad_image_refused(self):
        zx = Speccy(model='+3')
        with self.assertRaises(ValueError):
            zx.insert_disk(b'not a disk image at all' * 20)


if __name__ == '__main__':
    unittest.main()
