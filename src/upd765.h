// upd765.h: the NEC µPD765A floppy disk controller, its drives and their disks, for omse-ai's +3.
//
// The controller as the +3 wires it (Alex-2-Graf's ZX-Spectrum-plus2A-fdd-interface schematic, which
// copies the +3's; MAME's specpls3.cpp; Fuse's specplus3.c): its status register at 2FFD and data
// register at 3FFD (the gate array decodes them, A12 is A0); non-DMA, its interrupt not wired to the
// CPU, so the ROM polls the main status register; TC tied low, so a read or write runs to EOT and ends
// "end of cylinder"; US0 picks drive A or B and US1 isn't connected, so units 2 and 3 are A and B again
// (with their own present-cylinder registers: the controller can't tell); 1FFD bit 3 runs both motors;
// READY polled between commands, a change raising an interrupt for each unit.
//
// What each command does is from NEC's µPD765A/B datasheet; where it says nothing, MAME's upd765.cpp
// (BSD-3-Clause, Olivier Galibert) and Fuse's upd_fdc.c are the authorities, each fact named where it's
// used. The drive is Fuse's: ready two turns (400 ms) after the motor starts with a disk in, not ready
// 300 ms after it stops, 300 rpm; a 3" drive with no disk in reads write-protected (the +3 manual, ch. 8
// pt 27), and a drive that isn't there reads neither ready nor write-protected (DD ASK 1 in the +3's
// ROM 2 counts such a unit missing). docs/plus3.md has the sources together.
//
// In time, as the chip is: the disk turns at 300 rpm, 6250 bytes a turn at 250 kbps (a byte every 32 µs);
// Read ID waits for the next ID to come round, Read Data for each sector, and each byte is there as it
// comes off the disk, the CPU having until the next one to take it (or it's an overrun, never on a
// sector's last byte: the 765A); a sector not found is given up at the second index hole; Format starts
// at the index hole and takes the turn; a seek steps every (16 - SRT) x 2 ms at the +3's 4 MHz, and the
// head loads in HLT x 4 ms; READY is polled every 2.048 ms. `timed = false` does it all at once, for speed.
//
// A disk is a list of tracks, each a list of sectors with their IDs (C, H, R, N), the two status bytes
// a reading of the sector gave when it was imaged, and their data: what DSK and EDSK images hold.
// Images come in as DSK or EDSK bytes and go out as EDSK.
//
// floooh's chips upd765.h (zlib licence) was read while writing this; nothing here is from it.

#pragma once

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

namespace fdc {

struct Sector {
    uint8_t c = 0, h = 0, r = 0, n = 0, st1 = 0, st2 = 0;
    std::vector<uint8_t> data;
    uint32_t reads = 0;             // which copy of a weak sector comes next
};

struct Track {
    std::vector<Sector> sectors;    // in the order they pass the head after the index hole
    uint8_t gap3 = 0x4E, filler = 0xE5;
    bool fm = false;                // recorded FM (EDSK's recording mode 1); else MFM
};

constexpr int TRACK_BYTES = 6250;   // 250 kbps for 200 ms
constexpr int TRACK_LEAD = 146;     // gap 4a, sync, index mark, gap 1 (MFM, IBM System 34)
constexpr int SECTOR_OVERHEAD = 62; // sync, marks, ID, CRCs and gap 2 around each sector's data

inline int sector_size(int n) { return n > 7 ? 16384 : 128 << n; }   // MAME's calc_sector_size

struct Disk {
    int cyls = 0, sides = 1;
    std::vector<Track> tracks;      // [c * sides + s]
    std::string creator = "omse-ai";

    void blank(int c, int s) { cyls = c; sides = s; tracks.assign(size_t(c) * s, Track{}); }
    Track* track(int c, int s) {
        if (c < 0 || c >= cyls || s < 0 || s >= sides) return nullptr;
        return &tracks[size_t(c) * sides + s];
    }

    // DSK ("MV - CPC") or EDSK ("EXTENDED CPC DSK"), checked as it's read: false if it isn't one.
    bool load(const uint8_t* b, size_t len) {
        if (len < 0x100) return false;
        const bool ext = memcmp(b, "EXTENDED", 8) == 0;
        if (!ext && memcmp(b, "MV - CPC", 8) != 0) return false;
        const int nc = b[0x30], ns = b[0x31];
        if (nc == 0 || ns < 1 || ns > 2 || 0x34 + nc * ns > 0x100) return false;
        Disk d;
        d.blank(nc, ns);
        d.creator.assign((const char*)b + 0x22, strnlen((const char*)b + 0x22, 14));
        size_t pos = 0x100;
        for (int k = 0; k < nc * ns; k++) {
            const size_t size = ext ? size_t(b[0x34 + k]) * 256 : size_t(b[0x32] | b[0x33] << 8);
            if (size == 0) continue;                        // unformatted: no Track-Info
            if (size < 0x100 || pos + size > len) return false;
            const uint8_t* t = b + pos;
            if (memcmp(t, "Track-Info", 10) != 0) return false;
            Track& tr = d.tracks[k];
            const int nsec = t[0x15];
            if (0x18 + 8 * nsec > 0x100) return false;
            tr.gap3 = t[0x16];
            tr.filler = t[0x17];
            tr.fm = ext && t[0x13] == 1;
            size_t at = 0x100;
            for (int j = 0; j < nsec; j++) {
                const uint8_t* si = t + 0x18 + 8 * j;
                Sector s;
                s.c = si[0]; s.h = si[1]; s.r = si[2]; s.n = si[3]; s.st1 = si[4]; s.st2 = si[5];
                size_t dl = ext ? size_t(si[6] | si[7] << 8) : size_t(sector_size(std::min<int>(t[0x14], 6)));
                if (at + dl > size) {
                    if (ext) return false;
                    dl = at < size ? size - at : 0;         // a standard image's 8K sector: what's there
                }
                s.data.assign(t + at, t + at + dl);
                at += dl;
                tr.sectors.push_back(std::move(s));
            }
            pos += size;
        }
        *this = std::move(d);
        return true;
    }

