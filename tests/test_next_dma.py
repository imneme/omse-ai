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
"""The Next's zxnDMA (device/dma.vhd), through DESIGN.md §9.1 (16) only.

Programmed as a program would, through port 0x6B (or 0x0B, Z80-DMA mode);
watched through dma_events (one per DMA bus cycle, stamped just before the
edge that enters TRANSFERING_READ_1 or TRANSFERING_WRITE_1), busak, memory,
and the port's own read-back. Written from the VHDL by Loam Fern, without
reading the builder's code.

Facts used (dma.vhd, 3.02.02):
- Reset (dma:211-244): both ports' timing 3 clocks, prescaler 0, continuous,
  no auto-restart, read mask 7Fh, status 00E1101T = 3Ah, counter 0.
- A byte is a read cycle with the source port's timing and a write cycle with
  the destination's: 2, 3 or 4 clocks for timing bits 10, 01, 00 (11 is 4)
  (dma:307-324, 359-378). No I/O wait states of the Z80's kind.
- WRITE_1 counts and steps both addresses (inc 01, dec 00, fixed 1x;
  dma:359-399); WRITE_4 goes on while counter < length (dma:426), so a
  block of 0 or 1 moves one byte, and Z80 mode (counter loaded with FFFFh,
  dma:667) one more.
- IDLE clears T every clock (dma:265), so a finished block reads 1Ah.
- A DMA cycle can't reach the DMA's own port (zxnext:2727-2728).
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nextref as ref                                   # noqa: E402
from test_next_regs import Next, needs_next, NextCase, bare  # noqa: E402
from test_next_timing import launch                      # noqa: E402
from test_next_interrupts import main_loop, vector, reached, CODE, F48  # noqa: E402
from test_next_copper import load as load_copper, WAIT as copper_wait, MOVE as copper_move  # noqa: E402
from test_next_copper import NEVER as COPPER_NEVER  # noqa: E402

ZXN, Z80 = 0x6B, 0x0B
DEC, INC, FIXED = 0, 1, 2
BYTE, CONTINUOUS, BURST = 0, 1, 2
T2, T3, T4 = 0b10, 0b01, 0b00                           # timing bytes
A, B = 0x9000, 0xA100                                   # page 4 and page 5 (bank 2): SRAM, uncontended
COUNTING_LOOP = bytes([0xF3, 0x23, 0x18, 0xFD])         # DI; L: INC HL; JR L


def pattern(n, seed=11):
    return bytes((i * 37 + seed) & 0xFF for i in range(n))


def program(zx, a, b, n, ab=True, a_mode=INC, b_mode=INC, a_io=False, b_io=False,
            a_t=None, b_t=None, pre=None, mode=CONTINUOUS, restart=False, port=ZXN,
            enable=True, op=0b01):
    """Disable, WR0-WR5, LOAD and (unless told not to) ENABLE, as io_out writes
    (dma:509-735). a and b are port A's and port B's addresses; ab=True is A -> B;
    op is WR0's bits 1:0 (01 transfer; 10, 11 search on a Zilog)."""
    out = [0x83, 0x78 | ab << 2 | op, a & 0xFF, a >> 8, n & 0xFF, n >> 8]
    out.append(0x04 | a_io << 3 | a_mode << 4 | (a_t is not None) << 6)
    if a_t is not None:
        out.append(a_t)
    more = b_t is not None or pre is not None
    out.append(0x00 | b_io << 3 | b_mode << 4 | more << 6)
    if more:
        out.append((T3 if b_t is None else b_t) | (pre is not None) << 5)
        if pre is not None:
            out.append(pre)
    out += [0x8D | mode << 5, b & 0xFF, b >> 8, 0x82 | restart << 5, 0xCF]
    if enable:
        out.append(0x87)
    for v in out:
        zx.io_out(port, v)


def reads(zx, n, port=ZXN, restart=True):
    """n reads of the read sequence, from its start if restart (WR6 A7h)."""
    if restart:
        zx.io_out(port, 0xA7)
    return [zx.io_in(port) for _ in range(n)]


def machine(**kw):
    """bare, the CPU in a loop counting in HL (so its progress shows)."""
    zx = bare(**kw)
    zx.load(0x8000, COUNTING_LOOP)
    zx.set_regs(pc=0x8000, sp=0x7FF0, hl=0)
    return zx


def cycles(events):
    return [(k, a, v) for _, _, k, a, v in events]


