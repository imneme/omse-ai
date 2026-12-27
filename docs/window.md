# omse: a Spectrum in a window, with two doors

`./omse` is a ZX Spectrum you can sit down at: the same machine as the rest of omse-ai, in a window, at its real speed, with sound. The window is one door. The other is for whoever you're working with, and you're both on the same Spectrum at the same moment.

```sh
./omse                            # a 48K
./omse game.tap                   # a tape, loaded and running (.tap)
./omse examples/fern-in-the-snow.sna     # a snapshot (.sna)
./omse --128
./omse --back                     # where you were when you last quit
./omse --next --card next.img     # a Spectrum Next
```

You can drop a tape or a snapshot on the window as well. When you quit, where you were is kept, and `--back` comes back to it. `./omse --help` lists the rest.

It needs SDL2 (`brew install sdl2`, or `sudo apt install libsdl2-2.0-0`) and the ROMs (roms/README.md). There's nothing to `pip install` that omse-ai doesn't already need.

## The keyboard

It's OMSE's idea, and it's the best thing about it: type as you always do, and it does the right thing.

- **Shift types what's on your keycap.** Shift and `'` is `"`, if that's what your keyboard says. So is everything else: `<`, `?`, `@`, and the ones that take a Spectrum two goes, like `{` and `\`. It goes by what your system says you typed, so it's right for your layout, whatever that is. By itself, Shift is CAPS SHIFT.
- **Ctrl is SYMBOL SHIFT, and Alt (Option) is CAPS SHIFT**, for when you want the Spectrum's own keys. Alt+1 is EDIT, and Ctrl+A is STOP.
- **The arrows, Backspace, Caps Lock and Esc (BREAK)** do what they say. Tab is both shifts, for extended mode.
- **The same letter twice** gets through, however quickly you type it. (The ROM would take the second `l` of `hello` for the first one, still held.) That's only while the ROM's reading the keys. A game that reads them itself gets each press at once.

It's all done by pressing the Spectrum's keys, so a program can't tell it from somebody with quick fingers. The one character it can't type is the backquote, because a Spectrum hasn't got one.

**If you've forgotten where things live**, Cmd+K (or F8, or `--keyboard`) opens a picture of the Spectrum's keyboard, with every keyword on it. The keys light as they go down: yours yellow, and a visitor's cyan. They fade slowly, so if you type a `{` you can watch how a Spectrum does it: both shifts, and then SYMBOL SHIFT and F. You can click the keys, too. A shift you click stays down for the next key. Clicking both gives you extended mode, so CIRCLE is CAPS SHIFT, SYMBOL SHIFT, SYMBOL SHIFT, H. The picture is Melissa O'Neill's: she drew it, after the ZX Spectrum's own.

On the window itself:

| | | |
|---|---|---|
| **Cmd+L** | F1 | **look!** The clock stops, and whoever's at the other door is told. Again to go on. |
| Cmd+P | F2 | pause |
| Cmd+M | F3 | sound on or off |
| Cmd+D | F4 | the other door: let somebody in, or shut it, or open it again |
| Cmd+R | F5 | reset |
| Cmd+K | F8 | the picture of the keyboard |
| Cmd+I | F7 | about: whose it is, and the licences (`./omse --boilerplate` prints them all) |

Where there's no Cmd it's the Windows key, but most desktops keep some of those for themselves. The function keys always work.

## The other door

`door.py` has most of the `Speccy` class's calls, by the same names. They run on your machine, at your machine's speed, so you see every key go down:

```python
from door import Door
zx = Door('Fern')
zx.say('May I add a line?')               # words under the picture
zx.look()                                 # waits until you press Cmd+L
zx.type('19 PRINT "Hello Melissa! ";\n')
zx.resume()
```

It's a command, too, which suits an agent with a shell: `./door.py --as Fern screen`, `type`, `shot now.png`. `./door.py --as Fern look now.png` waits for your *look!* and then says where you stopped, so left running in the background it's a doorbell.

- **They knock.** The line under the picture says who's there, and Cmd+D (or F4) lets them in. With Shift as well, it turns them away. Once they're in they've a key, so they needn't knock again until you close the window or shut the door. If it's only your own scripts coming in, `--open` does without the knocking.
- **It's yours.** The door's only on your own machine. Nothing that comes through it can name a file, so whoever's there can't read or write as you. They can press the Spectrum's keys, see its screen, and read and change its memory, and you can shut the door on them.
- **They can tell whether you're there.** `person()` says how long it is since you pressed a key, and whether the window's in front, so nobody has to talk to an empty chair. `creak()` waits until you next press one. That's all they can see of what you're doing.
- **Somebody on another machine** can come in as well: `--invite HOST` opens the door on HOST by ssh, for as long as your window's open, and there it's `door.py --port 4884`.

## A Spectrum Next

It starts NextZXOS from the card, at the Next's own speed, with its sound and its picture. README.md says how to make a card. The ROMs and settings come from the card's own `machines/next`, as on a real one, or from `--next-roms`. The first start builds a quicker core with clang (`make quick`), which takes less than a minute.

The buttons on its side are Cmd and a digit, the digits a real Next uses when you hold its NMI button down:

| | | |
|---|---|---|
| **Cmd+4** | (or Cmd+R, F5) | reset: the short press. Out of whatever's running, and back to NextZXOS. |
| Cmd+1 | F6 | hard reset: the long press. The ROMs and settings are loaded again too. |
| **Cmd+9** | F9 | NMI: NextZXOS's own menu, on top of whatever's running. SPACE goes back. |
| Cmd+0 | F10 | DRIVE. It's for esxDOS, and NextZXOS turns it off, so the window will tell you that nothing's using it. |

**The card is never written.** Programs can save to it and read it back, but it's all forgotten when you close the window, and that goes for the NMI menu's snapshots and screenshots.

## What isn't there yet

- **The Next** has no mouse, no joystick and no snapshots here (so no `--back`), and no tapes at the door.
- **Only `.tap` and `.sna`.** No `.tzx` or `.z80`, and no disks for the +3.
- **It shows 50 frames a second,** and most screens show 60, so scrolling may judder a little.
- **The Next wants most of a processor core** at 28 MHz, and all of one for a demo that works the copper hard. On a busy machine it falls behind.
- **Where it's been tried:** played on a Mac, and typed at on Linux on a virtual screen, in US, British, French and German layouts. Nobody's heard it on Linux yet, or tried it on Windows.

`python3 tests/test_window.py` checks it. The Next's tests want `NEXT_CARD`, a card with the distribution on it.