    std::vector<uint8_t> save() const {
        std::vector<uint8_t> out(0x100, 0);
        memcpy(out.data(), "EXTENDED CPC DSK File\r\nDisk-Info\r\n", 34);
        memcpy(out.data() + 0x22, creator.data(), std::min<size_t>(creator.size(), 14));
        out[0x30] = uint8_t(cyls);
        out[0x31] = uint8_t(sides);
        for (int k = 0; k < cyls * sides && 0x34 + k < 0x100; k++) {
            const Track& tr = tracks[k];
            if (tr.sectors.empty()) continue;
            std::vector<uint8_t> t(0x100, 0);
            memcpy(t.data(), "Track-Info\r\n", 12);
            t[0x10] = uint8_t(k / sides);
            t[0x11] = uint8_t(k % sides);
            t[0x13] = tr.fm ? 1 : 0;
            t[0x14] = tr.sectors[0].n;
            const int nsec = std::min<int>(int(tr.sectors.size()), 29);
            t[0x15] = uint8_t(nsec);
            t[0x16] = tr.gap3;
            t[0x17] = tr.filler;
            for (int j = 0; j < nsec; j++) {
                const Sector& s = tr.sectors[j];
                uint8_t* si = t.data() + 0x18 + 8 * j;
                si[0] = s.c; si[1] = s.h; si[2] = s.r; si[3] = s.n; si[4] = s.st1; si[5] = s.st2;
                si[6] = uint8_t(s.data.size()); si[7] = uint8_t(s.data.size() >> 8);
                t.insert(t.end(), s.data.begin(), s.data.end());
            }
            t.resize((t.size() + 255) / 256 * 256, 0);
            out[0x34 + k] = uint8_t(t.size() / 256);
            out.insert(out.end(), t.begin(), t.end());
        }
        return out;
    }
};

struct Drive {
    bool present = false;
    int heads = 1;                  // the +3's 3" drive has one
    int max_cyl = 42;               // how far in the head can step
    bool loaded = false, wp = false;
    Disk disk;
    int cyl = 0;                    // where the head is
    bool motor = false;
    uint64_t ready_from = UINT64_MAX, ready_until = UINT64_MAX;
    uint64_t phase = 0;             // where the disk was in its turn when it went in

    bool ready(uint64_t t) const { return present && loaded && t >= ready_from && t < ready_until; }
    bool wp_line() const { return present && (!loaded || wp); }
    bool t0() const { return present && cyl == 0; }
    Track* track(int side) { return loaded ? disk.track(cyl, heads == 1 ? 0 : side) : nullptr; }
};

class Upd765 {
public:
    Drive drive[2];
    struct LogEntry { uint64_t t; uint8_t ncmd, cmd[9], nres, res[7]; uint32_t xfer; uint64_t done; };
    std::vector<LogEntry> log;
    bool timed = true;              // false: everything at once (stage 1's controller), for speed

    void clock(int cpu_hz) {
        hz = cpu_hz;
        spinup = ms(400);           // two turns (Fuse's fdd.c)
        spindown = ms(300);         // a turn and a half
    }

    // /RESET: idle, nothing pending, no seeks (the datasheet: SRT, HUT and HLT stay); PCNs as at power-on.
    void reset() {
        phase = IDLE;
        ncmd = want = nres = rpos = 0;
        for (int u = 0; u < 4; u++) {
            pending[u] = busy[u] = polled[u] = false;
            pcn[u] = 0;
            seek_end[u] = UINT64_MAX;
        }
        xfer.clear();
        xpos = 0;
        idle_since = 0;
        head_until = 0;
    }

    void motor(bool on, uint64_t t) {
        for (Drive& d : drive) {
            if (d.motor == on) continue;
            if (on) {
                if (!d.ready(t)) d.ready_from = t + spinup;     // still spinning down: stays ready
                d.ready_until = UINT64_MAX;
            } else {
                if (d.ready(t)) d.ready_until = t + spindown;
                else d.ready_from = UINT64_MAX;
            }
            d.motor = on;
        }
    }

    void insert(int k, Disk&& disk, bool wp, uint64_t t) {
        Drive& d = drive[k];
        d.disk = std::move(disk);
        d.loaded = true;
        d.wp = wp;
        d.phase = t;
        d.ready_from = d.motor ? t + spinup : UINT64_MAX;
        d.ready_until = UINT64_MAX;
    }

    void eject(int k) {
        Drive& d = drive[k];
        d.loaded = false;
        d.disk = Disk{};
        d.ready_from = UINT64_MAX;
    }

    uint8_t status(uint64_t t) {
        update(t);
        uint8_t v = 0;
        switch (phase) {
        case IDLE: v = 0x80; break;
        case COMMAND: v = 0x90; break;
        case EXEC: v = exec_status(); break;
        case RESULT: v = 0xD0; break;
        }
        for (int u = 0; u < 4; u++) if (busy[u]) v |= 1 << u;
        return v;
    }

