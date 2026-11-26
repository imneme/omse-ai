"""Reading the AY on a 128: an IN from FFFD reads the selected register, but only a register the chip has. Its
upper four address bits are a chip select (0000 on the 8912), so selecting 16 or more deselects it, and then
nothing drives the bus: the read sees what any unanswered port sees, the floating bus (FFh with it off). omse-ai
read 00h there (its ay_read started its pins at 0); the PYNQ Spectrum's gates read FFh. Found by the gates'
AY foil against omse-ai's ay38910.h (Speccy-Zone and Tally, 26 Nov 2026)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from speccy import Speccy                               # noqa: E402

OUT = Path(__file__).resolve().parent / 'out'
ROMS = Path(__file__).resolve().parents[1] / 'roms'


def have_128():
    import os
    d = Path(os.environ.get('OMSE_AI_ROMS', ROMS))
    return (d / '128-0.rom').exists() and (d / '128-1.rom').exists()


# 8000: DI; LD BC,FFFDh; LD A,1Eh; OUT (C),A; IN A,(C); LD (9000h),A        (register 30: the chip deselected)
#       LD A,07h; OUT (C),A; LD B,BFh; LD A,3Fh; OUT (C),A; LD B,FFh; IN A,(C); LD (9001h),A   (register 7: 3Fh)
#       JR $  (at 801Eh)
CODE = bytes([0xF3, 0x01, 0xFD, 0xFF, 0x3E, 0x1E, 0xED, 0x79, 0xED, 0x78, 0x32, 0x00, 0x90,
              0x3E, 0x07, 0xED, 0x79, 0x06, 0xBF, 0x3E, 0x3F, 0xED, 0x79, 0x06, 0xFF, 0xED, 0x78, 0x32, 0x01, 0x90,
              0x18, 0xFE])


@unittest.skipUnless(have_128(), 'needs the 128K ROMs (128-0.rom, 128-1.rom)')
class AYRead(unittest.TestCase):
    def reads(self):
        OUT.mkdir(parents=True, exist_ok=True)
        zx = Speccy(model=128)
        zx.floating_bus(False)
        snap = OUT / 'ay_read.sna'
        zx.save_sna(snap)
        d = bytearray(snap.read_bytes())
        d[27 + 0x4000:27 + 0x4000 + len(CODE)] = CODE                 # bank 2, at 8000h
        d[49179:49181] = (0x8000).to_bytes(2, 'little')               # PC
        snap.write_bytes(bytes(d))
        zx.load_sna(snap)
        zx.floating_bus(False)
        self.assertEqual(zx.run_until(0x801E, frames=10), 0x801E)
        return zx.read(0x9000, 2)

    def test_a_register_it_has_reads_back(self):
        self.assertEqual(self.reads()[1], 0x3F)

    def test_a_register_past_15_leaves_the_bus_alone(self):
        self.assertEqual(self.reads()[0], 0xFF)


if __name__ == '__main__':
    unittest.main()
