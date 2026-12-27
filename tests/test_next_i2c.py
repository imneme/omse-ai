# SPDX-License-Identifier: GPL-3.0-or-later
#
# Tests of the Next. Copyright (C) 2026 Melissa O'Neill; written by Fern. It's part of omse-ai's Spectrum Next, which
# is a derivative work of the ZX Spectrum Next FPGA core, 3.02.02
# (https://gitlab.com/SpectrumNext/ZX_Spectrum_Next_FPGA), by Victor Trucco, Fabio Belavenuto, Alvin Albrecht and
# others, and is under the GPL as a whole. What's ours in this file you may have under the MIT License as well
# (LICENSE.txt).
#
# This program is free software: you can redistribute it and/or modify it under the terms of the GNU General Public
# License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later
# version. It is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied
# warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. src/next/COPYING is the License, in full.
"""The Next's bit-banged I2C and the optional DS1307 RTC, through DESIGN.md
§9.1 (18) and its rulings only.

The lines (zxnext:3186-3226; ports.txt:334-343): 103Bh is SCL and 113Bh is SDA.
Writing bit 0 = 0 pulls the line low and 1 releases it, latched on CLK_28.
Reading gives "1111111" & the line, sampled on the CPU clock's falling edge;
the lines are open drain with pull-ups (top:2038-2042). The DS1307's behaviour
comes from its datasheet (sources/ds1307/DS1307.pdf, Maxim, rev. 10/08): the
address map on p. 7, the clock and calendar on p. 8, the 2-wire modes on p. 12.
Written by Loam Fern, without reading the builder's code.
"""

import datetime
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_next_regs import Next, needs_next, NextCase, bare  # noqa: E402

SCL, SDA = 0x103B, 0x113B
HALF = 150                                              # t28 per half clock: about 93 kHz, under the DS1307's 100
SECOND = 28_000_000                                     # ruling (e): f_sys at NR 11h = 0
WHEN = datetime.datetime(2026, 11, 6, 13, 45, 30)


class Bus:
    """An I2C master, bit-banged through the two ports as a program would."""

    def __init__(self, zx):
        self.zx = zx

    def set(self, port, level):
        self.zx.io_out(port, level)
        self.zx.run_ticks(HALF)

    def sda(self):
        return self.zx.io_in(SDA) & 1

    def start(self):                                    # SDA falls while SCL is high
        self.set(SDA, 1)
        self.set(SCL, 1)
        self.set(SDA, 0)
        self.set(SCL, 0)

    def stop(self):                                     # SDA rises while SCL is high
        self.set(SDA, 0)
        self.set(SCL, 1)
        self.set(SDA, 1)

    def write(self, byte):
        """Eight bits MSB first, then the ninth clock: True if acknowledged."""
        for i in range(7, -1, -1):
            self.set(SDA, byte >> i & 1)
            self.set(SCL, 1)
            self.set(SCL, 0)
        self.set(SDA, 1)
        self.set(SCL, 1)
        ack = self.sda() == 0
        self.set(SCL, 0)
        return ack

    def read(self, ack=True):
        self.set(SDA, 1)
        byte = 0
        for _ in range(8):
            self.set(SCL, 1)
            byte = byte << 1 | self.sda()
            self.set(SCL, 0)
        self.set(SDA, 0 if ack else 1)
        self.set(SCL, 1)
        self.set(SCL, 0)
        self.set(SDA, 1)
        return byte

    def write_regs(self, pointer, data=b''):
        """Slave receiver mode (p. 12): address + W, the word address, data."""
        self.start()
        acks = [self.write(0xD0), self.write(pointer)] + [self.write(b) for b in data]
        self.stop()
        return acks

    def read_regs(self, count, pointer=None):
        """Slave transmitter mode (p. 12), from `pointer` (a write of the word
        address, then a repeated START) or from wherever the pointer is."""
        self.start()
        if pointer is not None:
            assert self.write(0xD0) and self.write(pointer), 'no acknowledge'
            self.start()
        assert self.write(0xD1), 'no acknowledge'
        out = [self.read(ack=i < count - 1) for i in range(count)]
        self.stop()
        return out