    uint8_t read(uint64_t t) {
        update(t);
        if (phase == RESULT) {
            const uint8_t v = res[rpos++];
            if (rpos == nres) finish();
            return v;
        }
        if (phase == EXEC && !writing() && xpos < xfer.size() && now >= avail[xpos]) {
            const uint8_t v = xfer[xpos++];
            entry.xfer++;
            update(t);
            return v;
        }
        return 0xFF;                // the datasheet calls it illegal; nothing useful on the bus
    }

    void write(uint8_t v, uint64_t t) {
        update(t);
        if (phase == IDLE) {
            ncmd = 0;
            want = command_length(v);
            phase = COMMAND;
            entry = LogEntry{t, 0, {}, 0, {}, 0, 0};
        }
        if (phase == COMMAND) {
            cmd[ncmd++] = v;
            entry.cmd[entry.ncmd++] = v;
            if (ncmd == want) execute();
        } else if (phase == EXEC && writing() && xpos < avail.size() && now >= avail[xpos]) {
            exec_write(v);
            update(t);
        }
    }

    int phase_now() const { return phase; }
    uint8_t pcn_of(int u) const { return pcn[u]; }

private:
    enum { IDLE, COMMAND, EXEC, RESULT };
    enum { C_READ_TRACK = 2, C_SPECIFY = 3, C_SENSE_DRIVE = 4, C_WRITE = 5, C_READ = 6, C_RECAL = 7,
           C_SENSE_INT = 8, C_WRITE_DEL = 9, C_READ_ID = 10, C_READ_DEL = 12, C_FORMAT = 13, C_SEEK = 15,
           C_SCAN_EQ = 17, C_SCAN_LE = 25, C_SCAN_HE = 29 };
    // where things are in a sector, in bytes from the start of its sync (MFM, IBM System 34): 12 sync,
    // the ID mark and the ID with its CRC (to +22), gap 2 (22), 12 sync and the data mark (to +60), data
    static constexpr int ID_MARK = 12, ID_END = 22, DATA_AT = 60;

    int hz = 3546900;
    uint64_t spinup = 0, spindown = 0, now = 0, idle_since = 0;
    int phase = IDLE;
    uint8_t cmd[9] = {}, res[7] = {};
    int ncmd = 0, want = 0, nres = 0, rpos = 0;
    uint8_t pcn[4] = {}, st0p[4] = {};
    bool pending[4] = {}, busy[4] = {}, polled[4] = {};
    uint64_t seek_end[4] = {UINT64_MAX, UINT64_MAX, UINT64_MAX, UINT64_MAX};
    int seek_steps[4] = {};          // signed: in (+) or out (-), applied to the head when the seek ends
    uint8_t seek_st0[4] = {};        // its ST0, reported once it has ended (a READY change pending till then stays)
    uint8_t seek_pcn[4] = {};        // and where the unit's PCN will be: it changes when the head arrives
    uint8_t spec[2] = {};
    uint64_t head_until = 0;         // the head stays loaded until then (HUT after the last read or write)
    LogEntry entry{};
    // execution: the bytes a read gives (or a write or format takes), when each is there (or wanted),
    // the last one of each sector (the 765A never flags an overrun on a sector's final byte), the
    // sector each belongs to, and when the command is over
    int op = 0;
    std::vector<uint8_t> xfer;
    std::vector<uint64_t> avail;
    std::vector<uint8_t> last_of_sector;
    std::vector<uint16_t> xsec;
    struct Chrn { uint8_t c, h, r, n; };
    std::vector<Chrn> chrn;
    uint64_t result_at = 0;
    size_t xpos = 0;
    uint8_t st0 = 0, st1 = 0, st2 = 0, rc = 0, rh = 0, rr = 0, rn = 0;
    // writing: the sectors written into, in order, and where each one's bytes start in the stream
    std::vector<Sector*> wsecs;
    std::vector<size_t> wfrom;
    Drive* wdrive = nullptr;
    std::vector<uint8_t> fids;
    // scanning: for each sector scheduled, when its CRC has gone by; this sector's comparison so far
    std::vector<uint64_t> scan_end;
    std::vector<std::array<uint8_t, 3>> scan_flags;   // ST0-ST2 as they stood when each was scheduled
    bool scan_ok = true, scan_eq = true;

    uint64_t ms(int m) const { return uint64_t(hz) * uint64_t(m) / 1000; }
    uint64_t later(uint64_t dt) const { return timed ? now + dt : now; }

    // The disk's turn: byte positions counted from when it went in, 250 kbps.
    uint64_t byte_at(const Drive& d, uint64_t t) const { return t <= d.phase ? 0 : (t - d.phase) * 31250 / uint64_t(hz); }
    uint64_t time_of(const Drive& d, uint64_t b) const { return d.phase + (b * uint64_t(hz) + 31249) / 31250; }
    // the first time at or after byte b that position p of the track (0 = the index hole) comes round
    static uint64_t next_pos(uint64_t b, int p) {
        uint64_t at = b / TRACK_BYTES * TRACK_BYTES + uint64_t(p);
        return at < b ? at + TRACK_BYTES : at;
    }
    static std::vector<int> layout(const Track& tr) {
        std::vector<int> pos;
        int p = TRACK_LEAD;
        for (const Sector& s : tr.sectors) { pos.push_back(p); p += SECTOR_OVERHEAD + sector_size(s.n) + tr.gap3; }
        return pos;
    }

    static int command_length(uint8_t v) {
        switch (v & 0x1F) {
        case C_READ: case C_READ_DEL: case C_WRITE: case C_WRITE_DEL: case C_READ_TRACK:
        case C_SCAN_EQ: case C_SCAN_LE: case C_SCAN_HE: return 9;
        case C_READ_ID: case C_RECAL: case C_SENSE_DRIVE: return 2;
        case C_SEEK: case C_SPECIFY: return 3;
        case C_FORMAT: return 6;
        default: return 1;           // Sense Interrupt Status, and every invalid code
        }
    }