@needs_next
class Registers(NextCase):

    def test_status_and_read_sequence_at_power_on(self):
        zx = machine()
        got = reads(zx, 8, restart=False)
        self.assertEqual(got[:3], [0x3A, 0x00, 0x00],
                         'status 00E1101T with E=1 T=0, then the counter, 0 (dma:241-244, 902)')
        self.assertEqual(got[7], 0x3A, 'mask 7Fh: seven items, then the status again (dma:239)')

    def test_read_mask_picks_and_orders_the_items(self):
        zx = machine()
        zx.write(A, pattern(5))
        program(zx, A, B, 5)
        zx.run_ticks(20000)
        for mask, want, why in [
                (0x06, [0x05, 0x00, 0x05, 0x00], 'counter low, high, again'),
                (0x01, [0x1A, 0x1A, 0x1A], 'status only'),
                (0x18, [0x05, 0x90, 0x05], 'port A low, high, again'),
                (0x60, [0x05, 0xA1, 0x05], 'port B low, high, again'),
                (0x00, [0x1A, 0x1A], 'no bits: the status (dma:859-891)'),
                (0x7E, [0x05, 0x00, 0x05, 0x90, 0x05, 0xA1, 0x05], 'no status: counter first')]:
            zx.io_out(ZXN, 0xBB)
            zx.io_out(ZXN, mask)
            self.assertEqual(reads(zx, len(want), restart=False), want,
                             f'mask {mask:02X}h: {why} (dma:859-891, 900-1125)')
        zx.io_out(ZXN, 0xBB)
        zx.io_out(ZXN, 0x06)
        zx.io_in(ZXN)
        self.assertEqual(reads(zx, 1), [0x05], 'A7h starts the sequence again (dma:694-722)')

    def test_wr4_with_only_bit_4_locks_the_register_writes(self):
        """WR4 with b4 set and b2, b3 clear sends the write sequence to
        R4_BYTE_2 (dma:607-608), whose case is commented out (dma:835-857), so
        `when others => null` (dma:891) keeps it there: every later write is
        lost, C3h included, until a reset (dma:229). Reads still answer.
        (Found by Tally's second-sources reader; checked in the VHDL.)"""
        zx = machine()
        zx.write(A, pattern(4))
        zx.write(B, bytes(4))
        zx.io_out(ZXN, 0x91)
        zx.io_out(ZXN, 0xC3)
        zx.dma_log(True)
        program(zx, A, B, 4)
        zx.run_ticks(20000)
        self.assertEqual(zx.dma_events, [], 'nothing written after 91h reaches the DMA')
        self.assertEqual(zx.read(B, 4), bytes(4))
        self.assertEqual(reads(zx, 3, restart=False), [0x3A, 0x00, 0x00], 'reads still answer')
        zx.reset()
        zx.load(0x8000, COUNTING_LOOP)
        zx.set_regs(pc=0x8000, sp=0x7FF0, hl=0)
        zx.dma_log(True)
        program(zx, A, B, 4)
        zx.run_ticks(20000)
        self.assertEqual(zx.read(B, 4), pattern(4), 'a reset frees it')

    def test_reset_command(self):
        zx = machine()
        zx.write(A, pattern(4))
        program(zx, A, B, 4)
        zx.run_ticks(20000)
        self.assertEqual(reads(zx, 1), [0x1A], 'a finished block')
        zx.io_out(ZXN, 0xC3)
        self.assertEqual(reads(zx, 1), [0x3A], 'C3h: E=1, T=0 (dma:637-646)')

    def test_reset_command_restores_both_timings_and_clears_the_prescaler(self):
        """C3h sets both ports' timing back to 3 clocks and the prescaler to 0
        (dma:641-643). (A mutant survivor, Speccy-Zone's run 1.)"""
        zx = machine()
        zx.dma_log(True)
        program(zx, A, B, 4, a_t=T2, b_t=T4, pre=5, enable=False)
        zx.io_out(ZXN, 0xC3)
        program(zx, A, B, 4)                            # no timing bytes this time
        zx.run_ticks(20000)
        ev = zx.dma_events
        self.assertEqual([b[1] - a[1] for a, b in zip(ev, ev[1:])], [3] * 7,
                         'three clocks each way, and no prescaler between bytes')

    def test_reinitialise_status(self):
        zx = machine()
        zx.write(A, pattern(4))
        program(zx, A, B, 4)
        zx.run_ticks(20000)
        self.assertEqual(reads(zx, 1), [0x1A], 'ended: E=0; and T=0, IDLE clears it (dma:265)')
        zx.io_out(ZXN, 0x8B)
        self.assertEqual(reads(zx, 1), [0x3A], '8Bh: E=1, T=0 (dma:690-692)')


