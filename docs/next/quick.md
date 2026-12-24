# A Next in real time

The Next model asks the hardware's own questions, in the hardware's own order, at every tick of its 28 MHz clock: half a million ticks a frame. That's how it was made right. It also made it slow, at about three quarters of real time on an Apple M1 with the CPU at 28 MHz.

It's now about twice as quick, and it's the same machine to the bit. Two things did it.

**It notices when nobody's listening.** Most of the questions are about things that are nearly always asleep: a DMA with nothing to move, an NMI nobody pressed, an expansion bus with nothing in it.

- The flags that wake them now sit side by side in `ZXN` ("the quiet flags"), zero meaning nothing to do, so one look answers for all of them (`quiet_edge`, `quiet_tick`).
- When all's quiet, the CPU's edge does only what the longer way round would have come to. When anything's awake, the longer way is taken, as before.
- The CPU is copied aside only while `run_until_pc` might need it back.
- A copper that's waiting for the beam asks again only when the beam has moved, or a register's been written.

If you add a flag, keep it with the others, and keep zero meaning quiet. The `static_assert`s hold them together.

**`make quick`** compiles the same source twice, with clang. The first build watches itself work (`tools/train.py`), and the second is arranged by what it saw. It needs no ROMs, though it learns a little more with the Next's distribution. Plain `make` is as it was.

| milliseconds of processor a frame, on an M1 (20 is real time) | before | now, with `make quick` |
|---|---|---|
| NextZXOS, waiting, at 28 MHz | 26.2 | 13.0 |
| a program drawing as fast as it can | 27.9 | 13.5 |
| a demo with the copper, music and Layer 2 | 30.3 | 15.6 |
| a Layer 2 scroller from the Next's distribution | 32.5 | 16.5 |

**How it was checked.** Two builds, before and after, each ran real programs in NextZXOS from a cold start: a demo with the copper and music, one that draws with the CPU at 28 MHz, and one that scrolls Layer 2. After every frame, everything was compared: the CPU's registers, the clock, the memory, the whole picture and the sound. They never parted, in 3,000 frames and more than 1,700 different pictures. The whole test suite passes on both builds.

What it doesn't do: go any faster on a program that keeps everything awake at once. If you find one that's slow, it's worth profiling. The gains here came from there being no one slow place, only a hundred small questions.