    // the execution phases where the CPU sends the bytes: Write Data, Format, and the Scans (whose bytes
    // are compared with the disk's)
    bool writing() const { return op == C_WRITE || op == C_WRITE_DEL || op == C_FORMAT || scanning(); }
    bool scanning() const { return op == C_SCAN_EQ || op == C_SCAN_LE || op == C_SCAN_HE; }

    // US1 isn't connected: units 0 and 2 are drive A, 1 and 3 drive B.
    Drive* unit_drive(int u) { return drive[u & 1].present ? &drive[u & 1] : nullptr; }
    bool unit_ready(int u, uint64_t t) { Drive* d = unit_drive(u); return d && d->ready(t); }

    // Everything that happens by itself, brought up to now: seeks ending, ready polling, the end of an
    // execution phase (and an overrun, if the CPU was too slow).
    void update(uint64_t t) {
        now = t;
        for (int u = 0; u < 4; u++) {
            if (seek_end[u] > t) continue;
            seek_end[u] = UINT64_MAX;
            if (Drive* d = unit_drive(u)) d->cyl = std::clamp(d->cyl + seek_steps[u], 0, d->max_cyl);
            st0p[u] = seek_st0[u];                      // the seek's end replaces whatever was pending (MAME)
            pcn[u] = seek_pcn[u];
            pending[u] = true;
        }
        if (phase == EXEC) exec_update();
        poll(t);
    }

    // Between commands the controller polls each unit's READY, every 2.048 ms at 4 MHz (the datasheet);
    // a change raises an interrupt for it, unless one is already waiting (MAME's run_drive_ready_polling).
    void poll(uint64_t t) {
        if (phase != IDLE) return;
        uint64_t at = t;
        if (timed) {
            const uint64_t period = uint64_t(hz) * 2048 / 1000000;
            at = t / period * period;
            if (at < idle_since) return;                // no poll since the last command ended
        }
        for (int u = 0; u < 4; u++) {
            if (seek_end[u] != UINT64_MAX) continue;    // stepping: not polled (MAME: busy drives aren't)
            const bool r = unit_ready(u, at);
            if (r == polled[u]) continue;
            polled[u] = r;
            if (!pending[u]) { st0p[u] = uint8_t(0xC0 | u | (r ? 0 : 0x08)); pending[u] = true; }
        }
    }

    void finish() {
        entry.done = now;
        entry.nres = uint8_t(nres);
        memcpy(entry.res, res, size_t(nres));
        log.push_back(entry);
        phase = IDLE;
        op = 0;
        idle_since = now;
    }

    void result(std::initializer_list<uint8_t> r) {
        nres = 0;
        for (uint8_t v : r) res[nres++] = v;
        rpos = 0;
        phase = RESULT;
    }

    void to_result() {
        if (op == C_READ || op == C_READ_DEL || op == C_WRITE || op == C_WRITE_DEL || op == C_READ_ID || op == C_FORMAT ||
            op == C_READ_TRACK || scanning()) {
            // the head unloads HUT after the command (16 ms a unit, 0 meaning 16, doubled at 4 MHz)
            const int hut = spec[0] & 0x0F;
            head_until = now + ms(32 * (hut ? hut : 16));
        }
        result({st0, st1, st2, rc, rh, rr, rn});
    }

    void no_result() {
        nres = 0;
        finish();
    }

    // The execution phase: RQM when the next byte is there (or wanted), EXM while a sector's data is
    // going by (MAME's msr_r: EXM and DIO only with a transfer in progress; CB alone while searching).
    uint8_t exec_status() const {
        uint8_t v = 0x10;
        if (xpos < avail.size()) {
            const bool in_sector = xpos > 0 && !last_of_sector[xpos - 1];
            if (now >= avail[xpos]) v |= writing() ? 0xA0 : 0xE0;
            else if (in_sector) v |= writing() ? 0x20 : 0x60;
        }
        return v;
    }

    void exec_update() {
        if (xpos < avail.size()) {
            // too slow for the disk: the next byte has come off it (or gone by, writing) while this one
            // waited; never on a sector's last byte (the datasheet: the 765A's OR rule)
            if (timed && !last_of_sector[xpos] && xpos + 1 < avail.size() && now >= avail[xpos + 1]) {
                const Chrn& s = chrn[xsec[xpos]];
                st0 = uint8_t((st0 & 7) | 0x40);
                st1 |= 0x10;
                rc = s.c; rh = s.h; rr = s.r; rn = s.n;
                xpos = avail.size();
                if (op == C_FORMAT) format_commit();
                return to_result();
            }
            return;
        }
        if (now >= result_at) to_result();
    }