@needs_next
class Lines(NextCase):

    def test_both_lines_idle_high(self):
        for rtc in (False, 'host'):
            with self.subTest(rtc=rtc):
                zx = bare(rtc=rtc)
                self.assertEqual((zx.io_in(SCL), zx.io_in(SDA)), (0xFF, 0xFF),
                                 'released, pulled up; an idle DS1307 pulls nothing down')

    def test_bit_0_pulls_low_or_releases(self):
        for port in (SCL, SDA):
            with self.subTest(port=f'{port:04X}h'):
                zx = bare(rtc=False)
                got = []
                for v in (0x00, 0xFF, 0xFE, 0x01):
                    zx.io_out(port, v)
                    zx.run_ticks(16)
                    got.append(zx.io_in(port))
                self.assertEqual(got, [0xFE, 0xFF, 0xFE, 0xFF], 'only bit 0 counts (zxnext:3196, 3207)')

    def test_the_lines_are_independent(self):
        zx = bare(rtc=False)
        zx.io_out(SCL, 0)
        zx.run_ticks(16)
        self.assertEqual((zx.io_in(SCL), zx.io_in(SDA)), (0xFE, 0xFF))

    def test_a_reset_releases_both(self):
        zx = bare(rtc=False)
        zx.io_out(SCL, 0)
        zx.io_out(SDA, 0)
        zx.reset()
        zx.run_ticks(2000)
        self.assertEqual((zx.io_in(SCL), zx.io_in(SDA)), (0xFF, 0xFF), 'zxnext:3193-3194, 3204-3205')

    def test_events_record_each_change(self):
        zx = bare(rtc=False)
        zx.run_ticks(100)
        zx.i2c_log(True)
        writes = []
        for port, level in [(SCL, 0), (SDA, 0), (SCL, 1), (SDA, 1), (SDA, 1)]:
            writes.append(zx.t28)
            zx.io_out(port, level)
            zx.run_ticks(50)
        ev = zx.i2c_events
        self.assertEqual([(s, d) for _, s, d in ev], [(0, 1), (0, 0), (1, 0), (1, 1)],
                         'a change of either line, and nothing for a write that changes nothing')
        for (t, _, _), w in zip(ev, writes):
            self.assertTrue(w <= t <= w + 2, f'latched on the next 28 MHz edge: write at {w}, change at {t}')


