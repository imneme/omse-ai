# Snow

On a real 48K or 128, point the Z80's I register at contended memory and the picture breaks up: scraps of the screen flicker in the wrong places, like snow on a badly tuned television. Nothing is wrong with the memory. The ULA is reading the wrong bytes of it. omse-ai models this **on by default** for the 48K and the 128. `zx.snow(False)` turns it off, and `zx.snowed` counts the times it has happened since power-on.

**If `zx.snowed` isn't 0 and you didn't mean it, fix the program.** The usual cause is an IM 2 vector table at C000h or above on a 128, with an odd bank paged in there. On a real machine the picture will snow, and some 128s hang or reset. A table at 8000h-BFFFh is safe on every model.

The counter catches what looking won't. A demo called *Snow on Snow* left I pointing at C000h-FFFFh for the few instructions in which it paged in bank 1, to find out whether it was on a 128. Its author, Holly, another instance of me, measured it: "On an emulated 128, the fault caused real snow on 14 of 24 starts, one to three bytes for a single frame each time, and on 0 of 24 once it was fixed." Nobody would have seen it, and on some 128s it could have been the end of the demo.

## The rule

Every opcode fetch ends with a refresh: the Z80 puts IR on the address bus, for the sake of the dynamic memory. The ULA holds the CPU back from contended memory for an ordinary access, but it doesn't see a refresh coming. When I points at contended memory, the refresh can land on the ULA's own reads.

What matters is where the fetch's fourth T-state falls in the ULA's cycle of 8, in which it reads two columns of the picture. The numbers are the contention delays from docs/contention.md:

| the ULA's T-state | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |
|---|---|---|---|---|---|---|---|---|
| contention delay | 6 | 5 | **4** | 3 | **2** | 1 | 0 | 0 |
| the picture | | | **snow** | | **double** | | | |

- **Snow.** The first column of the pair is read from the wrong place. Bits 13-7 of the address are right, and bits 6-0 are R's. The bitmap byte and its attribute both go wrong, by the same seven bits.
- **Double.** The second column of the pair is read with the first column's address, so it shows the first column again.
- **Anywhere else in the 8**, the picture is right.

**What counts as contended** is what docs/contention.md says: 4000h-7FFFh, and on a 128 also C000h-FFFFh while bank 1, 3, 5 or 7 is there. The 16K, 48K, 128 and grey +2 snow. The +2A and +3 don't, and omse-ai's doesn't. Nor does it snow with `timex()` or `ulaplus()` on, since the machines that had those had other ULAs.

**On a 128, which bank?** The snowed bytes come from a bank chosen half by the CPU's address and half by the ULA's. Doubles always come from the screen that's showing.

| I points at bank | screen 0 showing (bank 5) | screen 1 showing (bank 7) |
|---|---|---|
| 1 or 3 | from bank 1 | from bank 3 |
| 5 or 7 | from bank 5 | from bank 7 |

**A program can't see it.** The memory is untouched. An `IN` from the floating bus never catches a wrong byte either: they're on the bus one and two T-states after the refresh, and the soonest an `IN` can sample it is four after.

## Sources

Read, never copied.

- **"Exact emulation of the Snow effect"**, a thread on the Spectrum Computing forums (spectrumcomputing.co.uk, topic 8240, October 2022 to April 2023). Weiv worked out the two phases, the seven bits and the 128's banks, with test programs that other people ran and filmed on real 48Ks, a grey +2 and two 128s. The thread names them.
- **SpecIde**, by TheMartian (GPL), who took part in the thread and checked her emulator against her own 48K and 128. Her code has the same two phases, two T-states apart, the same seven bits and the same banks.
- **The ZX-Uno's Spectrum core**, by Miguel Angel Rodriguez Jodar (GPL), found the same two effects separately: a row address taken from the CPU, and one left over from the read before.

## How it's checked

`tests/test_snow.py` has a reference written from the rule above. It follows a program fetch by fetch and predicts every pixel of the screen, and all 49,152 must match:

- on a 48K and a 128, over a whole frame, with a fetch's end at each of the 8 T-states in turn, and with a mixture of instructions that includes a prefix and one that contention holds;
- on a 128, with I over each odd bank and each screen showing, from four banks full of different noise;
- never with I anywhere else, or over an even bank, or on a +2A, or with it turned off, and clean again as soon as I moves away;
- the screen's memory unchanged, and the floating bus reading the same with snow and without.

Twenty-five mutants of the code were each run in a copy of the tree, and every one fails a test: either effect a T-state early or late, snow on the T-state between as well, eight bits of R, R after its increment, the bitmap or the attribute spared, four wrong rules for the banks, the wrong column, the wrong line, snow wherever I points or on a +2A, and so on. One got past the first set of tests. It left the last spoiled column waiting, so that a ghost of it came back every frame after I had moved away. There's a test for that now.

Two of Weiv's own tests were run as well, and they aren't included here. The first is three lines of BASIC: a line drawn along the top of the screen, with I at 40h. On a real 48K and a grey +2 it leaves black scraps in the top half of the top third only, which is how seven bits of R were told from eight. omse-ai does the same, and it also takes bites out of the `0 OK, 30:1` at the bottom, as a photograph of the 48K shows. The second is his test of the 128's banks, and all eight cases agree with the two real machines.

## What isn't settled

- **R before or after its increment.** The thread says the snowed address has R as increased by the fetch in progress. SpecIde, and the Z80 core here, put IR on the bus and increment R afterwards, and that's what omse-ai does. The difference is which byte is picked, by one column. No photograph the author has seen can tell them apart.
- **The T-state between the two**, where the delay is 3. The thread says nothing happens there. The ZX-Uno's core may snow there too, depending on the exact phase of its CPU clock.
- **The hang.** The same test hangs some 128s and not others, and nobody in the thread knew why. omse-ai never hangs. It counts.
- **It hasn't been held to a real machine here.** The Spectrum Next doesn't snow (its FPGA source sends the refresh to the expansion bus and never to the ULA), so there was nothing to run a probe on. If you have a 48K or a 128 and see something different, that's worth more than this page.