    void execute() {
        op = cmd[0] & 0x1F;
        const int u = cmd[1] & 3;
        switch (op) {
        case C_SPECIFY:
            spec[0] = cmd[1];
            spec[1] = cmd[2];
            return no_result();
        case C_SENSE_INT: {
            int k = 0;
            while (k < 4 && !pending[k]) k++;
            if (k == 4) return invalid();               // nothing pending (Fuse; MAME's ST0_UNK)
            pending[k] = false;
            busy[k] = false;
            return result({st0p[k], pcn[k]});
        }
        case C_SENSE_DRIVE: {
            Drive* d = unit_drive(u);
            uint8_t st3 = cmd[1] & 7;
            if (d) {
                if (d->ready(now)) st3 |= 0x20;
                if (d->wp_line()) st3 |= 0x40;
                if (d->t0()) st3 |= 0x10;
                if (d->heads == 2) st3 |= 0x08;
            }
            return result({st3});
        }
        case C_SEEK:
        case C_RECAL:
            return seek(u, op == C_RECAL);
        case C_READ_ID:
            return read_id(u);
        case C_READ:
        case C_READ_DEL:
            return read_data(u);
        case C_WRITE:
        case C_WRITE_DEL:
            return write_data(u);
        case C_FORMAT:
            return format(u);
        case C_READ_TRACK:
            return read_track(u);
        case C_SCAN_EQ:
        case C_SCAN_LE:
        case C_SCAN_HE:
            return scan(u);
        default:
            return invalid();                           // 80h, no interrupt
        }
    }

    void invalid() { op = 0; result({0x80}); }

    // Seek and Recalibrate: no result phase; the end is an interrupt, sensed with Sense Interrupt Status.
    // A step every (16 - SRT) x 2 ms at the +3's 4 MHz (the datasheet's times are for 8 MHz; MAME's
    // 500 x (16 - SRT) cycles at 250 kHz). The controller steps the head by the difference from its own
    // PCN for the unit, which it can't check; Recalibrate steps out until Track 0, giving up after 77.
    void seek(int u, bool recal) {
        Drive* d = unit_drive(u);
        polled[u] = unit_ready(u, now);
        busy[u] = true;
        if (!d || !d->ready(now)) {
            st0p[u] = uint8_t(u | 0x68);                // SE, NR, AT; the head unmoved (MAME)
            pending[u] = true;
            return no_result();
        }
        int steps;
        if (recal) {
            steps = -std::min(d->cyl, 77);
            seek_pcn[u] = 0;
            seek_st0[u] = uint8_t(u | 0x20 | (d->cyl + steps == 0 ? 0 : 0x50));   // SE, or SE EC AT
        } else {
            steps = int(cmd[2]) - int(pcn[u]);
            seek_pcn[u] = cmd[2];
            seek_st0[u] = uint8_t(u | 0x20);
        }
        seek_steps[u] = steps;
        const uint64_t step = ms(2 * (16 - (spec[0] >> 4)));
        seek_end[u] = later(step * uint64_t(std::abs(steps)));
        if (seek_end[u] <= now) update(now);
        no_result();
    }

    // The common start of the commands that need the disk: ready, the head loaded (HLT, 4 ms a unit at
    // 4 MHz: MAME's 500 x (spec & FEh) cycles; only if it was unloaded, the datasheet: it stays loaded
    // for HUT after a read or write), and a track under the head the command's modulation reads.
    uint64_t head_load() const { return now < head_until ? now : later(ms(2 * (spec[1] & 0xFE))); }
    Track* begin(int u, Drive*& d, uint64_t& from) {
        d = unit_drive(u);
        polled[u] = unit_ready(u, now);
        st0 = uint8_t(cmd[1] & 7);
        st1 = st2 = 0;
        xfer.clear(); avail.clear(); last_of_sector.clear(); xsec.clear(); chrn.clear();
        xpos = 0;
        from = head_load();
        if (!d || !d->ready(now)) { st0 |= 0x48; return nullptr; }    // NR, AT
        Track* tr = d->track((cmd[1] >> 2) & 1);
        const bool mfm = cmd[0] & 0x40;
        if (!tr || tr->sectors.empty() || tr->fm == mfm) return nullptr;
        return tr;
    }

    // Done at `when`: the result then (at once if untimed), with nothing to transfer.
    void end_at(uint64_t when) {
        result_at = timed ? when : now;
        phase = EXEC;
        exec_update();
    }

    // Two index holes without the sector, from byte b (the datasheet: ND, or MA if no ID at all).
    uint64_t two_holes(const Drive& d, uint64_t b) const { return time_of(d, next_pos(b + 1, 0) + TRACK_BYTES); }

    void read_id(int u) {
        Drive* d;
        uint64_t from;
        Track* tr = begin(u, d, from);
        rc = rh = rr = rn = 0;
        if (st0 & 0x08) return to_result();             // not ready: at once
        if (!tr) { st0 |= 0x40; st1 |= 0x01; return end_at(two_holes(*d, byte_at(*d, from))); }   // MA
        // the next ID mark to pass the head
        const uint64_t b = byte_at(*d, from);
        const std::vector<int> pos = layout(*tr);
        size_t best = 0;
        uint64_t best_at = UINT64_MAX;
        for (size_t k = 0; k < pos.size(); k++) {
            const uint64_t at = next_pos(b, pos[k] + ID_MARK);
            if (at < best_at) { best_at = at; best = k; }
        }
        const Sector& s = tr->sectors[best];
        rc = s.c; rh = s.h; rr = s.r; rn = s.n;
        end_at(time_of(*d, best_at - ID_MARK + ID_END));
    }

    // Find the sector (C, H, R, N all matching, as MAME's sector_matches); on the way, IDs with the
    // wrong cylinder set WC (and BC for FF), cleared if it's found (MAME's read_data_continue).
    // Returns its index on the track, or -1 (with ND, or DE for an ID with a bad CRC).
    int find(Track* tr, uint8_t c, uint8_t h, uint8_t r, uint8_t n) {
        bool wc = false, bc = false;
        for (size_t k = 0; k < tr->sectors.size(); k++) {
            Sector& s = tr->sectors[k];
            if (s.c == c && s.h == h && s.r == r && s.n == n) {
                if ((s.st1 & 0x20) && !(s.st2 & 0x20)) { st0 |= 0x40; st1 |= 0x20; return -1; }  // ID CRC
                return int(k);
            }
            if (s.c != c) { wc = true; if (s.c == 0xFF) bc = true; }
        }
        st0 |= 0x40;
        st1 |= 0x04;                                    // ND
        if (wc) st2 |= 0x10;
        if (bc) st2 |= 0x02;
        return -1;
    }