@needs_next
class RTC(NextCase):

    def rtc(self, when=WHEN):
        zx = bare(rtc=when)                             # ruling (18) j: a set start
        return zx, Bus(zx)

    def test_no_rtc_no_acknowledge(self):
        zx = bare(rtc=False)
        bus = Bus(zx)
        bus.start()
        self.assertFalse(bus.write(0xD0), 'rtc=False: no device at 68h (ruling (18) j)')
        bus.stop()

    def test_attached_later_at_a_set_time(self):
        zx = bare(rtc=False)
        zx.i2c_rtc(WHEN)
        self.assertEqual(Bus(zx).read_regs(3, pointer=0), [0x30, 0x45, 0x13])

    def test_detached_again(self):
        zx, bus = self.rtc()
        zx.i2c_rtc(False)
        bus.start()
        self.assertFalse(bus.write(0xD0))
        bus.stop()

    def test_it_answers_with_the_time_in_bcd(self):
        """p. 8, Table 2: 00h seconds (CH in b7), 01h minutes, 02h hours (b6 =
        12-hour mode, clear here), 03h day, 04h date, 05h month, 06h year."""
        zx, bus = self.rtc()
        r = bus.read_regs(7, pointer=0)
        self.assertEqual([r[0], r[1], r[2], r[4], r[5], r[6]], [0x30, 0x45, 0x13, 0x06, 0x11, 0x26])
        self.assertIn(r[3], range(1, 8), 'day of week 1-7, user-defined (p. 8)')

    def test_it_counts_emulated_seconds(self):
        """Ruling (e): seconds = master ticks / f_sys, from the attach."""
        zx, bus = self.rtc()
        zx.run_ticks(SECOND * 3 // 2)
        self.assertEqual(bus.read_regs(1, pointer=0), [0x31])
        zx.run_ticks(SECOND)
        self.assertEqual(bus.read_regs(1, pointer=0), [0x32])

    def test_writing_seconds_resets_the_divider(self):
        """'The divider chain is reset whenever the seconds register is
        written' (p. 8): the next tick is a whole second after the write."""
        zx, bus = self.rtc()
        zx.run_ticks(SECOND // 2)
        self.assertEqual(bus.write_regs(0, b'\x10'), [True, True, True])
        zx.run_ticks(SECOND * 9 // 10)
        self.assertEqual(bus.read_regs(1, pointer=0), [0x10], 'not at the old second boundary')
        zx.run_ticks(SECOND // 5)
        self.assertEqual(bus.read_regs(1, pointer=0), [0x11])

    def test_clock_halt_stops_it(self):
        """CH, bit 7 of register 0, disables the oscillator (p. 8)."""
        zx, bus = self.rtc()
        bus.write_regs(0, b'\xA0')
        zx.run_ticks(SECOND * 2)
        self.assertEqual(bus.read_regs(1, pointer=0), [0xA0])

    def test_ram_and_the_pointer_wrap(self):
        """56 bytes of RAM at 08h-3Fh; past 3Fh the pointer wraps to 00h (p. 7)."""
        zx, bus = self.rtc()
        bus.write_regs(0, b'\x87')                      # halted, so register 0 holds still
        data = bytes((i * 29 + 5) & 0xFF for i in range(56))
        self.assertTrue(all(bus.write_regs(0x08, data)))
        self.assertEqual(bus.read_regs(57, pointer=0x08), list(data) + [0x87])

    def test_12_hour_mode_rolls_the_date_at_midnight(self):
        """Hours b6 = 12-hour mode, b5 = PM (p. 8); the day of week increments at
        midnight (p. 8), so 11:59:59 PM goes to 12:00:00 AM the next day, and
        11:59:59 AM to 12:00:00 PM the same day. (Mutant survivor 6, run 1.)"""
        for hour, want_hour, next_day in [(0x71, 0x52, True), (0x51, 0x72, False)]:
            with self.subTest(hour=f'{hour:02X}h'):
                zx, bus = self.rtc()
                bus.write_regs(0, bytes([0x59, 0x59, hour, 0x03, 0x06, 0x11, 0x26]))
                zx.run_ticks(SECOND * 6 // 5)
                day, date = (0x04, 0x07) if next_day else (0x03, 0x06)
                self.assertEqual(bus.read_regs(7, pointer=0), [0x00, 0x00, want_hour, day, date, 0x11, 0x26])

    def test_leap_years(self):
        """'The end of the month date is automatically adjusted for months with
        fewer than 31 days, including corrections for leap year' (p. 6).
        (Mutant survivor 7, run 1.)"""
        for year, want in [(0x24, [0x29, 0x02]), (0x23, [0x01, 0x03])]:
            with self.subTest(year=f'{year:02X}h'):
                zx, bus = self.rtc()
                bus.write_regs(0, bytes([0x59, 0x59, 0x23, 0x01, 0x28, 0x02, year]))
                zx.run_ticks(SECOND * 6 // 5)
                self.assertEqual(bus.read_regs(7, pointer=0)[4:6], want)

    def test_a_read_is_a_snapshot_from_its_start(self):
        """'The user buffers are synchronized to the internal registers on any
        I2C START' (p. 8). A seconds write resets the divider at its acknowledge
        (p. 8), so the next rollover is a second later; a read whose START comes
        just before it returns 59 seconds and the old minute, however the bytes
        straddle the rollover. (Mutant survivor 8, run 1.)"""
        zx, bus = self.rtc()
        bus.write_regs(0, bytes([0x59, 0x07]))
        done = zx.t28
        bus.write_regs(0)                               # point at 00h, no START of a read yet
        zx.run_ticks(done + SECOND - 8000 - zx.t28)     # the rollover comes about 4650 after
                                                        # START's 300: inside the address byte
        self.assertEqual(bus.read_regs(2), [0x59, 0x07], 'as at the START')
        self.assertEqual(bus.read_regs(2, pointer=0), [0x00, 0x08], 'and then the rollover')

    def test_a_read_starts_where_the_pointer_was_left(self):
        """'If the register pointer is not written to before the initiation of a
        read mode the first address that is read is the last one stored' (p. 12)."""
        zx, bus = self.rtc()
        bus.write_regs(0x05)
        self.assertEqual(bus.read_regs(2), [0x11, 0x26], 'month, year')


def bcd(b):
    return (b >> 4) * 10 + (b & 15)


def as_datetime(r):
    """Registers 00h-06h (p. 8, Table 2) as a datetime, the year as 20xx (ruling (18) j)."""
    h = r[2]
    hour = (bcd(h & 0x1F) % 12 + (12 if h & 0x20 else 0)) if h & 0x40 else bcd(h & 0x3F)
    try:
        return datetime.datetime(2000 + bcd(r[6]), bcd(r[5] & 0x1F), bcd(r[4]), hour, bcd(r[1]), bcd(r[0] & 0x7F))
    except ValueError:
        return None                                     # not a date: the test says so


@needs_next
class DefaultRTC(NextCase):
    """Ruling (18) j (Melissa: "on by default is nice so you get good timestamps
    on files... the time is time of starting the program plus emulated time, not
    actual host time after start"): Next(rtc='host') is the default."""

    def test_on_by_default_at_the_hosts_clock(self):
        before = datetime.datetime.now()
        zx = bare()
        after = datetime.datetime.now()
        r = Bus(zx).read_regs(7, pointer=0)
        self.assertEqual(r[0] & 0x80, 0, 'running: CH clear')
        t = as_datetime(r)
        self.assertIsNotNone(t, f'registers {r} are no date')
        slack = datetime.timedelta(seconds=5)
        self.assertTrue(before - slack <= t <= after + slack, f'{t} against {before}..{after}')

    def test_it_never_rereads_the_host(self):
        """Host time passing without emulated time moves nothing."""
        import time
        zx = bare()
        bus = Bus(zx)
        t1 = as_datetime(bus.read_regs(7, pointer=0))
        self.assertIsNotNone(t1, 'a date')
        time.sleep(3.5)
        t2 = as_datetime(bus.read_regs(7, pointer=0))
        self.assertLessEqual((t2 - t1).total_seconds(), 1, 'only the transactions\' few ms of emulated time')

    def test_the_signature_and_zeroed_ram(self):
        """3Eh = 5Ah 'Z', 3Fh = 58h 'X' (rtcsig.asm:144-148), the rest of RAM
        zero, for every way a DS1307 gets attached."""
        for how in ('default', 'set start', 'attached later'):
            with self.subTest(how):
                if how == 'default':
                    zx = bare()
                elif how == 'set start':
                    zx = bare(rtc='2000-01-01')
                else:
                    zx = bare(rtc=False)
                    zx.i2c_rtc(None)
                r = Bus(zx).read_regs(56, pointer=0x08)
                self.assertEqual(r[-2:], [0x5A, 0x58])
                self.assertEqual(r[:-2], [0] * 54)

    def test_nextzxos_reads_the_signature_round_the_wrap(self):
        """rtcsig.asm:104-142 points at 3Eh and reads ten bytes: the signature,
        then 00h-07h after the wrap (p. 7)."""
        zx = bare(rtc='2026-11-07T09:08:07')
        r = Bus(zx).read_regs(10, pointer=0x3E)
        self.assertEqual(r[:2], [0x5A, 0x58])
        self.assertEqual([r[2], r[3], r[4], r[6], r[7], r[8]], [0x07, 0x08, 0x09, 0x07, 0x11, 0x26])

    def test_a_set_start_is_exact_and_moves_with_emulated_time(self):
        for rtc, want in [('1990-01-01T00:00', [0x00, 0x00, 0x00, 0x01, 0x01, 0x90]),
                          ('2000-01-01', [0x00, 0x00, 0x00, 0x01, 0x01, 0x00]),
                          (datetime.datetime(2026, 11, 7, 9, 0, 0), [0x00, 0x00, 0x09, 0x07, 0x11, 0x26])]:
            with self.subTest(rtc=str(rtc)):
                zx = bare(rtc=rtc)
                bus = Bus(zx)
                r = bus.read_regs(7, pointer=0)
                self.assertEqual([r[0], r[1], r[2], r[4], r[5], r[6]], want, 'exactly the start; year mod 100')
                zx.run_ticks(SECOND * 3 + SECOND // 2)
                self.assertEqual(bus.read_regs(1, pointer=0), [0x03], 'three and a half emulated seconds on')

    def test_the_year_is_two_digits(self):
        """Stored mod 100 (ruling (18) j): 2099 rolls over to 00."""
        zx = bare(rtc='2099-12-31T23:59:59')
        bus = Bus(zx)
        zx.run_ticks(SECOND * 6 // 5)
        r = bus.read_regs(7, pointer=0)
        self.assertEqual([r[0], r[1], r[2], r[4], r[5], r[6]], [0x00, 0x00, 0x00, 0x01, 0x01, 0x00])

    def test_attached_later_at_the_hosts_clock(self):
        zx = bare(rtc=False)
        before = datetime.datetime.now()
        zx.i2c_rtc(None)
        after = datetime.datetime.now()
        t = as_datetime(Bus(zx).read_regs(7, pointer=0))
        self.assertIsNotNone(t, 'a date')
        slack = datetime.timedelta(seconds=5)
        self.assertTrue(before - slack <= t <= after + slack)


if __name__ == '__main__':
    unittest.main()
