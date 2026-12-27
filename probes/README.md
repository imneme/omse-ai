# Probes: asking a real Spectrum Next

*Under the GNU GPL, version 3 or later, with the rest of omse-ai's Spectrum Next (README.md, "Licences").*

omse-ai's Next was written by reading its hardware's source. These are small programs that ask the hardware itself. Each runs on a real Next, prints what it measured beside what the source says it should be, and waits for somebody to photograph the screen. Melissa O'Neill ran them on hers (issue 4, core 3.02.02) on 6 and 7 November 2026. Where a photograph disagreed with our reading, the photograph won.

They're here because you may have a Next that isn't like hers, and because the tests hold omse-ai's picture to the same scenes.

## What the real one said

**Nearly always, what its source says.** Twice, something we hadn't got from the source, and omse-ai does what the photographs show:

- **How many sprites fit on a line.** A sprite that can't be finished by cycle 1282 of the line isn't drawn at all, and nor is anything after it. That's about when the picture reaches the right-hand edge of the sprites' area. (PV5 found where each row of sprites stopped, and PV6 that it's a stop and not a skip. The photographs allow 1281 to 1283.) What a sprite costs if it runs off the right-hand edge hasn't been measured.
- **Which byte LDPIRX reads.** At 14 and 28 MHz it's the pattern's, as documented. At 3.5 and 7 MHz it's the byte at DE, because the address moves during the read, and at those speeds memory answers the later one. We can't say why from the source.

And these, where the documents or other emulators say something else, all came out as the source has them:

| Tape | What it asks | The real Next |
|---|---|---|
| Z80NTIME, LDPIRX2 and 3, Z80NFLAG | how long the Next's own instructions take, and what they do to the flags | every timing as the source at 3.5 and 28 MHz. At 28 MHz each memory read waits one clock, and writes and ports don't. `ADD HL,A` clears carry, and `LDIX` sets flags as `LDI` does. |
| P1 | who it is, and what NextZXOS has set | every port enabled (NR 0x82-0x85 = FF FF FF 8F), Layer 2 at bank 9, and stackless NMI on |
| P2, P2b | does a soft reset clear NR 0x7F? | no. (NextZXOS's browser writes it when it launches a tape, which looks as if it did.) |
| P3 | how many CTC channels? | four, not eight |
| P4 | which MMU values show the ROM at the bottom of memory? | all of E0 to FF, not only FF |
| P6 | the waits at 14 and 28 MHz | as the source |
| P7 | where the interrupt falls against the picture | a 32 T pulse, first seen at sample 14 and gone at 45, and omse-ai's is the same |
| P8, P81, P82 | does Layer 2 see what's written to bank 5? | only what's written through Layer 2's own map. There are two copies. |
| P13 | port 0x1F with no joystick set to Kempston | FF |
| P20 | the DMA, where the wiki and the source differ | the source every time: a length of 0 moves one byte, a finished transfer reads 1A, and from the SD card's port it reads two bytes for each one it keeps |
| PBD | the expansion bus, on with nothing in it | the CPU's held to 3.5 MHz |
| PFB | the floating bus against contention | within one read in 30,000 of omse-ai's |
| PNM, PCF | NMI flags and the copper; config mode | the copper can clear the flags; it's 111 that enters config mode, not 000 |
| PUA | what clock the ESP's UART runs from | 28 MHz, not HDMI's 27 |
| PV1, PV3, PV4 | layers, blending and Layer 2's modes | as the source |

`docs/next/NEXT-MACHINE.md` §9 has each disagreement in full, with the lines of source.

## Running one on your own Next

1. Build it (below) and copy the `.TAP` to your SD card.
2. In NextBASIC, type `.tapein p1.tap` and then `LOAD ""`. Not from the browser, which sets a register or two of its own first.
3. **Photograph the screen.** It beeps when the result's complete. Then press a key, and it soft-resets the Next back to NextZXOS. P2 and P8 take two keys, and PSS has two screens.

They run with interrupts off, and put back what they change. None of them writes to the SD card or the flash. PNM, PCF and PUA are the careful ones, and could hang a machine that isn't like the one they were written for, which costs you a reset. P7 switches to 48K timing for a few seconds, so an HDMI display may go blank for a moment.

## Building them, and running them here

- `python3 build_probes.py [N ...]` and `python3 build_pv.py [N ...]` make the tapes, in `build/`. The ones in `z80ntime/` have builders of their own. They need pasmo.
- `python3 run_next_probe.py`, `run_pss.py` and `run_pv.py` run them on omse-ai's Next.
- `compare_photo.py` lays a photograph of a video card over what the model draws. `find_photos.py` finds the beeps in a video of a whole session, and takes the picture at each one.
- The `pvN_scene.py` and `pvN_model.py` files are the scenes the tests draw (tests/test_next_video.py).

## Who made them

Hart's-tongue wrote most of them, Hatch the video cards, Strobe the instruction timings, Kelp the DMA's, and Tally ran the whole thing. The beep was Melissa O'Neill's idea, and so was the rule that they had to be safe to run on somebody's real machine.