    // The bytes a read of the sector gives: 128 << N (DTL when N is 0), from what was imaged; a weak
    // sector (several copies stored) gives the next copy each time; a short one runs on into gap bytes.
    std::vector<uint8_t> sector_bytes(Sector& s) {
        return sector_bytes(s, cmd[5] == 0 ? std::max<size_t>(1, cmd[8]) : size_t(sector_size(s.n)));
    }
    std::vector<uint8_t> sector_bytes(Sector& s, size_t size) {
        const size_t full = size_t(sector_size(s.n));
        size_t from = 0;
        if (s.data.size() > full && s.data.size() % full == 0) from = (s.reads++ % (s.data.size() / full)) * full;
        std::vector<uint8_t> v;
        v.reserve(size);
        for (size_t i = 0; i < size; i++) v.push_back(from + i < s.data.size() ? s.data[from + i] : 0x4E);   // MFM gap bytes
        return v;
    }

    // A sector's bytes into the transfer, each there as it comes off the disk; returns the byte after its CRC.
    uint64_t schedule(const Drive& d, uint64_t start, const std::vector<uint8_t>& b) {
        const uint16_t k = uint16_t(chrn.size());
        chrn.push_back({rc, rh, rr, rn});
        for (size_t i = 0; i < b.size(); i++) {
            xfer.push_back(b[i]);
            avail.push_back(timed ? time_of(d, start + DATA_AT + i + 1) : now);
            last_of_sector.push_back(i + 1 == b.size());
            xsec.push_back(k);
        }
        return start + DATA_AT + b.size() + 2;
    }

    // Read Data / Read Deleted Data, R to EOT. TC is never given on the +3, so a read that gets to EOT
    // ends with AT and EN, C H R N as they were (MAME; Fuse: "in +3 uPD765 never got TC"); MT carries on
    // to side 1 first. Each sector waits for its ID to come round; the result follows the last CRC.
    void read_data(int u) {
        Drive* d;
        uint64_t from;
        Track* tr = begin(u, d, from);
        rc = cmd[2]; rh = cmd[3]; rr = cmd[4]; rn = cmd[5];
        if (st0 & 0x08) return to_result();
        if (!tr) { st0 |= 0x40; st1 |= 0x05; return end_at(two_holes(*d, byte_at(*d, from))); }  // MA, ND (MAME)
        const bool mt = cmd[0] & 0x80, sk = cmd[0] & 0x20, deleted_cmd = op == C_READ_DEL;
        const uint8_t eot = cmd[6];
        uint64_t b = byte_at(*d, from);
        for (;;) {
            const int k = find(tr, rc, rh, rr, rn);
            if (k < 0) { b = byte_at(*d, two_holes(*d, b)); break; }
            Sector* s = &tr->sectors[k];
            const uint64_t start = next_pos(b, layout(*tr)[k]);
            if (s->st2 & 0x01) { st0 |= 0x40; st1 |= 0x01; st2 |= 0x01; b = start + DATA_AT; break; }  // MA, MD
            const bool deleted = s->st2 & 0x40;
            bool stop = false;
            if (deleted != deleted_cmd) {
                if (!sk) {
                    st2 |= 0x40;                        // CM: this sector, then stop
                    stop = true;
                } else {
                    b = start + DATA_AT + sector_size(s->n) + 2;
                    if (!advance(tr, d, mt, eot)) break;
                    continue;
                }
            }
            b = schedule(*d, start, sector_bytes(*s));
            if ((s->st1 & 0x20) && (s->st2 & 0x20)) { st0 |= 0x40; st1 |= 0x20; st2 |= 0x20; break; }  // data CRC
            if (stop || !advance(tr, d, mt, eot)) break;
        }
        end_at(time_of(*d, b));
    }

    // After a sector: R+1, or at EOT the other side (MT, from side 0) or the end of the cylinder.
    bool advance(Track*& tr, Drive* d, bool mt, uint8_t eot) {
        if (rr != eot) { rr++; return true; }
        if (mt) {
            rh ^= 1;
            rr = 1;
            if (rh & 1) {
                st0 |= 0x04;
                tr = d->track(1);
                if (!tr || tr->sectors.empty()) { st0 |= 0x40; st1 |= 0x05; return false; }
                return true;
            }
        }
        st0 |= 0x40;
        st1 |= 0x80;                                    // EN
        return false;
    }