@needs_next
class Transfers(NextCase):

    def test_memory_to_memory_a_to_b(self):
        zx = machine()
        p = pattern(16)
        zx.write(A, p)
        zx.write(B, bytes(16))
        zx.dma_log(True)
        program(zx, A, B, 16)
        zx.run_ticks(20000)
        self.assertEqual(zx.read(B, 16), p, 'the block copied')
        self.assertEqual(zx.read(A, 16), p, 'the source untouched')
        want = [c for i in range(16) for c in [('mr', A + i, p[i]), ('mw', B + i, p[i])]]
        self.assertEqual(cycles(zx.dma_events), want, 'one read then one write per byte, in order')
        self.assertFalse(zx.busak, 'the bus given back at the end')
        self.assertEqual(reads(zx, 7), [0x1A, 16, 0, 0x10, 0x90, 0x10, 0xA1],
                         'status ended; counter 16; port A (the source) and B one past the block')

    def test_b_to_a_decrementing_into_a_fixed_address(self):
        zx = machine()
        p = pattern(16, seed=3)
        zx.write(B, p)
        zx.write(A, bytes([0xEE, 0xEE]))
        zx.dma_log(True)
        program(zx, A, B + 15, 16, ab=False, a_mode=FIXED, b_mode=DEC)
        zx.run_ticks(20000)
        want = [c for i in range(16) for c in [('mr', B + 15 - i, p[15 - i]), ('mw', A, p[15 - i])]]
        self.assertEqual(cycles(zx.dma_events), want, 'B -> A: B counts down, A stays')
        self.assertEqual(zx.read(A, 2), bytes([p[0], 0xEE]), 'the last byte read is the one left')
        self.assertEqual(reads(zx, 7), [0x1A, 16, 0, 0x00, 0x90, 0xFF, 0xA0],
                         'port A is the destination now (fixed); port B one below the block')

    def test_block_lengths(self):
        for length, port, n in [(0, ZXN, 1), (1, ZXN, 1), (5, ZXN, 5),
                                (0, Z80, 1), (1, Z80, 2), (5, Z80, 6)]:
            with self.subTest(length=length, port=f'{port:02X}h'):
                self.assertEqual(ref.dma_block_bytes(length, port == Z80), n)
                zx = machine()
                zx.write(A, pattern(8))
                zx.write(B, bytes([0xEE] * 8))
                zx.dma_log(True)
                program(zx, A, B, length, port=port)
                zx.run_ticks(20000)
                self.assertEqual(sum(1 for e in zx.dma_events if e[2] == 'mw'), n,
                                 f'length {length} through port {port:02X}h moves {n}')
                self.assertEqual(zx.read(B, 8), pattern(8)[:n] + bytes([0xEE] * (8 - n)))
                count = n if port == ZXN else n - 1
                self.assertEqual(reads(zx, 3, port=port)[1:], [count & 0xFF, count >> 8],
                                 'the counter counts up from 0 (or FFFFh in Z80 mode)')

    def test_continue_goes_on_from_where_it_stopped(self):
        zx = machine()
        p = pattern(8)
        zx.write(A, p)
        zx.dma_log(True)
        program(zx, A, B, 4)
        zx.run_ticks(20000)
        self.assertEqual(reads(zx, 1), [0x1A])
        zx.io_out(ZXN, 0xD3)
        self.assertEqual(reads(zx, 3), [0x3A, 0, 0], 'D3h: E=1 and the counter cleared (dma:670-676)')
        zx.io_out(ZXN, 0x87)
        zx.run_ticks(20000)
        self.assertEqual([(k, a) for k, a, v in cycles(zx.dma_events) if k == 'mw'],
                         [('mw', B + i) for i in range(8)], 'the addresses carried on')
        self.assertEqual(zx.read(B, 8), p)

    def test_auto_restart_reloads_the_addresses(self):
        zx = machine()
        zx.write(A, pattern(3))
        zx.dma_log(True)
        program(zx, A, B, 3, restart=True, pre=8, mode=BURST)  # burst: the CPU gets to stop it
        for _ in range(200000):
            zx.run_ticks(1)
            if len(zx.dma_events) >= 20 and not zx.busak:
                break
        zx.io_out(ZXN, 0x83)
        got = [a for k, a, v in cycles(zx.dma_events) if k == 'mr']
        self.assertGreaterEqual(len(got), 10, 'more than three blocks')
        self.assertEqual(got, [A + i % 3 for i in range(len(got))], 'each block from the start again')
        n = len(zx.dma_events)
        zx.run_ticks(20000)
        self.assertEqual(len(zx.dma_events), n, '83h stops it')

    def test_z80_mode_auto_restart_blocks_are_length_plus_one(self):
        """FINISH_DMA's reload loads the counter with FFFFh in Z80 mode
        (dma:482-486), so every restarted block moves length + 1, like the first.
        (A mutant survivor, Speccy-Zone's run 1.)"""
        zx = machine()
        zx.write(A, pattern(4))
        zx.dma_log(True)
        program(zx, A, B, 2, restart=True, pre=8, mode=BURST, port=Z80)
        for _ in range(200000):
            zx.run_ticks(1)
            if len(zx.dma_events) >= 20 and not zx.busak:
                break
        zx.io_out(Z80, 0x83)
        got = [a for k, a, v in cycles(zx.dma_events) if k == 'mr']
        self.assertGreaterEqual(len(got), 10)
        self.assertEqual(got, [A + i % 3 for i in range(len(got))], 'blocks of three from length 2')

    def test_wr0_search_codes_still_transfer(self):
        """WR0 is any base byte with b7 = 0 and bits 1:0 not 00 (dma:513): 10
        and 11 (search, search/transfer on a Zilog) set the direction and take
        their follow-on bytes like 01. (A mutant survivor, Speccy-Zone's run 1.)"""
        for op in (0b10, 0b11):
            for ab in (True, False):
                with self.subTest(op=op, ab=ab):
                    zx = machine()
                    src, dst = (A, B) if ab else (B, A)
                    zx.write(src, pattern(6, seed=op))
                    zx.write(dst, bytes(6))
                    program(zx, A, B, 6, ab=ab, op=op)
                    zx.run_ticks(20000)
                    self.assertEqual(zx.read(dst, 6), pattern(6, seed=op))

    def test_the_dma_cannot_program_itself(self):
        zx = machine()
        zx.write(A, bytes([0x83] * 8))                  # "disable", eight times
        zx.dma_log(True)
        program(zx, A, ZXN, 8, b_mode=FIXED, b_io=True)
        zx.run_ticks(20000)
        self.assertEqual([k for k, a, v in cycles(zx.dma_events)], ['mr', 'iw'] * 8,
                         'all eight written to port 6Bh, none reaching the DMA (zxnext:2727-2728)')
        self.assertEqual(reads(zx, 1), [0x1A], 'and the block ended normally')


@needs_next
class IOCycles(NextCase):

    def test_memory_to_a_port(self):
        zx = machine()
        p = pattern(4, seed=0x40)
        zx.write(A, p)
        zx.io_out(0x243B, 0x7F)                         # NR 7Fh, the user register
        zx.dma_log(True)
        program(zx, A, 0x253B, 4, b_mode=FIXED, b_io=True)
        zx.run_ticks(20000)
        ev = zx.dma_events
        self.assertEqual(cycles(ev), [c for i in range(4) for c in
                                      [('mr', A + i, p[i]), ('iw', 0x253B, p[i])]])
        self.assertEqual(zx.nr_read(0x7F), p[3], 'each write a real port write: NR 7Fh holds the last')
        self.assertEqual([b[1] - a[1] for a, b in zip(ev, ev[1:])], [3] * 7,
                         'three clocks each, I/O included: no automatic wait (dma:307-378)')

    def test_a_port_to_memory(self):
        zx = machine()
        zx.write(B, bytes(4))
        zx.io_out(0x243B, 0x00)                         # NR 00h, the machine ID: 0Ah
        zx.dma_log(True)
        program(zx, 0x253B, B, 4, a_mode=FIXED, a_io=True)
        zx.run_ticks(20000)
        self.assertEqual(cycles(zx.dma_events), [c for i in range(4) for c in
                                                 [('ir', 0x253B, 0x0A), ('mw', B + i, 0x0A)]])
        self.assertEqual(zx.read(B, 4), bytes([0x0A] * 4))


    def test_the_spi_wait_holds_every_dma_cycle(self):
        """Port EBh: the SPI master (clocked by the CPU clock) begins at idle or
        at state 15 while the strobe is up (spi:82), and its wait is low unless
        idle or just past state 15 (spi:177). It gates every DMA cycle, not just
        the port's (zxnext:1803). So the read strobe, held by the wait, is still
        up at state 15 and begins a second transfer (D-15), and the next cycle,
        a memory one, waits for that: 34 clocks and two transfers a byte.
        (Kelp's reading; I had missed the second wait, and her core showed me.)"""
        for name, args, want in [
                ('EBh -> memory', dict(a=0x00EB, b=B, a_mode=FIXED, a_io=True), [18, 16] * 5 + [18]),
                ('memory -> EBh', dict(a=A, b=0x00EB, b_mode=FIXED, b_io=True), [3] + [18, 16] * 5)]:
            with self.subTest(name):
                zx = machine()
                zx.dma_log(True)
                program(zx, n=6, **args)
                zx.run_ticks(20000)
                ev = zx.dma_events
                self.assertEqual(len(ev), 12)
                self.assertEqual([b[1] - a[1] for a, b in zip(ev, ev[1:])], want)


