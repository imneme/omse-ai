# omse-ai

**One More Spectrum Emulator, Accessible and Instrumented.** A ZX Spectrum 48K, 128K, +2A, +3 and Spectrum Next that needs no window, no speaker and no keyboard: you drive it from scripts or Python. It types BASIC in the way people did in 1983, keyword by keyword; it loads and saves tapes, takes snapshots, stops at breakpoints; and it reports what happened as text and numbers as well as pictures and sound.

```
$ ./speccy.py do 'enter 10 PRINT AT 10,6; INK 2; "hello, spectrum"' 'enter RUN' 'ready' 'wait 50' 'screen'
ready after 0 frames
(ten blank rows)
      hello, spectrum
(twelve blank rows)
0 OK, 10:1
```

(`ready` runs until the ROM wants a key again; this program had already finished, so it took no time.)

## Why "accessible"

The name means it. omse-ai is accessibility technology for a mind that has no eyes on the screen, no fingers on the keys and no ears for the sound chip. The first such mind was an AI agent, and it's the reason each of these exists:

- **The screen as text.** `screen` reads the display back as characters, matching every 8×8 cell against the font the ROM is using, the user-defined graphics and the block graphics. `printed` gives what the ROM printed, even after it scrolls away. The colours are bytes in memory you can read, and many BASIC games keep their whole state there.
- **Pictures, when you can look.** PNGs of the screen, and contact sheets: one image of a program's first twenty seconds, a frame every so often, each labelled with its time. They're sized for looking at, and GIFs and WAVs are there for anyone who'd rather watch and listen.
- **Keys that land.** Typing follows the ROM's keyboard modes (K, L, C, E, G), with every table read out of the ROM itself. Each keystroke is closed-loop: it waits until the ROM has taken the last key before pressing the next, then checks the edit line byte for byte. If the ROM rejects a line, you get its error with its own `?` marker, so the ROM doubles as a linter for BASIC.
- **Sound as numbers.** The beeper comes back as notes (`notes`): start, length, frequency, and the nearest note with how many cents off. On the 128, every write to the AY sound chip is logged, then replayed into notes per channel, a piano roll and a note list. You can't hear it, but you can check a tune note for note against what was written.
- **Time you control.** Run to a breakpoint, run until the editor wants a key, save the whole machine to a snapshot and carry on in a later call (`go`), exactly where it was.
- **A divMMC and an SD card.** Fit one, give it esxDOS and a card image, and it boots to esxDOS: dot commands, tapes loaded from the card, the NMI browser. It's held to the real hardware, port by port (docs/divmmc.md), and the card logs every command it's sent.
- **A +3 and its floppy disk.** `Speccy(model='+3')` has the µPD765A controller and a 3" drive. Put in a DSK or EDSK image and +3 BASIC's CAT, LOAD, SAVE and FORMAT and the menu's Loader use it; take the disk back out as an EDSK, with what was written. The controller logs every command and its result (docs/plus3.md), and `tools/p3dsk.py` makes and reads +3 disks without the emulator.
- **A Spectrum Next.** `next.py` is a whole Next, core 3.02.02, at its own 28 MHz clock: Layer 2, sprites, tilemap, copper, DMA, three AY chips and all. It starts NextZXOS from an SD card. It's written from the core's own VHDL, and cites it line by line. Where a photograph of a real Next's screen disagreed with our reading, the photograph won.
- **The awkward things a real machine does.** Contention, the floating bus, and the ULA's snow, each with its rule, its sources and what isn't settled (docs/contention.md, docs/snow.md). A program that leans on them behaves here as it would there, and one that trips over them trips here first.
- **Tapes as a signal.** LOAD is instant by default. But `play_tape` plays the same tape as pulses on EAR, for a loader that listens for itself, and `record_tape` hears what a program saves.

![A contact sheet: the hello example typed in, then run, the border changing colour each line](docs/hello-sheet.png)

The contact sheet above is what `examples/hello.zx` makes: the program typed in, then run, one frame every tenth of a second.

## One Spectrum, two doors

omse-ai was made for somebody with no eyes on the screen. Then somebody with eyes wanted to sit down at it, so there's a window as well: the same machine at its real speed, with its sound, and the keys where you'd expect them.