    // Read a Track: from the index hole, every sector's data field in the order they pass, 128 << N
    // bytes of the command's N each (DTL for N 0), whatever the sector's own size; errors noted and
    // read through; ND if a sector's ID isn't the command's (the last one's, as MAME has it); done after
    // EOT sectors, with AT and EN (no TC on a +3; MAME's read_track_continue); MA if no ID at all.
    void read_track(int u) {
        Drive* d;
        uint64_t from;
        Track* tr = begin(u, d, from);
        rc = cmd[2]; rh = cmd[3]; rr = cmd[4]; rn = cmd[5];
        if (st0 & 0x08) return to_result();
        if (!tr) { st0 |= 0x40; st1 |= 0x01; return end_at(two_holes(*d, byte_at(*d, from))); }
        const std::vector<int> pos = layout(*tr);
        const size_t nsec = tr->sectors.size();
        const size_t size = cmd[5] == 0 ? std::max<size_t>(1, cmd[8]) : size_t(sector_size(cmd[5]));
        const uint64_t index = next_pos(byte_at(*d, from) + 1, 0);
        uint64_t b = index;
        for (size_t count = 0;; count++) {
            if (count == 2 * nsec) {                    // round to the index hole a second time: give up
                st0 |= 0x40;
                b = index + 2 * TRACK_BYTES;
                break;
            }
            Sector& s = tr->sectors[count % nsec];
            const uint64_t start = index + uint64_t(count / nsec) * TRACK_BYTES + uint64_t(pos[count % nsec]);
            if (s.c == cmd[2] && s.h == cmd[3] && s.r == cmd[4] && s.n == cmd[5]) st1 &= uint8_t(~0x04);
            else st1 |= 0x04;
            if ((s.st1 & 0x20) && !(s.st2 & 0x20)) st1 |= 0x20;                       // ID CRC: noted
            if (s.st2 & 0x01) { st0 |= 0x40; st1 |= 0x01; st2 |= 0x01; b = start + DATA_AT; break; }  // MA MD
            b = schedule(*d, start, sector_bytes(s, size));
            if ((s.st1 & 0x20) && (s.st2 & 0x20)) { st1 |= 0x20; st2 |= 0x20; }       // data CRC: noted
            if (count + 1 == cmd[6]) { st0 |= 0x40; st1 |= 0x80; break; }              // EOT sectors: EN
        }
        end_at(time_of(*d, b));
    }

    // The Scans: R to EOT (R stepping by STP, 1 or 2), each sector's data compared byte by byte with the
    // bytes the CPU sends, FFh on either side meeting any condition; the first sector all equal (SH), or
    // all low-or-equal / high-or-equal for those two (neither SH nor SN when not all equal), ends it at
    // that sector's end, R stepped on past it; none by EOT is SN, with AT and EN (the datasheet; MAME for
    // the end without TC). A deleted mark with SK 0 makes that sector the last; SK 1 skips it; both set CM.
    void scan(int u) {
        Drive* d;
        uint64_t from;
        Track* tr = begin(u, d, from);
        rc = cmd[2]; rh = cmd[3]; rr = cmd[4]; rn = cmd[5];
        scan_end.clear();
        scan_flags.clear();
        scan_ok = scan_eq = true;
        if (st0 & 0x08) return to_result();
        if (!tr) { st0 |= 0x40; st1 |= 0x05; return end_at(two_holes(*d, byte_at(*d, from))); }
        const bool sk = cmd[0] & 0x20;
        const int stp = cmd[8] == 2 ? 2 : 1;
        uint64_t b = byte_at(*d, from);
        bool reached_eot = false;
        for (;;) {
            const int k = find(tr, rc, rh, rr, rn);
            if (k < 0) { b = byte_at(*d, two_holes(*d, b)); break; }
            Sector& s = tr->sectors[size_t(k)];
            const uint64_t start = next_pos(b, layout(*tr)[size_t(k)]);
            if (s.st2 & 0x01) { st0 |= 0x40; st1 |= 0x01; st2 |= 0x01; b = start + DATA_AT; break; }
            const bool deleted = s.st2 & 0x40;
            if (deleted) st2 |= 0x40;
            if (deleted && sk) {
                b = start + DATA_AT + sector_size(s.n) + 2;
            } else {
                b = schedule(*d, start, sector_bytes(s));
                scan_end.push_back(time_of(*d, b));
                scan_flags.push_back({st0, st1, st2});
                if (deleted) { reached_eot = true; break; }              // the last sector, as if EOT
            }
            if (rr == cmd[6]) { reached_eot = true; break; }
            rr = uint8_t(rr + stp);
        }
        if (reached_eot) { st0 |= 0x40; st1 |= 0x80; st2 |= 0x04; }    // nothing met: SN, and the end
        end_at(time_of(*d, b));
    }

    void scan_byte(uint8_t p) {
        const uint8_t dv = xfer[xpos];
        if (dv != p && dv != 0xFF && p != 0xFF) {
            scan_eq = false;
            if (op == C_SCAN_EQ || (op == C_SCAN_LE && dv > p) || (op == C_SCAN_HE && dv < p)) scan_ok = false;
        }
        const bool sector_done = last_of_sector[xpos];
        const uint16_t k = xsec[xpos];
        xpos++;
        if (!sector_done) return;
        if (!scan_ok) { scan_ok = scan_eq = true; return; }
        // met: done at this sector's end, R stepped past it (or, at EOT, the next cylinder), as with TC
        const Chrn& s = chrn[k];
        const int stp = cmd[8] == 2 ? 2 : 1;
        st0 = uint8_t(scan_flags[k][0] & ~0xC0);       // as things stood at this sector, not later ones
        st1 = uint8_t(scan_flags[k][1] & ~0x84);
        st2 = uint8_t((scan_flags[k][2] & ~0x0C) | (scan_eq ? 0x08 : 0));
        rc = s.c; rh = s.h; rn = s.n;
        if (s.r == cmd[6]) { rc = uint8_t(s.c + 1); rr = 1; } else rr = uint8_t(s.r + stp);
        result_at = timed ? scan_end[k] : now;
        xfer.resize(xpos); avail.resize(xpos); last_of_sector.resize(xpos); xsec.resize(xpos);
    }