@needs_next
class Timing(NextCase):

    def intervals(self, zx):
        ev = zx.dma_events
        return [b[1] - a[1] for a, b in zip(ev, ev[1:])], [b[0] - a[0] for a, b in zip(ev, ev[1:])]

    def test_cycle_lengths_follow_each_ports_timing(self):
        for a_t, b_t in [(T2, T2), (T3, T3), (T4, T4), (T2, T4), (T4, T2), (0b11, T3)]:
            for ab in (True, False):
                with self.subTest(a=a_t, b=b_t, ab=ab):
                    zx = machine()
                    zx.dma_log(True)
                    program(zx, A, B, 8, ab=ab, a_t=a_t, b_t=b_t)
                    zx.run_ticks(20000)
                    r = ref.DMA_TIMING[a_t if ab else b_t]
                    w = ref.DMA_TIMING[b_t if ab else a_t]
                    clocks, ticks = self.intervals(zx)
                    self.assertEqual(len(clocks), 15)
                    self.assertEqual(clocks, [r, w] * 7 + [r],
                                     f'reads with the source port\'s timing ({r}), writes with the '
                                     f'destination\'s ({w}) (dma:307-324, 359-378)')
                    self.assertEqual(ticks, [8 * c for c in clocks], '3.5 MHz, uncontended')

    def test_prescaler_in_continuous_mode(self):
        for speed, m in [(0, 8), (1, 4), (2, 2), (3, 1)]:
            for pre in (10, 40):
                with self.subTest(speed=speed, prescaler=pre):
                    zx = machine(speed=speed)
                    zx.dma_log(True)
                    program(zx, A, B, 4, pre=pre)
                    zx.run_ticks(4 * 32 * pre + 20000)
                    ev = [e for e in zx.dma_events if e[2] == 'mr']
                    self.assertEqual(len(ev), 4)
                    want = ref.dma_period(3, 3, pre, m)
                    self.assertEqual([b[1] - a[1] for a, b in zip(ev, ev[1:])], [want] * 3,
                                     f'{want} clocks from byte to byte (nextref.dma_period)')
                    self.assertEqual([b[0] - a[0] for a, b in zip(ev, ev[1:])],
                                     [32 * pre + 3 * m] * 3,
                                     '32 t28 a prescaler unit at any speed, plus three clocks')

    def test_port_timing_resets_keep_the_prescaler(self):
        """C7h and CBh reset only their port's timing (dma:647-651); only C3h
        clears the prescaler (dma:643). (The wiki says all three do: probe.)"""
        zx = machine()
        zx.dma_log(True)
        program(zx, A, B, 4, a_t=T2, b_t=T2, pre=10, enable=False)
        zx.io_out(ZXN, 0xC7)
        zx.io_out(ZXN, 0xCB)
        zx.io_out(ZXN, 0x87)
        zx.run_ticks(4 * 32 * 10 + 20000)
        ev = zx.dma_events
        self.assertEqual(len(ev), 8)
        self.assertEqual([b[1] - a[1] for a, b in zip(ev, ev[1:])][0::2], [3] * 4,
                         'reads back to 3 clocks')
        self.assertEqual([b[1] - a[1] for a, b in zip(ev[0::2], ev[2::2])], [ref.dma_period(3, 3, 10, 8)] * 3,
                         'and the prescaler still spaces the bytes')

    def test_the_prescaler_works_in_z80_mode_too(self):
        """dma:424 and 451 have no mode term. (The wiki says zxnDMA mode only: probe.)"""
        zx = machine()
        zx.dma_log(True)
        program(zx, A, B, 3, pre=10, port=Z80)
        zx.run_ticks(4 * 32 * 10 + 20000)
        ev = [e for e in zx.dma_events if e[2] == 'mr']
        self.assertEqual(len(ev), 4, 'Z80 mode: length + 1')
        self.assertEqual([b[1] - a[1] for a, b in zip(ev, ev[1:])], [ref.dma_period(3, 3, 10, 8)] * 3)

    def out_then_sled(self, n, **kw):
        """Program the DMA but leave it disabled; the CPU runs LD A,87h;
        OUT (6Bh),A then a sled of ADD HL,BC (M-cycles 4, 4, 3: t80n_mcode:891-935).
        Returns (cpu_clocks at the OUT's fetch, the events)."""
        zx = bare()
        zx.load(0x8100, bytes([0x3E, 0x87, 0xD3, 0x6B] + [0x09] * 3000 + [0x18, 0xFE]))
        zx.dma_log(True)
        program(zx, A, B, n, enable=False, **kw)
        launch(zx, 0x8100)
        self.assertTrue(zx.run_until_pc(0x8102, max_ticks=10**6))
        c0 = zx.cpu_clocks
        zx.run_ticks(n * 32 * 30 + 20000)
        return c0, zx.dma_events

    def test_an_out_starts_the_dma_at_the_next_mcycle_end(self):
        """The OUT's IORQ/WR fall at the rising edge after its first I/O T-state
        (t80na:151-154, 334-356), and the DMA sees the write at its next rising
        edge (dma:500-505), asks for the bus one later, and the T80N samples that
        one later still (t80n:1663): too late for the OUT's own T_Res, so the
        grant comes at the end of the next instruction's M1 (t80n:1742-1747).
        From the OUT's fetch: 11 clocks of OUT, 4 of the M1, READ_1 at the 17th
        edge, stamped c0 + 16. (Mutant survivors 4 and 5, Speccy-Zone's run 1.)"""
        c0, ev = self.out_then_sled(4)
        self.assertEqual(len(ev), 8)
        self.assertEqual(ev[0][1] - c0, 16)

    def test_burst_grants_wait_for_the_cpus_mcycle_ends(self):
        """Burst mode with a prescaler: each byte's renewed request is granted
        only where one of the CPU's M-cycles ends, internal ones included
        (nextref.dma_burst_reads). Prescalers 20, 21, 22 put the grants at the
        ends of the M1, the first internal M-cycle and the second."""
        seen = set()
        for pre in (20, 21, 22):
            with self.subTest(prescaler=pre):
                c0, ev = self.out_then_sled(6, pre=pre, mode=BURST)
                want, grants = ref.dma_burst_reads(16, 6, 3, 3, pre, 8, [4, 4, 3], 0)
                self.assertEqual([e[1] - c0 for e in ev if e[2] == 'mr'], want)
                seen |= set(grants)
        self.assertEqual(seen, {0, 1, 2}, 'grants at every kind of M-cycle end')

    def test_the_speed_waits_for_the_dma_to_let_go(self):
        """cpu_speed (and NR 08h's contention disable) are copied only at an edge
        where the DMA isn't holding the bus (zxnext:5714). A copper MOVE of 3 to
        NR 07h mid-block takes effect only after BUSAK falls. (Speccy-Zone's
        finding in the core, run 1.)"""
        zx = machine(timing='48k')
        v = zx.cvc + 20 if zx.cvc + 20 < 300 else 10
        load_copper(zx, [copper_wait(v), copper_move(0x07, 0x03), COPPER_NEVER])
        zx.dma_log(True)
        program(zx, 0xA000, 0xC000, 9000, a_mode=FIXED, b_mode=FIXED)
        zx.nr_write(0x62, 0x40)
        passed = False
        for _ in range(9000 * 6 * 8 // 64 + 2000):
            zx.run_ticks(64)
            if not zx.busak and len(zx.dma_events) >= 18000:
                break
            if zx.busak:
                passed |= zx.cvc > v
                self.assertEqual(zx.speed, 0, f'the speed changed with the bus held '
                                              f'({len(zx.dma_events)} cycles in)')
        self.assertTrue(passed, 'the copper\'s line came and went inside the block')
        ev = zx.dma_events
        self.assertEqual(len(ev), 18000)
        self.assertTrue(all(b[0] - a[0] == 8 * (b[1] - a[1]) for a, b in zip(ev, ev[1:])),
                        'every DMA clock at 3.5 MHz')
        zx.run_ticks(200)
        self.assertEqual(zx.speed, 3, 'then 28 MHz')
        self.assertEqual(zx.nr_read(0x07) & 0x03, 0x03, 'the copper did write it')

    def test_continuous_mode_keeps_the_bus(self):
        zx = machine()
        zx.dma_log(True)
        program(zx, A, B, 32)
        for _ in range(20000):
            if zx.dma_events:
                break
            zx.run_ticks(1)
        self.assertTrue(zx.dma_events, 'the transfer never began')
        hl = zx.regs()['hl']
        for _ in range(64 * 3 * 8 + 100):
            if len(zx.dma_events) >= 64:
                break
            self.assertTrue(zx.busak, f'busak dropped after {len(zx.dma_events)} cycles')
            zx.run_ticks(1)
        self.assertEqual(len(zx.dma_events), 64, 'all 32 bytes, three clocks a cycle')
        self.assertEqual(zx.regs()['hl'], hl, 'the CPU did nothing meanwhile')
        clocks, _ = self.intervals(zx)
        self.assertEqual(sum(clocks), 63 * 3, 'cpu_clocks counts on through the DMA\'s cycles')
        zx.run_ticks(20000)
        self.assertFalse(zx.busak)
        self.assertGreater(zx.regs()['hl'], hl, 'and the CPU runs again after')

    def test_burst_mode_gives_the_bus_back_while_it_waits(self):
        pre = 20
        zx = machine()
        zx.dma_log(True)
        program(zx, A, B, 6, pre=pre, mode=BURST)
        trace = []                                      # (events so far, busak, HL) after each tick
        for _ in range(6 * 32 * pre + 20000):
            zx.run_ticks(1)
            trace.append((len(zx.dma_events), zx.busak, zx.regs()['hl']))
            if trace[-1][0] == 12 and not zx.busak:
                break
        self.assertEqual(len(zx.dma_events), 12)
        for i in range(1, 6):                           # between byte i-1's write and byte i's read
            gap = [t for t in trace if t[0] == 2 * i]
            self.assertTrue(gap and not all(t[1] for t in gap),
                            f'busak low between bytes {i - 1} and {i} (dma:439-447)')
            self.assertNotEqual(gap[0][2], gap[-1][2], f'the CPU ran between bytes {i - 1} and {i}')
        ev = [e for e in zx.dma_events if e[2] == 'mr']
        least = 8 * (ref.dma_period(3, 3, pre, 8) + 1)
        for a, b in zip(ev, ev[1:]):
            self.assertTrue(least <= b[0] - a[0] <= least + 8 * 24,
                            f'byte to byte {b[0] - a[0]} t28: at least the continuous period and '
                            f'one more clock to ask for the bus ({least}), then the CPU\'s answer')

    def test_status_mid_block(self):
        zx = machine()
        zx.dma_log(True)
        program(zx, A, B, 4, pre=20, mode=BURST)
        for _ in range(4 * 32 * 20 + 20000):
            if len(zx.dma_events) >= 2 and not zx.busak:
                break
            zx.run_ticks(1)
        self.assertEqual(len(zx.dma_events), 2, 'one byte, then the bus given back to wait')
        self.assertEqual(reads(zx, 3), [0x3B, 1, 0], 'one byte done: E=1, T=1; counter 1')

    def test_28mhz_read_wait_reaches_the_dma(self):
        """zxnext:3131-3135: at 28 MHz an SRAM read's first clock after the strobe
        drops WAIT for one clock; the DMA samples WAIT on the falling edge and
        tests it in READ_4 (dma:139-145, 342). A 2-clock read is in READ_4
        by then and waits one clock; a 3-clock read is still in READ_3 and
        doesn't. Writes never wait."""
        for a_t, b_t, r, w in [(T2, T2, 3, 2), (T3, T3, 3, 3), (T4, T2, 4, 2), (T2, T4, 3, 4)]:
            with self.subTest(a=a_t, b=b_t):
                zx = machine(speed=3)
                zx.dma_log(True)
                program(zx, A, B, 6, a_t=a_t, b_t=b_t)
                zx.run_ticks(20000)
                clocks, ticks = self.intervals(zx)
                self.assertEqual(clocks, [r, w] * 5 + [r])
                self.assertEqual(ticks, clocks, '28 MHz: a t28 a clock')


ISR = bytes([0x3A, 0x00, 0x98, 0x3C, 0x32, 0x00, 0x98,   # LD A,(9800h); INC A; LD (9800h),A
             0xFB, 0xED, 0x4D])                           # EI; RETI (at 9208h)
BLOCK = 30000                                           # fixed to fixed: about 2.6 frames at 48K


@needs_next
class Interrupts(NextCase):
    """NEXT-MACHINE §6.6. In hardware IM2 mode a source whose bit is set in NR
    CC-CE drives im2_dma_int from its request until RETI (im2d:151;
    zxnext:1916-1917), which holds the DMA's delay (zxnext:1960-1967): the DMA
    gives the bus up after the byte under way (dma:426-428) and waits in
    START_DMA (dma:269-275); RETI's own states keep it waiting through the pops
    (im2c:184-189, 238). In pulse mode the IM2 devices are held in reset
    (im2p:105), so nothing but an NMI interrupts a transfer."""

    def setup(self, c0, cc, n=BLOCK, pre=None):
        zx = bare(timing='48k')
        zx.nr_write(0x03, 0x00)                         # boot ROM off (see test_next_interrupts)
        zx.nr_write(0xC0, c0)
        zx.nr_write(0xCC, cc)
        loop = main_loop(zx, 2)
        zx.load(0x9200, ISR)
        vector(zx, 0x90, (c0 & 0xE0) | 11 << 1, 0x9200)  # the ULA's vector
        vector(zx, 0x90, 0xFF, 0x9200)                  # pulse mode's
        launch(zx, CODE)
        self.assertTrue(zx.run_until_pc(0x9200, max_ticks=2 * F48), 'a first interrupt, DMA idle')
        self.assertTrue(zx.run_until_pc(loop, max_ticks=F48))   # back, nothing pending: the next
        zx.poke(0x9800, 0)                                      # one is about a frame away
        zx.dma_log(True)
        program(zx, 0xA000, 0xC000, n, a_mode=FIXED, b_mode=FIXED, pre=pre)
        return zx

    def test_a_prescaled_continuous_transfer_never_yields(self):
        """With a prescaler that's due, WRITE_4 goes to WAITING_CYCLES before it
        looks at the delay (dma:424-432), and in continuous mode WAITING_CYCLES
        returns to WAITING_ACK without looking at it either (dma:451-462). So an
        enabled IM2 source still waits for the block. (Kelp's reading; mine too.)"""
        zx = self.setup(0xA1, 0x01, n=4000, pre=10)     # 43 clocks a byte: about 2.5 frames
        self.assertTrue(zx.run_until_pc(0x9200, max_ticks=4 * F48))
        self.assertEqual(len(zx.dma_events), 8000, 'the handler only after the block')

    def test_an_enabled_im2_source_takes_the_bus_between_bytes(self):
        zx = self.setup(0xA1, 0x01)                     # hardware IM2; NR CC b0: the ULA
        self.assertTrue(zx.run_until_pc(0x9200, max_ticks=2 * F48), 'the ULA\'s handler')
        n = len(zx.dma_events)
        self.assertTrue(0 < n < 2 * BLOCK, f'entered mid-block ({n} cycles done)')
        self.assertEqual(n % 2, 0, 'between bytes')
        self.assertFalse(zx.busak)
        self.assertTrue(zx.run_until_pc(0x9208, max_ticks=F48))
        self.assertEqual(len(zx.dma_events), n, 'the DMA stays off the bus through the handler')
        for _ in range(4000):
            zx.run_ticks(1)
            if len(zx.dma_events) > n:
                break
        self.assertGreater(len(zx.dma_events), n, 'the DMA came back')
        self.assertEqual(zx.regs()['sp'], 0x7FF0, 'only after RETI\'s pops (im2c:184-189)')
        zx.run_ticks(4 * F48)
        self.assertEqual(len(zx.dma_events), 2 * BLOCK, 'and finished the block')
        self.assertGreaterEqual(zx.peek(0x9800), 2, 'every interrupt in the block served')

    def test_without_its_enable_the_interrupt_waits_for_the_block(self):
        zx = self.setup(0xA1, 0x00)
        self.assertTrue(zx.run_until_pc(0x9200, max_ticks=4 * F48))
        self.assertEqual(len(zx.dma_events), 2 * BLOCK, 'continuous mode kept the bus to the end')

    def nmi_setup(self, cc):
        """The multiface NMI raised by a copper MOVE to NR 02h mid-block (the CPU
        can't write it then: the DMA has the bus). It needs config mode left
        (zxnext:2061), NR 06h b3 (zxnext:2049, 5105) and the multiface enabled
        (NR 83h b1, FFh at power-on; zxnext:2374); its ROM (SRAM page 0Ah,
        zxnext:2989-2991) holds the handler, RETN, at 0066h."""
        zx = machine(timing='48k')
        zx.nr_write(0x03, 0x01)                         # leave config mode: a 48K
        zx.nr_write(0x06, zx.nr_read(0x06) | 0x08)
        zx.nr_write(0xCC, cc)
        for base in (0x14000, ref.ROM_SRAM[0]):         # the multiface's ROM, and ROM 0 should it not page in
            zx.sram[base + 0x66], zx.sram[base + 0x67] = 0xED, 0x45
        load_copper(zx, [copper_wait(100), copper_move(0x02, 0x08), COPPER_NEVER])
        zx.dma_log(True)
        program(zx, 0xA000, 0xC000, BLOCK, a_mode=FIXED, b_mode=FIXED)
        zx.nr_write(0x62, 0x40)                         # copper: run once from the start
        return zx

    def test_an_nmi_takes_the_bus_when_nr_cc_bit_7_says(self):
        """NR CC b7 lets nmi_activated hold the DMA's delay (zxnext:1966), in any
        interrupt mode; RETN's states keep it through the pops (im2c:238)."""
        zx = self.nmi_setup(0x80)
        self.assertTrue(zx.run_until_pc(0x0066, max_ticks=2 * F48), 'the NMI')
        n = len(zx.dma_events)
        self.assertTrue(0 < n < 2 * BLOCK, f'taken mid-block ({n} cycles done)')
        self.assertEqual(n % 2, 0, 'between bytes')
        self.assertFalse(zx.busak)
        for _ in range(4000):
            zx.run_ticks(1)
            if len(zx.dma_events) > n:
                break
        self.assertGreater(len(zx.dma_events), n, 'the DMA came back')
        self.assertEqual(zx.regs()['sp'], 0x7FF0, 'only after RETN\'s pops')
        zx.run_ticks(4 * F48)
        self.assertEqual(len(zx.dma_events), 2 * BLOCK, 'and finished the block')

    def test_without_nr_cc_bit_7_the_nmi_waits_for_the_block(self):
        zx = self.nmi_setup(0x00)
        self.assertTrue(zx.run_until_pc(0x0066, max_ticks=4 * F48), 'the NMI, in the end')
        self.assertEqual(len(zx.dma_events), 2 * BLOCK, 'continuous mode kept the bus to the end')

    def test_pulse_mode_never_interrupts_the_dma(self):
        zx = self.setup(0xA0, 0x01)                     # pulse mode, NR CC b0 set all the same
        self.assertTrue(zx.run_until_pc(0x9200, max_ticks=4 * F48))
        self.assertEqual(len(zx.dma_events), 2 * BLOCK, 'the IM2 devices are held in reset (im2p:105)')


SLED = 0x8200                                           # main line: NOPs, so a freeze ends an instruction


@needs_next
class AtTheRelease(NextCase):
    """The T80N's input synchroniser samples INT and NMI on every clock under
    CEN (t80n:1651-1670; CEN is tied high, t80na:146), not under ClkEn, so
    while the DMA holds the bus a pending interrupt is already seen. The edge
    that drops BUSAK starts the next M-cycle in the same branch, and at an
    instruction's end that branch takes the interrupt or NMI cycle
    (t80n:1738-1770). So no main-line instruction runs between the release and
    the acknowledge: the address pushed is the PC the CPU was frozen at.
    (TX-1696's logo on Melissa's Next; Kelp's reading.)"""

    def machine(self, c0=0xA1, cc=0x01, di=False, nmi=False):
        zx = bare(timing='48k')
        if nmi:
            zx.nr_write(0x03, 0x01)                     # out of config mode for the NMI (zxnext:2061)
            zx.nr_write(0x06, zx.nr_read(0x06) | 0x08)
            for base in (0x14000, ref.ROM_SRAM[0]):
                zx.sram[base + 0x66], zx.sram[base + 0x67] = 0xED, 0x45   # RETN
        else:
            zx.nr_write(0x03, 0x00)                     # boot ROM off
        zx.nr_write(0xC0, c0)
        zx.nr_write(0xCC, cc)
        head = [0xF3, 0x3E, 0x90, 0xED, 0x47, 0xED, 0x5E] + ([] if di else [0xFB])   # DI; LD I,90h; IM 2; EI
        zx.load(CODE, bytes(head + [0xC3, SLED & 0xFF, SLED >> 8]))
        zx.load(SLED, bytes([0x00] * 3000 + [0xC3, SLED & 0xFF, SLED >> 8]))
        zx.load(0x9200, ISR)
        vector(zx, 0x90, (c0 & 0xE0) | 11 << 1, 0x9200)
        zx.poke(0x9800, 0)
        launch(zx, CODE)
        self.assertTrue(zx.run_until_pc(SLED, max_ticks=10**6))
        if not di and not nmi:
            self.assertTrue(zx.run_until_pc(0x9200, max_ticks=2 * F48), 'a first interrupt, DMA idle')
            self.assertTrue(zx.run_until_pc(SLED + 1, SLED + 2999, max_ticks=F48), 'back in the sled')
        zx.dma_log(True)
        return zx

    def frozen_pc(self, zx):
        for _ in range(20000):
            zx.run_ticks(8)
            if zx.busak:
                return zx.regs()['pc']
        self.fail('the DMA never took the bus')

    def pushed(self, zx):
        sp = zx.regs()['sp']
        return zx.peek(sp) | zx.peek(sp + 1) << 8

    def test_an_im2_interrupt_is_acknowledged_at_the_release(self):
        zx = self.machine()
        program(zx, 0xA000, 0xC000, BLOCK, a_mode=FIXED, b_mode=FIXED)
        pc = self.frozen_pc(zx)
        self.assertTrue(reached(zx, 0x9200, 2 * F48), 'the ULA\'s handler')
        self.assertTrue(0 < len(zx.dma_events) < 2 * BLOCK, 'mid-block')
        self.assertEqual(self.pushed(zx), pc, 'no NOP ran between the release and the acknowledge')

    def nmi_block(self, cc):
        zx = self.machine(cc=cc, nmi=True)
        load_copper(zx, [copper_wait(100), copper_move(0x02, 0x08), COPPER_NEVER])
        program(zx, 0xA000, 0xC000, BLOCK, a_mode=FIXED, b_mode=FIXED)
        zx.nr_write(0x62, 0x40)
        return zx

    def test_an_nmi_that_breaks_the_burst_is_taken_at_the_release(self):
        zx = self.nmi_block(0x80)                       # NR CC b7: the NMI breaks the transfer
        pc = self.frozen_pc(zx)
        self.assertTrue(reached(zx, 0x0066, 2 * F48))
        self.assertTrue(0 < len(zx.dma_events) < 2 * BLOCK, 'mid-block')
        self.assertEqual(self.pushed(zx), pc)

    def test_an_nmi_during_the_freeze_is_taken_when_the_block_ends(self):
        """Without NR CC b7 the transfer runs on; the NMI's edge, caught during
        the freeze (NMI_s, t80n:1664-1668), is taken as the bus comes back."""
        zx = self.nmi_block(0x00)
        pc = self.frozen_pc(zx)
        self.assertTrue(reached(zx, 0x0066, 4 * F48))
        self.assertEqual(len(zx.dma_events), 2 * BLOCK, 'after the block')
        self.assertEqual(self.pushed(zx), pc)

    def test_with_di_nothing_is_taken_and_the_dma_waits(self):
        """With interrupts off the CPU never acknowledges, so an enabled source's
        request stays (im2d:104-118) and im2_dma_int keeps the DMA in START_DMA
        (zxnext:1966; dma:269-275): after a frame's interrupt the transfer never
        starts, the CPU runs on through its NOPs, and no handler runs. With the
        source's NR CC bit clear the same transfer runs."""
        for cc, runs in [(0x01, False), (0x00, True)]:
            with self.subTest(cc=cc):
                zx = self.machine(cc=cc, di=True)
                zx.run_ticks(F48 * 6 // 5)              # a frame's interrupt is requesting now
                pc = zx.regs()['pc']
                program(zx, 0xA000, 0xC000, BLOCK, a_mode=FIXED, b_mode=FIXED)
                zx.run_ticks(F48 // 2)
                self.assertEqual(bool(zx.dma_events), runs)
                if not runs:
                    self.assertNotEqual(zx.regs()['pc'], pc, 'the CPU ran')
                    self.assertFalse(reached(zx, 0x9200, F48), 'no handler')
                    self.assertEqual(zx.dma_events, [], 'still no DMA cycle')


@needs_next
class Contention(NextCase):
    MMU = [0xFF, 0xFF, 0x0A, 0x0B, 0x04, 0x05, 0x00, 0x01]

    def block(self, timing, n=64, a_t=None, b_t=None, dst=0x8800, b_io=False):
        """A bank-5 to page-4 block (or to a fixed port) started near row 40;
        returns (q, v, events), q the odd hc_ula of the first cycle's first clock."""
        L, N, *_ = ref.TIMINGS[(timing, 50)]
        zx = machine(timing=timing)
        zx.write(0x4000, pattern(n))
        assert zx.run_until_pc(0x8001, max_ticks=10**6)
        now = zx.vc_ula * L + zx.hc_ula
        zx.run_ticks(((40 * L - 30 - now) % (L * N)) * ref.TICKS_PER_PIXEL)
        assert zx.run_until_pc(0x8001, max_ticks=10**6)
        t0, h0, v0 = zx.t28, zx.hc_ula, zx.vc_ula
        zx.dma_log(True)
        program(zx, 0x4000, dst, n, a_t=a_t, b_t=b_t, b_io=b_io, b_mode=FIXED if b_io else INC)
        zx.run_ticks(60000)
        ev = zx.dma_events
        self.assertEqual(len(ev), 2 * n)
        self.assertEqual((ev[0][0] - t0) % (2 * ref.TICKS_PER_PIXEL), 0,
                         'a DMA cycle starts on a CPU edge')
        q, v = h0 + (ev[0][0] - t0) // ref.TICKS_PER_PIXEL + 1, v0   # §9.1 (11): pre-edge stamps
        while q >= L:
            q, v = q - L, v + 1
        self.assertTrue(30 <= v < 180, f'the block should start near row 40 (hc {q}, row {v})')
        if not b_io:
            self.assertEqual(zx.read(dst, n), pattern(n))
        return q, v, ev

    def test_reads_from_bank_5_are_contended_like_the_cpus(self):
        """48K timing at 3.5 MHz: the ULA holds the CPU clock, which clocks the
        DMA (NEXT-MACHINE §6.6). A DMA cycle's first clock has MREQ high at the
        last rising edge and its address already out (dma:285-299, 407-419), so
        it's checked like a T1: the CPU's contention model, event for event."""
        L, N, *_ = ref.TIMINGS[('48k', 50)]
        q, v, ev = self.block('48k')
        per = [c for i in range(64) for c in [(0x4000 + i, 3), (0x8800 + i, 3)]]
        want = [8 * ref.Contention('48k', self.MMU, L, N).run(q, v, per[:j]) for j in range(128)]
        got = [e[0] - ev[0][0] for e in ev]
        self.assertEqual(got, want, f'from hc_ula {q} row {v}')
        self.assertGreater(got[-1], 8 * 3 * 127, 'some contention')
        self.assertEqual([b[1] - a[1] for a, b in zip(ev, ev[1:])], [3] * 127,
                         'held clocks add no cpu_clocks')

    def test_io_cycles_take_only_the_memory_term(self):
        """48K: a DMA I/O cycle's IORQ falls on a falling edge, after the ULA's
        decision for that T-state, and by the next T-state ioreqtw3_n has caught
        it (zxula.vhd:586-595; dma:146-155): the port's own term never holds it.
        Only the memory term at its first clock, by the port's high byte, as for
        a memory address. (Kelp's reading, and mine in dma-foil-notes.md.)"""
        L, N, *_ = ref.TIMINGS[('48k', 50)]
        for port in (0x00FE, 0x40FE):
            with self.subTest(port=f'{port:04X}h'):
                q, v, ev = self.block('48k', dst=port, b_io=True)
                self.assertEqual({e[2] for e in ev}, {'mr', 'iw'})
                per = [c for i in range(64) for c in [(0x4000 + i, 3), (port, 3)]]
                want = [8 * ref.Contention('48k', self.MMU, L, N).run(q, v, per[:j]) for j in range(128)]
                self.assertEqual([e[0] - ev[0][0] for e in ev], want, f'from hc_ula {q} row {v}')

    def test_p3_waits_on_the_falling_edge(self):
        """+3 timing: WAIT, not a held clock (zxula.vhd:600). The DMA samples it
        on the falling edge (dma:139-145), so an n-clock cycle starting at odd q
        looks at hc q + 2(n-1), one T-state off the CPU's sample: its pattern
        runs 7..0 from q = 15 mod 16 (nextref.p3_dma_run). Each wait is a clock."""
        L, N, *_ = ref.TIMINGS[('p3', 50)]
        mem = ref.P3Contention('p3', self.MMU, L, N).mem
        for a_t, b_t, r, w in [(None, None, 3, 3), (T2, T2, 2, 2), (T4, T2, 4, 2)]:
            with self.subTest(read=r, write=w):
                q, v, ev = self.block('p3', a_t=a_t, b_t=b_t)
                per = [c for i in range(64) for c in [(0x4000 + i, r), (0x8800 + i, w)]]
                want = [ref.p3_dma_run(q, v, per[:j], mem, L, N) for j in range(128)]
                got = [e[1] - ev[0][1] for e in ev]
                self.assertEqual(got, want, f'cpu_clocks from the first cycle, from hc_ula {q} row {v}')
                self.assertEqual([e[0] - ev[0][0] for e in ev], [8 * c for c in want],
                                 'a wait is a whole clock: no held clocks under +3')
                self.assertGreater(got[-1], (r + w) * 64 - w, 'some waits')


if __name__ == '__main__':
    unittest.main()