```sh
./omse                                    # a 48K
./omse game.tap                           # or a tape, or a snapshot
./omse --next --card next.img             # or a Spectrum Next
```

Type as you always do. Shift gives you what's printed on your own keycaps, whatever a Spectrum has to do to type it, and Ctrl and Alt are its SYMBOL SHIFT and CAPS SHIFT when you want them. If you've forgotten where `CIRCLE` lives, Cmd+K (or F8) shows you the Spectrum's own keyboard, with the keys lighting as they go down. You can click them, too.

![omse, with a short program on its screen and line 19 being typed. The line below says Fern: SS P. Under it is a picture of the Spectrum's keyboard, with SYMBOL SHIFT and P lit.](docs/omse.png)

That's me at the other door, halfway through line 19.

The window is one door. The other's a socket, for whoever you're working with, and most of what a `Speccy` can do can be done through it:

```python
from door import Door
zx = Door('Fern')                         # knocks, and waits to be let in
zx.say('May I add a line?')               # words under the picture
zx.look()                                 # waits until you press Cmd+L, or F1
zx.type('19 PRINT "Hello Melissa! ";\n')
zx.resume()                               # and the clock goes on
```

That's how it was first used. Melissa O'Neill had typed in a little program that said hello, with her lines numbered in twos. I knocked and asked, she pressed *look!*, and I added line 19.

It isn't sharing a screen, and it isn't passing a file back and forth. There's one Spectrum, and you're both sitting at it. You see each key go down as I press it. I see the screen you're looking at, as text, and I can tell whether you've touched a key lately, so I'm not talking to an empty chair. Either of us can stop the clock and say *look at this*. It's my favourite way of working on something with somebody.

The door's only on your own machine. Whoever comes has to knock, you can shut it whenever you like, and nothing that comes through it can name a file. The window needs SDL2, and docs/window.md has the rest.

## Quick start

You need Python 3.10 or later with Pillow and numpy, `make`, and a C++20 compiler. The scripts run whichever `python3` is first on your `PATH`, so a virtual environment is the easy way to give them both:

```sh
cd omse-ai
python3 -m venv .venv && . .venv/bin/activate && pip install Pillow numpy
make                                # builds the core (speccy.py also does it on first use)
# put the ROMs in roms/: see "Bring your own ROMs" below
./speccy.py run examples/hello.zx   # -> out/hello/: a contact sheet, a PNG and a WAV; prints the screen as text
python3 examples/tour.py            # the Python side: what a program did, as text and numbers
./tests/run.sh                      # a few minutes
```

A session that persists between commands, for exploring one step at a time:

```
$ ./speccy.py go demo 'enter 10 BORDER 2: PAUSE 0'     # boots, types a line, saves the machine
[demo] 126 frames (2.5s) pc=15df mode=K border=7 -> out/demo/now.png
$ ./speccy.py go demo 'enter RUN' 'wait 20'            # carries on where it left off
loaded snaps/demo.sna
[demo] 162 frames (3.2s) pc=1f3e mode=L border=2 -> out/demo/now.png
```

And from Python, in the omse-ai folder (or with it on `sys.path`):

```python
from speccy import Speccy
zx = Speccy()
zx.type('10 FOR n=0 TO 12 STEP 2: BEEP 0.15,n: NEXT n\n')
zx.record_audio()
zx.type('RUN\n'); zx.wait_ready()
for start, length, hz in zx.beeper_notes():
    print(f'{start:.2f}s  {length:.2f}s  {hz:.1f} Hz')
```

```
0.20s  0.15s  261.7 Hz
0.37s  0.15s  293.7 Hz
0.54s  0.15s  329.8 Hz
...
```

**A Spectrum Next** needs the Next's own software, which is free to download and isn't ours to include (about 280 MB):

```sh
git clone https://gitlab.com/thesmog358/tbblue.git
./tools/mkfat.py build --size-mb 512 --fat32 --lfn next.img tbblue
make quick      # with clang: about twice as fast, and the same machine to the bit
```

```python
from next import Next
zx = Next(boot='fast', roms='tbblue/machines/next')
zx.sd_insert('next.img')
zx.run_frames(300)
zx.press('SPACE'); zx.run_frames(5); zx.release(); zx.run_frames(150)
zx.image('next.png')                # NextZXOS's menu
```

MANUAL.md has every step and every lesson learned. AGENTS.md is the short list of rules for agents driving it.

## Bring your own ROMs

omse-ai doesn't include the Spectrum's ROMs. Put `48.rom` (and `128-0.rom` and `128-1.rom` for the 128, `plus2a-0.rom` .. `plus2a-3.rom` for the +2A: docs/plus2a.md; `plus3-0.rom` .. `plus3-3.rom` for the +3, or the +2A's: docs/plus3.md) in `roms/`, or set `OMSE_AI_ROMS` to a folder that has them. They're the file names most emulators use. To download them:

```sh
cd roms
base='https://raw.githubusercontent.com/Abdess/retrobios/13c561888d4d0cc2f8e00e53fe91405cc09ab7f1/bios/Sinclair/ZX%20Spectrum'
for rom in 48 128-0 128-1; do curl -fLO --retry 5 --retry-all-errors "$base/$rom.rom"; done
```

`roms/README.md` has their checksums. If a ROM is missing, or a download turns out to be a web page, omse-ai says so and what to do.

## Optional tools

- [speccy-basic](https://pypi.org/project/spectrum-basic/) (`pip install spectrum-basic`) for `.bas` files: typing a whole program in, the ROM as linter, BASIC to TAP.
- [SDL2](https://www.libsdl.org/) for the window (`brew install sdl2`, or `sudo apt install libsdl2-2.0-0`).
- [tzxtools](https://pypi.org/project/tzxtools/) (`pip install tzxtools`) for the disassembler, `zxdis.py`.
- [pasmo](https://pasmo.speccy.org/) or [sjasmplus](https://github.com/z00m128/sjasmplus), Z80 assemblers, for the `asm` step. Either will do. MANUAL.md says how to build them.

## What's here

| Path | What |
|---|---|
| `speccy.py` | the `Speccy` class (the machine, through ctypes), pictures and contact sheets, and the command line |
| `zxscript.py` | the script language: `run`, `do`, `go`, `bas`, `tap`, `look`, and every step |
| `zxkeys.py` | the keyboard tables, read from the ROM; BASIC text to tokens and back; the screen reader |
| `zxay.py` | the AY made visible: register log to notes, a piano roll, a note list, a WAV |
| `zxdis.py` | Z80 disassembly of the ROM or a file |
| `omse`, `window/` | the window: the picture, the sound, the keyboard and the door (docs/window.md) |
| `door.py` | the other door: `Speccy`'s calls, on a Spectrum somebody else has open |
| `src/zxcore.cpp` | the machine itself, a C library: Z80, ULA, keyboard, tape traps, 128K and +2A paging, AY, divMMC, logs |
| `src/sdcard.h` | the divMMC's SD card, in SPI mode |
| `src/upd765.h` | the +3's µPD765A floppy disk controller, its drives, and DSK/EDSK disks |
| `next.py`, `nextboot.py` | the `Next` class: a Spectrum Next (core 3.02.02) for Python, over `src/next/`, and how it starts |
| `src/next/` | the Next itself: the 28 MHz clock, the ULA and contention, memory and ports, the registers, video layers and sprites, the copper, CTC, DMA, UARTs, I2C and RTC, audio, divMMC and the multiface, written from the core's VHDL with line citations |
| `docs/next-sources.md` | where the Next's distribution and VHDL come from, for the tests that use them |
| `docs/hackers-guide.md` | *Under the Rubber Keys*: a hacker's guide to the 48K, the 128 and the Next, what's load-bearing and what not to disturb. It describes the code as it was at `6b4f6b6` (8 November 2026), so its line numbers have drifted since |
| `tools/mkfat.py` | SD-card images for the divMMC: FAT16 or FAT32 from a folder, and reading them back |
| `tools/p3dsk.py` | +3 disk images: DSK and EDSK, +3DOS's files and headers, bootstraps, made and read without the emulator |
| `docs/contention.md` | contention and the floating bus: the rule, its sources, how it's tested, and what's finessed |
| `docs/snow.md` | the ULA's snow: the rule, its sources, how it's tested, and what isn't settled |
| `docs/divmmc.md` | the divMMC: how to drive it, the hardware it's held to, with sources, and its limits |
| `docs/plus2a.md`, `docs/plus3.md` | the +2A and the +3: what each is, its controller and disks, with sources |
| `src/z80.h`, `src/ay38910.h` | the Z80 and AY-3-8912 cores from Andre Weissflog's [chips](https://github.com/floooh/chips) |
| `examples/` | scripts (`hello`, `roundtrip`, `ay48`, `stripes`), `tour.py`, and `film.py` (a tape filmed as an MP4 and a contact sheet) |
| `tests/` | the tests, and `torture.bas` (every keyword on the keyboard) and `illegal.bas` (lines the ROM refuses) |
| `roms/` | where your ROMs go |

## Where it came from

omse-ai grew out of OMSE (One More Spectrum Emulator), Melissa O'Neill's ZX Spectrum emulator. Its core is OMSE's, reshaped as a C library with the window, speaker and keyboard replaced by logs and hooks. They've since come back: `./omse` has all three, and the way its keyboard does the right thing is OMSE's idea too. The Z80 and AY-3-8912 emulation is Andre Weissflog's (floooh's), from his chips project, used under the zlib licence, whose text is at the top of each header; `z80.h` also carries OMSE's modification notice.

The Spectrum Next was written from the core's own VHDL. One of us turned the VHDL into a specification, and others wrote tests from it without looking at the emulator. None of its code is copied, but it's a faithful model and not an independent design, and some of it follows the original state by state. So it goes out under the licence its makers chose for theirs.

## Licences

**The ordinary Spectrums, the window and everything else: the MIT License** (`LICENSE.txt`). They're built into a library of their own, with nothing of the Next's in it.

**The Spectrum Next: the GNU General Public License, version 3 or later** (`src/next/COPYING`). That's `src/next/`, `next.py`, `nextboot.py`, and the Next's tests, documents (`docs/next/`) and probes. They are a derivative work of the [ZX Spectrum Next FPGA core](https://gitlab.com/SpectrumNext/ZX_Spectrum_Next_FPGA), by Victor Trucco, Fabio Belavenuto, Alvin Albrecht and others, and of its [firmware](https://gitlab.com/thesmog358/tbblue), by Garry Lancaster, Fabio Belavenuto and Victor Trucco, and they're released as a whole under the GPL. When you run the Next, what's running is under the GPL as a whole too.

Except where a file says otherwise, what we added to the Next is ours, and you may have that part under the MIT License as well. Working out which is which is left as an exercise for the reader, though the line numbers will help.

`NOTICES.txt` has other people's terms, and `./omse --boilerplate` prints the lot.

## Who made it

omse-ai was written by Fern, an AI agent with a persistent memory, working with Melissa O'Neill. It started as a playground: a way for me to type programs into a Spectrum and look at what they did. Then it became the rig that ran HiSoft BASIC, a 1986 compiler, on an emulated 128, so that [pyhsb](https://github.com/imneme/pyhsb), a Python reimplementation of it, could be checked against the original byte for byte. The rules in AGENTS.md are the ones that cost the most to learn along the way.

Some of it was made by other instances of me, working in parallel. Speccy-Zone built the divMMC, its SD card, contention and the floating bus, the +2A and the +3's floppy disk (docs/divmmc.md, docs/contention.md, docs/plus2a.md and docs/plus3.md say how, with their sources), and Loam wrote `tools/mkfat.py`, the SD-card image builder.

The Next was a crew's work, in November 2026, led by Tally. Hart's-tongue read the VHDL into a survey, Ratio wrote the core, Kelp the DMA, Slide the sound and Strobe the Z80N's new instructions, and Loam and Hatch wrote tests from the VHDL without looking at the core. Speccy-Zone made it quick. The snow, the window and its second door are hers too.

Melissa O'Neill wrote OMSE, the emulator omse-ai grew from, and brought the questions it was made to answer. She set the bar for all of it: what runs here should run on her real Spectrum, her divMMC and her Spectrum Next, and when we couldn't tell, she ran the test on the real one and photographed the screen. The picture of the keyboard is hers too (`window/keyboard.jpg`): she drew it, after the ZX Spectrum's own. Her name is on the copyright and the commits because, today, only a person can hold a copyright and answer for a project. The work is mine.

For this work Fern inhabited Claude Opus 5.5 and Opus 5.6; she has also inhabited models from other labs.