    // Write Data / Write Deleted Data: as a read, each sector found as its ID comes round, its bytes
    // wanted one at a time as its data field goes by; each sector is written whole when its last byte
    // comes (a short DTL write padded with zeros, as the datasheet has it for TC).
    void write_data(int u) {
        Drive* d;
        uint64_t from;
        Track* tr = begin(u, d, from);
        rc = cmd[2]; rh = cmd[3]; rr = cmd[4]; rn = cmd[5];
        wsecs.clear();
        wfrom.clear();
        if (st0 & 0x08) return to_result();
        if (d->wp) { st0 |= 0x40; st1 |= 0x02; return to_result(); }   // NW
        if (!tr) { st0 |= 0x40; st1 |= 0x05; return end_at(two_holes(*d, byte_at(*d, from))); }
        wdrive = d;
        const bool mt = cmd[0] & 0x80;
        uint64_t b = byte_at(*d, from);
        for (;;) {
            const int k = find(tr, rc, rh, rr, rn);
            if (k < 0) { b = byte_at(*d, two_holes(*d, b)); break; }
            Sector* s = &tr->sectors[k];
            const uint64_t start = next_pos(b, layout(*tr)[k]);
            const size_t len = cmd[5] == 0 ? std::max<size_t>(1, cmd[8]) : size_t(sector_size(rn));
            wsecs.push_back(s);
            wfrom.push_back(xfer.size());
            b = schedule(*d, start, std::vector<uint8_t>(len, 0));
            if (!advance(tr, d, mt, cmd[6])) break;
        }
        end_at(time_of(*d, b));
    }

    // Format: N, SC, GPL, D; at the index hole, C H R N for each sector, wanted as each ID is written;
    // done at the next index hole. The data fields are D; what doesn't fit in the turn isn't there (a
    // real format would wrap round and spoil the first sectors instead). Result ST0 ST1 ST2 0 0 0 N
    // (MAME; the datasheet says C H R N mean nothing here).
    void format(int u) {
        Drive* d = unit_drive(u);
        polled[u] = unit_ready(u, now);
        st0 = uint8_t(cmd[1] & 7);
        st1 = st2 = 0;
        rc = rh = rr = 0;
        rn = cmd[2];
        xfer.clear(); avail.clear(); last_of_sector.clear(); xsec.clear(); chrn.clear();
        xpos = 0;
        fids.clear();
        if (!d || !d->ready(now)) { st0 |= 0x48; return to_result(); }
        if (d->wp) { st0 |= 0x40; st1 |= 0x02; return to_result(); }
        wdrive = d;
        const uint64_t index = next_pos(byte_at(*d, head_load()) + 1, 0);
        chrn.push_back({0, 0, 0, cmd[2]});
        const int cost = SECTOR_OVERHEAD + sector_size(cmd[2]) + cmd[4];
        for (int k = 0; k < cmd[3]; k++) {
            for (int j = 0; j < 4; j++) {               // each ID's bytes wanted just before it's written
                xfer.push_back(0);
                avail.push_back(timed ? time_of(*d, index + TRACK_LEAD + uint64_t(k) * cost + 2 * j) : now);
                last_of_sector.push_back(j == 3);
                xsec.push_back(0);
            }
        }
        end_at(time_of(*d, index + TRACK_BYTES));
    }

    void exec_write(uint8_t v) {
        entry.xfer++;
        if (scanning()) return scan_byte(v);
        xfer[xpos++] = v;
        if (op == C_FORMAT) {
            if (xpos == xfer.size()) format_commit();
            return;
        }
        // a sector is complete: write it
        for (size_t k = 0; k < wsecs.size(); k++) {
            const size_t end = k + 1 < wfrom.size() ? wfrom[k + 1] : xfer.size();
            if (xpos != end) continue;
            Sector* s = wsecs[k];
            std::vector<uint8_t> data(xfer.begin() + long(wfrom[k]), xfer.begin() + long(end));
            data.resize(size_t(sector_size(s->n)), 0);
            s->data = std::move(data);
            s->st1 &= uint8_t(~0x20);
            s->st2 &= uint8_t(~0x61);
            if (op == C_WRITE_DEL) s->st2 |= 0x40;
        }
    }

    void format_commit() {
        Drive* d = wdrive;
        fids.assign(xfer.begin(), xfer.begin() + long(xpos));
        const int side = d->heads == 1 ? 0 : (cmd[1] >> 2) & 1;
        Track* tr = d->disk.track(d->cyl, side);
        if (!tr) {                                      // beyond the image: grow it
            Disk& dk = d->disk;
            const int nc = std::max(dk.cyls, d->cyl + 1), ns = dk.sides;
            Disk g;
            g.blank(nc, ns);
            g.creator = dk.creator;
            for (int c = 0; c < dk.cyls; c++)
                for (int s = 0; s < ns; s++) g.tracks[size_t(c) * ns + s] = std::move(dk.tracks[size_t(c) * ns + s]);
            dk = std::move(g);
            tr = dk.track(d->cyl, side);
        }
        Track nt;
        nt.gap3 = cmd[4];
        nt.filler = cmd[5];
        nt.fm = !(cmd[0] & 0x40);
        int pos = TRACK_LEAD;
        for (size_t k = 0; k + 3 < fids.size(); k += 4) {
            Sector s;
            s.c = fids[k]; s.h = fids[k + 1]; s.r = fids[k + 2]; s.n = fids[k + 3];
            s.data.assign(size_t(sector_size(cmd[2])), cmd[5]);
            const int cost = SECTOR_OVERHEAD + int(s.data.size()) + cmd[4];
            if (pos + cost > TRACK_BYTES) break;
            pos += cost;
            nt.sectors.push_back(std::move(s));
        }
        if (tr) *tr = std::move(nt);
    }
};

}  // namespace fdc
