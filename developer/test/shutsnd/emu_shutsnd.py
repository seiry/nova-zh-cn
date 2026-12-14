#!/usr/bin/env python3
"""SHUTTER.WAV end to end in the emulator, on the real v1.2 and v1.3 program images.

  S1 a 44.1 kHz stereo 24-bit WAV with a LIST chunk (odd size) before fmt and data: shutsnd_boot loads it; the firmware's
     own sample lookup (0x339126 / v1.3 0x339206) returns the new block for every E-shutter id, burst ids capped at their
     stock length; the block holds the mono 48 kHz signal (bit-exact against an integer model, close to a float resample).
  S2 power-switch restart: the journal put the table back to stock, the card no longer has SHUTTER.WAV: the sound is kept.
  S3 a table entry that is neither stock nor ours: refused, nothing written.
  S4 a 32-bit float WAV: refused, table and block untouched.
  M1..M8 mechanical shutter: both development-request call sites are redirected to NOVA's trampolines, the firmware's
     builder still gets r0..r3 and the stack unchanged and its result comes back; a shot on the shooting screen with the
     electronic shutter off queues exactly one E-shutter sound (tone and volume from the settings) through NOVA's task;
     no sound for the electronic shutter (the firmware plays it), while recording, outside the shooting screen, with
     E-Shutter Vol off, or for the second builder of the same shot; a changed site is refused untouched.
  Menu switch (Interface > Shutter sound) and the stock-sound copy NOVASND.BIN; the ways it could go wrong:
  B1 the first load on a camera whose block is still stock overwrites the only copy of the camera sound: it waits
     (PENDING, table and block untouched) until a card write is allowed, writes NOVASND.BIN byte-exact, then loads.
  B2 switching off leaves the custom sound or garbage: table and block come back byte-exact, no mechanical-shot sound.
  B3 switching on again loads a different block than the first time.
  B4 off without a copy on the card corrupts the block: the custom sound stays (KEPT), block untouched.
  B5 a damaged copy is copied in: refused before the block is touched (KEPT).
  B6 the card goes away halfway through the copy: silence (64 B of zeros), never a half block of noise.
  B7 a failing card write loops or blocks the custom sound: one attempt, then SHUTTER.WAV loads without the copy.
  B8 off at start-up after a power-switch restart (block still custom): stock table and block from the copy.
  B9 off at start-up on a stock camera writes anything or opens SHUTTER.WAV: nothing poked, written or opened.
  B10 a bad SHUTTER.WAV over a custom block plays the old block through stock rows: stock restored, E_FORMAT shown.
  B11 the mechanical-shot volume choice: Off silent, Low / High override, Camera follows E-Shutter Vol, nothing when
      the custom sound is off; B12 hooks are not installed while no custom sound plays; B13 the status texts;
  B14 a warm restart (NOVA's statics kept, the journal put rows and call sites back) leaves stock rows over the custom
      block and no hooks: start-up applies again.
  B15 a switch change while the file gate is shut (after a movie, card settling) is lost: it waits for the gate.
  B16 switched off without a copy (KEPT), mechanical shots still play the custom sound.
  R  any single row write leaves a row whose pointer + length runs outside the block (a DMA of unrelated memory):
     every poke of every switch is replayed and checked (R1 off, R2 on, R3 off at start-up).
Artifacts: out/test/shutsnd/block_v1x.wav (what the camera would play) and report.txt.
usage (from developer/): GX80_ROOT=... $PY test/shutsnd/emu_shutsnd.py"""
import os, sys, struct, subprocess, tempfile
import numpy as np
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL, UC_HOOK_CODE
from unicorn.arm_const import UC_CPU_ARM_CORTEX_A15, UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2

HERE = os.path.dirname(os.path.abspath(__file__)); MOD = os.path.abspath(HERE + '/../..')
G = os.environ.get('GX80_ROOT', MOD + '/..'); OUT = MOD + '/out/test/shutsnd'; os.makedirs(OUT, exist_ok=True)
CF = ['--target=armv7a-none-eabi', '-mthumb', '-mcpu=cortex-a7', '-mfloat-abi=soft', '-Oz', '-ffreestanding', '-fno-builtin', '-nostdlib',
      '-fno-pic', '-mno-unaligned-access', '-ffunction-sections', '-fdata-sections', '-Wall', '-Werror']
LINK_AT, FILE_AT, SND_AT, STACK_TOP, STOP = 0x880000, 0x6400000, 0x6800000, 0x7f00000, 0x7ff0000
FW = {12: dict(src=MOD + '/src', sdk=MOD + '/sdk', img='decrypted_v12', tab=0x513240, lo=0x47ec00, hi=0x49ad40, look=0x339126, clean=0x43413c,
               site_a=0x111c82, site_b=0x24a624, build_a=0x1263da, build_b=0x249e88, eshut=0x2b2260, sound=0x2bff28),
      13: dict(src=MOD + '/out/v13/tree/src', sdk=MOD + '/out/v13/tree/sdk13', img='decrypted_v13', tab=0x513340, lo=0x47ed00, hi=0x49ae40,
               look=0x339206, clean=0x43423c, site_a=0x111c7a, site_b=0x24a6a8, build_a=0x1263d2, build_b=0x249f0c, eshut=0x2b230c, sound=0x2bffd4)}
TICKS, ST_S, ST_S2, UI_APP = 0x325e8, 0x1f600c8, 0x1f5d0c8, 0x01d6dbd4
STOCK_LEN = {11: 9600, 12: 9600, 13: 9600, 14: 3840, 15: 4608, 16: 8640, 17: 7104, 18: 7040, 19: 11776, 20: 11520, 21: 11520, 22: 20160}
RC = {'NONE': 0, 'LOADED': 1, 'KEPT': 2, 'OFF': 3, 'PENDING': 4, 'SILENT': 5, 'E_TABLE': -1, 'E_FORMAT': -2, 'E_EMPTY': -3, 'E_HOOK': -4}
ok = True; report = []

def check(what, cond):
    global ok
    line = ('PASS ' if cond else 'FAIL ') + what; print(line, flush=True); report.append(line); ok &= bool(cond)

def chunk(tag, body): return tag + struct.pack('<I', len(body)) + body + (b'\0' if len(body) & 1 else b'')

def wav(rate, ch, bits, frames, tag=1):
    fmt = struct.pack('<HHIIHH', tag, ch, rate, rate * ch * bits // 8, ch * bits // 8, bits)
    if bits == 24:
        q = np.clip(np.round(frames * 8388607), -8388608, 8388607).astype('<i4')
        raw = b''.join(int(v & 0xffffff).to_bytes(3, 'little') for v in q.reshape(-1))
    elif tag == 3: raw = frames.astype('<f4').tobytes()
    else: raw = np.clip(np.round(frames * 32767), -32768, 32767).astype('<i2').tobytes()
    body = b'WAVE' + chunk(b'LIST', b'INFOISFT\x05\0\0\0nova\0') + chunk(b'fmt ', fmt) + chunk(b'data', raw)
    return b'RIFF' + struct.pack('<I', len(body)) + body, raw

def model(raw, rate, ch, bits, cap_samples):
    bps = bits // 8; n = len(raw) // (ch * bps); a = np.frombuffer(raw, np.uint8).reshape(n, ch, bps)
    top = a[:, :, -2].astype(np.int32) | a[:, :, -1].astype(np.int32) << 8
    s = np.where(top >= 32768, top - 65536, top) if bits > 8 else (a[:, :, 0].astype(np.int32) - 128) << 8
    mono = np.trunc(s.sum(axis=1) / ch).astype(np.int64)
    out = []; acc = 0
    for k in range(1, n):
        s0, s1 = int(mono[k - 1]), int(mono[k])
        while acc < 48000 and len(out) < cap_samples:
            out.append(s0 + (((s1 - s0) * ((acc << 14) // 48000)) >> 14)); acc += rate
        if len(out) >= cap_samples: break
        acc -= 48000
    return np.array(out, np.int16), mono

def build(fw):
    c = FW[fw]; t = tempfile.mkdtemp(prefix='shutsnd', dir=OUT); objs = []
    for src in (c['src'] + '/shutsnd.c', HERE + '/stub.c'):
        o = t + '/' + os.path.basename(src) + '.o'; objs.append(o)
        subprocess.run(['clang', *CF, '-I' + c['sdk'], '-I' + c['src'], '-c', src, '-o', o], check=True)
    ld = t + '/t.ld'; open(ld, 'w').write('SECTIONS { . = %#x; .text : { *(.text*) *(.rodata*) } .data : { *(.data*) } .bss : { *(.bss*) *(COMMON) } }' % LINK_AT)
    subprocess.run(['ld.lld', '-T', ld, '--gc-sections', '-e', 'shutsnd_boot', '-u', 'stub_file_at', '-u', 'shutsnd_hook_shots', '-u', 'shutsnd_tick', '-u', 'shutsnd_text', '-u', 'shutsnd_state', *objs, '-o', t + '/t.elf'], check=True)
    und = subprocess.run(['llvm-nm', '-u', t + '/t.elf'], capture_output=True, text=True).stdout.strip()
    check(f'v1.{fw}: shutsnd.c links with no undefined symbol (no libgcc helpers)', und == '')
    subprocess.run(['llvm-objcopy', '-O', 'binary', t + '/t.elf', t + '/t.bin'], check=True)
    sym = {l.split()[2]: int(l.split()[0], 16) for l in subprocess.run(['llvm-nm', t + '/t.elf'], capture_output=True, text=True).stdout.splitlines() if len(l.split()) == 3}
    return open(t + '/t.bin', 'rb').read(), sym

class Cam:
    def __init__(self, fw, code, sym):
        self.c = FW[fw]; self.sym = sym; self.mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB); self.mu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_A15)
        self.mu.mem_map(0, 0x8000000, UC_PROT_ALL)
        self.prog = open(f"{G}/{self.c['img']}/program.plaintext.bin", 'rb').read()
        self.mu.mem_write(0x20000, self.prog); self.mu.mem_write(LINK_AT, bytes(0x40000)); self.mu.mem_write(LINK_AT, code)
        self.cleaned, self.sounds, self.builds = [], [], []; self.tick = 1000; self.eshut = 0
        self._ret(self.c['clean'], lambda mu: self.cleaned.append((mu.reg_read(UC_ARM_REG_R0), mu.reg_read(UC_ARM_REG_R1))))
        self._ret(TICKS, lambda mu: mu.reg_write(UC_ARM_REG_R0, self.tick))
        self._ret(self.c['eshut'], lambda mu: mu.reg_write(UC_ARM_REG_R0, self.eshut))
        self._ret(self.c['sound'], lambda mu: self.sounds.append((mu.reg_read(UC_ARM_REG_R0), mu.reg_read(UC_ARM_REG_R1))))
        for k in ('build_a', 'build_b'):
            self._ret(self.c[k], lambda mu, k=k: (self.builds.append((k, [mu.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP)])),
                                                   mu.reg_write(UC_ARM_REG_R0, 0x5a5a)))
        self.w32(sym['stub_snd_at'], SND_AT); self.w32(sym['stub_snd_len'], 0xffffffff)
    def _ret(self, addr, fn):
        def h(mu, a, size, _): fn(mu); mu.reg_write(UC_ARM_REG_PC, mu.reg_read(UC_ARM_REG_LR))
        self.mu.hook_add(UC_HOOK_CODE, h, begin=addr, end=addr)
    def u32(self, a): return struct.unpack('<I', self.mu.mem_read(a, 4))[0]
    def w32(self, a, v): self.mu.mem_write(a, struct.pack('<I', v))
    def call(self, fn, *args):
        for r, v in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2), args): self.mu.reg_write(r, v)
        self.mu.reg_write(UC_ARM_REG_SP, STACK_TOP); self.mu.reg_write(UC_ARM_REG_LR, STOP | 1)
        try: self.mu.emu_start(fn | 1, STOP, count=200_000_000)
        except Exception: print('fault at pc %#x lr %#x' % (self.mu.reg_read(UC_ARM_REG_PC), self.mu.reg_read(UC_ARM_REG_LR))); raise
        r = self.mu.reg_read(UC_ARM_REG_R0); return r - (1 << 32) if r >= 1 << 31 else r
    def card(self, data):
        if data is None: self.w32(self.sym['stub_file_len'], 0xffffffff); return
        self.mu.mem_write(FILE_AT, data); self.w32(self.sym['stub_file_at'], FILE_AT); self.w32(self.sym['stub_file_len'], len(data))
    def boot(self, want=1): return self.call(self.sym['shutsnd_boot'], want)
    def snd(self, data):
        if data is None: self.w32(self.sym['stub_snd_len'], 0xffffffff); return
        self.mu.mem_write(SND_AT, data); self.w32(self.sym['stub_snd_len'], len(data))
    def snd_file(self):
        n = self.u32(self.sym['stub_snd_len']); return None if n == 0xffffffff else bytes(self.mu.mem_read(SND_AT, n))
    def stock_block(self): return self.prog[self.c['lo'] - 0x20000:self.c['hi'] - 0x20000]
    def stock_table(self): return self.prog[self.c['tab'] - 0x20000:self.c['tab'] - 0x20000 + 25 * 20]
    def state(self): return self.call(self.sym['shutsnd_state'])
    def text(self):
        a = self.call(self.sym['shutsnd_text']) & 0xffffffff; return bytes(self.mu.mem_read(a, 64)).split(b'\0')[0].decode()
    def v(self, name): return self.u32(self.sym[name])
    def set(self, name, val): self.w32(self.sym[name], val)
    def torn(self, tab, start):
        """replay the pokes since `start` over `tab`; rows 11..22 that ever point outside the block"""
        t = bytearray(tab); lo, hi, base = self.c['lo'], self.c['hi'], self.c['tab']; bad = []
        for i in range(start, min(self.v('stub_pokes'), 512)):
            a = self.u32(self.sym['stub_poke_log'] + 8 * i); v = self.u32(self.sym['stub_poke_log'] + 8 * i + 4)
            if base <= a < base + len(t): t[a - base:a - base + 4] = struct.pack('<I', v)
            for r in range(11, 23):
                pcm, n = struct.unpack_from('<II', t, r * 20 + 4)
                if not (lo <= pcm and pcm + n <= hi): bad.append((i, r, hex(pcm), n))
        return bad
    def w8(self, a, v): self.mu.mem_write(a, bytes([v]))
    def bl_target(self, site):
        h1, h2 = struct.unpack('<HH', self.mu.mem_read(site, 4))
        s = (h1 >> 10) & 1; j1 = (h2 >> 13) & 1; j2 = (h2 >> 11) & 1; i1 = 1 - (j1 ^ s); i2 = 1 - (j2 ^ s)
        off = (s << 24) | (i1 << 23) | (i2 << 22) | ((h1 & 0x3ff) << 12) | ((h2 & 0x7ff) << 1)
        return site + 4 + (off - (1 << 25) if s else off) if (h1 & 0xf800) == 0xf000 and (h2 & 0xd000) == 0xd000 else None
    def shoot(self, site):
        regs = (0x11111111, 0x22222222, 0x33333333, 0x44444444)
        for r, v in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), regs): self.mu.reg_write(r, v)
        self.mu.reg_write(UC_ARM_REG_SP, STACK_TOP - 0x40); self.mu.reg_write(UC_ARM_REG_LR, 0xdead0001)
        n = len(self.builds); self.mu.emu_start(site | 1, site + 4, count=100000)
        got = self.builds[n:]; return got, regs, self.mu.reg_read(UC_ARM_REG_R0), self.mu.reg_read(UC_ARM_REG_LR)
    def tick_task(self, want=1, mech=1): self.call(self.sym['shutsnd_tick'], want, mech)
    def row(self, i): t = self.c['tab'] + i * 20; return self.u32(t), self.u32(t + 4), self.u32(t + 8)
    def lookup(self, i):
        self.w32(STACK_TOP + 0x100, 0xdead); self.w32(STACK_TOP + 0x104, 0xdead)
        self.call(self.c['look'], i, STACK_TOP + 0x100, STACK_TOP + 0x104); return self.u32(STACK_TOP + 0x100), self.u32(STACK_TOP + 0x104)
    def block(self): return bytes(self.mu.mem_read(self.c['lo'], self.c['hi'] - self.c['lo']))
    def table(self): return bytes(self.mu.mem_read(self.c['tab'], 25 * 20))
    def restore_stock_table(self): self.mu.mem_write(self.c['tab'], self.prog[self.c['tab'] - 0x20000:self.c['tab'] - 0x20000 + 25 * 20])

def run(fw):
    code, sym = build(fw); c = FW[fw]; lo, hi = c['lo'], c['hi']
    stock_rows = {i: Cam(fw, code, sym).row(i) for i in [20]}
    check(f'v1.{fw}: stock table row 20 is the E-shutter sample {stock_rows[20][1]:#x}', stock_rows[20] == (20, lo, 11520))

    rate, ch, bits, secs = 44100, 2, 24, 0.75
    t = np.arange(int(rate * secs)) / rate
    left = 0.6 * np.sin(2 * np.pi * (300 + 2500 * t) * t) * np.exp(-3 * t)
    right = 0.3 * np.sign(np.sin(2 * np.pi * 37 * t)) * np.exp(-6 * t)
    data, raw = wav(rate, ch, bits, np.stack([left, right], axis=1))
    cap = ((hi - lo - 16) & ~63) // 2
    want, mono = model(raw, rate, ch, bits, cap)

    cam = Cam(fw, code, sym); cam.card(data); before = cam.block(); tb = cam.table()
    check(f'v1.{fw} B1: the block in the program image is the stock sound shutsnd.c knows (FNV-1a {fnv(before):#x})', fnv(before) == 0x63b70246)
    rc = cam.boot()
    check(f'v1.{fw} B1: first start, stock block, no NOVASND.BIN: waits (rc {rc}), table and block untouched',
          rc == RC['PENDING'] and cam.table() == tb and cam.block() == before and cam.text() == 'Saving camera sound')
    cam.tick_task(); cam.tick_task()
    check(f'v1.{fw} B1: no card write while writes are not allowed', cam.v('stub_writes') == 0 and cam.state() == RC['PENDING'])
    cam.set('stub_may_write', 1); cam.tick_task()
    check(f'v1.{fw} B1: write allowed -> one write, NOVASND.BIN = the stock block byte for byte, then loaded (state {cam.state()})',
          cam.v('stub_writes') == 1 and cam.v('stub_write_bad_path') == 0 and cam.snd_file() == before and cam.state() == RC['LOADED'])
    rc = cam.state()
    check(f'v1.{fw} S1: SHUTTER.WAV loaded after the copy (rc {rc}, text {cam.text()!r})', rc == RC['LOADED'] and cam.text() == 'SHUTTER.WAV')
    nbytes = (len(want) * 2 + 63) & ~63
    for i in range(11, 23):
        a, n = cam.lookup(i); exp = min(nbytes, STOCK_LEN[i]) if i <= 13 else nbytes
        check(f'v1.{fw} S1: firmware lookup id {i} -> {a:#x} {n} B (want {lo:#x} {exp} B)', (a, n) == (lo, exp))
    others = [i for i in range(25) if not 11 <= i <= 22]
    stock = Cam(fw, code, sym)
    check(f'v1.{fw} S1: the 13 other sounds keep their table rows', all(cam.row(i) == stock.row(i) for i in others))
    got = np.frombuffer(cam.block()[:len(want) * 2], '<i2')
    check(f'v1.{fw} S1: block = integer model, {len(want)} samples ({len(want) / 48000:.3f} s at 48 kHz, input {secs} s)', np.array_equal(got, want))
    ref = np.interp(np.arange(len(want)) * rate / 48000, np.arange(len(mono)), mono.astype(float))
    err = np.abs(got.astype(float) - ref).max()
    check(f'v1.{fw} S1: block within 2 LSB of a float resample of the downmix (max {err:.2f})', err <= 2)
    pad = cam.block()[len(want) * 2:nbytes]
    check(f'v1.{fw} S1: DMA length padded to 64 B with silence', nbytes % 64 == 0 and pad == b'\0' * len(pad))
    check(f'v1.{fw} S1: D-cache cleaned over the whole block', (lo, hi - lo) in cam.cleaned)
    check(f'v1.{fw} S1: nothing outside the block and the table rows changed',
          cam.block()[nbytes:-16] == before[nbytes:-16])
    import wave
    with wave.open(f'{OUT}/block_v1{fw}.wav', 'wb') as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(48000); w.writeframes(got.tobytes())

    stock_snd = cam.snd_file()
    cam.restore_stock_table(); cam.card(None); cam.snd(None)
    rc = cam.boot()
    check(f'v1.{fw} S2: restart without SHUTTER.WAV keeps the sound (rc {rc})', rc == RC['KEPT'] and cam.lookup(20) == (lo, nbytes))
    rc = cam.boot()
    check(f'v1.{fw} S2: a second start with the table already ours is accepted (rc {rc})', rc == RC['KEPT'] and cam.lookup(22) == (lo, nbytes))
    cam.restore_stock_table(); cam.snd(stock_snd); rc = cam.boot()
    check(f'v1.{fw} S2b: SHUTTER.WAV removed but NOVASND.BIN there -> the camera sound comes back (rc {rc})',
          rc == RC['NONE'] and cam.table() == cam.stock_table() and cam.block() == cam.stock_block())

    backup(fw, code, sym, data, stock_snd)

    cam = Cam(fw, code, sym); cam.card(data); cam.snd(stock_snd); cam.w32(c['tab'] + 17 * 20 + 8, 7000); tb, bb = cam.table(), cam.block()
    rc = cam.boot()
    check(f'v1.{fw} S3: an unexpected table row is refused, nothing written (rc {rc})', rc == RC['E_TABLE'] and cam.table() == tb and cam.block() == bb)

    cam = Cam(fw, code, sym); fdata, _ = wav(48000, 1, 32, np.stack([left[:4800]], axis=1), tag=3); cam.card(fdata); cam.snd(stock_snd)
    tb, bb = cam.table(), cam.block(); rc = cam.boot()
    check(f'v1.{fw} S4: a float WAV is refused, table and block untouched (rc {rc})', rc == RC['E_FORMAT'] and cam.table() == tb and cam.block() == bb)

    cam = Cam(fw, code, sym); fmt = struct.pack('<HHIIHHHHI', 0xfffe, 1, 48000, 192000, 4, 32, 22, 32, 4) + struct.pack('<H', 3) + bytes(14)
    raw = np.round(left[:4800] * 0.5).astype('<f4').tobytes()
    body = b'WAVE' + chunk(b'fmt ', fmt) + chunk(b'data', raw); cam.card(b'RIFF' + struct.pack('<I', len(body)) + body); cam.snd(stock_snd)
    tb, bb = cam.table(), cam.block(); rc = cam.boot()
    check(f'v1.{fw} S4b: an extensible WAV with a float subformat is refused (rc {rc})', rc == RC['E_FORMAT'] and cam.table() == tb and cam.block() == bb)

    cam = Cam(fw, code, sym); fmt = struct.pack('<HHIIHHHHI', 0xfffe, 2, 32000, 128000, 4, 16, 22, 16, 3) + struct.pack('<H', 1) + bytes(14)
    pcm16 = (np.stack([left[:3200], right[:3200]], axis=1) * 32767).astype('<i2').tobytes()
    body = b'WAVE' + chunk(b'fmt ', fmt) + chunk(b'data', pcm16); cam.card(b'RIFF' + struct.pack('<I', len(body)) + body); cam.snd(stock_snd)
    rc = cam.boot(); w2, _ = model(pcm16, 32000, 2, 16, ((hi - lo - 16) & ~63) // 2)
    check(f'v1.{fw} S4c: an extensible 32 kHz stereo PCM WAV loads (rc {rc}, {len(w2)} samples)', rc == RC['LOADED'] and np.array_equal(np.frombuffer(cam.block()[:len(w2) * 2], '<i2'), w2))

    cam = Cam(fw, code, sym); cam.card(None); tb = cam.table(); rc = cam.boot()
    check(f'v1.{fw} S5: no SHUTTER.WAV on a fresh camera: nothing happens (rc {rc})', rc == RC['NONE'] and cam.table() == tb)
    check(f'v1.{fw} B12: no custom sound -> the shot hooks stay out', cam.bl_target(c['site_a']) == c['build_a'] and cam.bl_target(c['site_b']) == c['build_b'])
    check(f'v1.{fw} B13: status text {cam.text()!r}', cam.text() == 'No SHUTTER.WAV')
    return stock_snd

def fnv(b):
    h = 0x811c9dc5
    for x in b: h = ((h ^ x) * 0x01000193) & 0xffffffff
    return h

def backup(fw, code, sym, data, stock_snd):
    c = FW[fw]; lo = c['lo']
    def loaded():
        cam = Cam(fw, code, sym); cam.card(data); cam.snd(stock_snd); rc = cam.boot()
        assert rc == RC['LOADED'], rc
        return cam
    cam = loaded(); custom = cam.block(); custom_tab = cam.table(); cam.cleaned.clear()
    p0 = cam.v('stub_pokes'); cam.tick_task(0); torn = cam.torn(custom_tab, p0)
    check(f'v1.{fw} R1: switching off, every intermediate row stays inside the block ({cam.v("stub_pokes") - p0} pokes, bad {torn[:3]})', not torn and cam.v('stub_pokes') > p0)
    check(f'v1.{fw} B2: switched off -> table and block are stock byte for byte, D-cache cleaned (state {cam.state()}, {cam.text()!r})',
          cam.state() == RC['OFF'] and cam.table() == cam.stock_table() and cam.block() == cam.stock_block()
          and (lo, c['hi'] - lo) in cam.cleaned and cam.text() == 'Camera sound')
    cam.w32(UI_APP, 1); cam.w8(ST_S + 0x33f, 2); cam.tick = 5000; cam.shoot(c['site_a']); cam.tick_task(0, 3)
    check(f'v1.{fw} B2: off -> a mechanical shot plays nothing, even with High chosen', cam.sounds == [])
    p0 = cam.v('stub_pokes'); tb = cam.table(); cam.tick_task(1); torn = cam.torn(tb, p0)
    check(f'v1.{fw} R2: switching on, every intermediate row stays inside the block (bad {torn[:3]})', not torn and cam.v('stub_pokes') > p0)
    check(f'v1.{fw} B3: on again -> the same block and table as the first load (state {cam.state()})',
          cam.state() == RC['LOADED'] and cam.block() == custom and cam.table() == custom_tab)

    cam = loaded(); cam.snd(None); cam.tick_task(0)
    check(f'v1.{fw} B4: off without NOVASND.BIN -> custom sound kept, block untouched (state {cam.state()}, {cam.text()!r})',
          cam.state() == RC['KEPT'] and cam.block() == custom and cam.table() == custom_tab and cam.text() == 'Until the battery is out')
    cam.w32(UI_APP, 1); cam.w8(ST_S + 0x33f, 2); cam.tick = 5000; cam.shoot(c['site_a']); cam.tick_task(0, 3)
    check(f'v1.{fw} B16: off but kept (no copy) -> a mechanical shot plays nothing ({cam.sounds})', cam.sounds == [])
    bad = bytearray(stock_snd); bad[len(bad) // 2] ^= 1
    cam = loaded(); cam.snd(bytes(bad)); cam.tick_task(0)
    check(f'v1.{fw} B5: a damaged NOVASND.BIN is refused before the block is touched (state {cam.state()})',
          cam.state() == RC['KEPT'] and cam.block() == custom and cam.table() == custom_tab)
    cam = Cam(fw, code, sym); cam.card(data); cam.snd(stock_snd); cam.set('stub_snd_cut', 3); cam.boot(); cam.tick_task(0)
    a, n = cam.lookup(20)
    check(f'v1.{fw} B6: card gone halfway through the copy -> silence, 64 B of zeros (state {cam.state()}, lookup {a:#x} {n} B)',
          cam.state() == RC['SILENT'] and (a, n) == (lo, 64) and cam.block()[:64] == bytes(64) and cam.lookup(11) == (lo, 64))
    cam.card(None); cam.snd(None); cam.tick_task(1)
    check(f'v1.{fw} B6: switched on again with the card gone -> still 64 B of silence, not the half-restored block (state {cam.state()}, lookup {cam.lookup(20)})',
          cam.state() == RC['SILENT'] and cam.lookup(20) == (lo, 64))
    cam.restore_stock_table(); rc = cam.boot(0)
    check(f'v1.{fw} B6: restart with the switch off and no copy -> still silent (rc {rc}, lookup {cam.lookup(20)})', rc == RC['SILENT'] and cam.lookup(20) == (lo, 64))

    cam = Cam(fw, code, sym); cam.card(data); cam.set('stub_write_fail', 1); cam.set('stub_may_write', 1)
    rc = cam.boot(); cam.tick_task(); cam.tick_task(); cam.tick_task()
    check(f'v1.{fw} B7: the card write fails -> one attempt, SHUTTER.WAV still loads (boot {rc}, state {cam.state()}, writes {cam.v("stub_writes")})',
          rc == RC['PENDING'] and cam.state() == RC['LOADED'] and cam.v('stub_writes') == 1 and cam.block() == custom)
    cam.tick_task(0)
    check(f'v1.{fw} B7: off afterwards -> kept until the battery is out (state {cam.state()})', cam.state() == RC['KEPT'] and cam.block() == custom)

    cam = loaded(); cam.restore_stock_table(); p0 = cam.v('stub_pokes'); tb = cam.table(); rc = cam.boot(0); torn = cam.torn(tb, p0)
    check(f'v1.{fw} R3: off at start-up, every intermediate row stays inside the block (bad {torn[:3]})', not torn)
    check(f'v1.{fw} B8: start with the switch off after a power-switch restart -> stock from the copy (rc {rc})',
          rc == RC['OFF'] and cam.table() == cam.stock_table() and cam.block() == cam.stock_block())
    cam = Cam(fw, code, sym); cam.card(data); cam.snd(stock_snd); rc = cam.boot(0)
    check(f'v1.{fw} B9: off on a stock camera: nothing poked, written or opened (rc {rc}, pokes {cam.v("stub_pokes")}, wav opens {cam.v("stub_wav_opens")})',
          rc == RC['OFF'] and cam.v('stub_pokes') == 0 and cam.v('stub_writes') == 0 and cam.v('stub_wav_opens') == 0
          and cam.bl_target(c['site_a']) == c['build_a'])

    cam = loaded(); cam.restore_stock_table()
    fdata, _ = wav(48000, 1, 32, np.zeros((480, 1)), tag=3); cam.card(fdata); rc = cam.boot()
    check(f'v1.{fw} B10: a float SHUTTER.WAV over a custom block -> stock restored, E_FORMAT shown (rc {rc}, {cam.text()!r})',
          rc == RC['E_FORMAT'] and cam.table() == cam.stock_table() and cam.block() == cam.stock_block() and cam.text() == 'Needs a PCM WAV')

    cam = loaded(); cam.set('stub_fs_shut', 1); cam.tick_task(0); cam.tick_task(0)
    check(f'v1.{fw} B15: switch off while the file gate is shut -> nothing yet (state {cam.state()})', cam.state() == RC['LOADED'] and cam.table() == custom_tab)
    cam.set('stub_fs_shut', 0); cam.tick_task(0)
    check(f'v1.{fw} B15: gate open again -> switched off now (state {cam.state()})', cam.state() == RC['OFF'] and cam.table() == cam.stock_table())
    cam = Cam(fw, code, sym); cam.card(data); cam.snd(stock_snd); cam.set('stub_fs_shut', 1); rc = cam.boot(); cam.set('stub_fs_shut', 0); cam.tick_task()
    check(f'v1.{fw} B15: start-up while the gate is shut -> applied once it opens (boot {rc}, state {cam.state()})', rc == RC['NONE'] and cam.state() == RC['LOADED'])

    cam = loaded(); sites = {k: bytes(cam.mu.mem_read(c[k], 4)) for k in ('site_a', 'site_b')}
    stock_sites = {k: bytes(Cam(fw, code, sym).mu.mem_read(c[k], 4)) for k in ('site_a', 'site_b')}
    cam.restore_stock_table()
    for k, b in stock_sites.items(): cam.mu.mem_write(c[k], b)
    rc = cam.boot()
    check(f'v1.{fw} B14: warm restart -> custom rows and both hooks back (rc {rc})',
          rc == RC['LOADED'] and cam.table() == custom_tab and all(bytes(cam.mu.mem_read(c[k], 4)) == sites[k] for k in sites) and sites != stock_sites)

    cam = loaded(); cam.w32(UI_APP, 1); cam.w8(ST_S + 0x340, 1); t = [5000]
    def shot(vol, mech):
        cam.w8(ST_S + 0x33f, vol); t[0] += 1000; cam.tick = t[0]; n = len(cam.sounds); cam.shoot(c['site_a']); cam.tick_task(1, mech); return cam.sounds[n:]
    got = [shot(0, 0), shot(2, 0), shot(0, 2), shot(0, 3), shot(2, 2), shot(0, 1), shot(1, 1)]
    check(f'v1.{fw} B11: mechanical volume Off / Off / Low / High / Low over high / Camera off / Camera low: {got}',
          got == [[], [], [(1, 1)], [(1, 2)], [(1, 1)], [], [(1, 1)]])

def mech(fw, code, sym, data, stock_snd):
    c = FW[fw]
    cam = Cam(fw, code, sym); cam.card(data); cam.snd(stock_snd)
    orig = {k: bytes(cam.mu.mem_read(c[k], 4)) for k in ('site_a', 'site_b')}
    check(f'v1.{fw} M1: stock call sites branch to the builders', cam.bl_target(c['site_a']) == c['build_a'] and cam.bl_target(c['site_b']) == c['build_b'])
    check(f'v1.{fw} M1: SHUTTER.WAV loaded', cam.boot() == RC['LOADED'])
    rc = cam.call(sym['shutsnd_hook_shots'])
    check(f'v1.{fw} M1: hooks in (rc {rc}), sites now branch to the trampolines',
          rc == 0 and cam.bl_target(c['site_a']) == sym['shot_tramp_a'] & ~1 and cam.bl_target(c['site_b']) == sym['shot_tramp_b'] & ~1)
    cam.w32(UI_APP, 1); cam.w8(ST_S + 0x33f, 2); cam.w8(ST_S + 0x340, 1); cam.tick = 5000
    got, regs, r0, lr = cam.shoot(c['site_a'])
    check(f'v1.{fw} M2: builder A runs once with r0..r3 and sp unchanged, its result returns to the site',
          len(got) == 1 and got[0][0] == 'build_a' and tuple(got[0][1][:4]) == regs and got[0][1][4] == STACK_TOP - 0x40 and r0 == 0x5a5a)
    cam.tick_task()
    check(f'v1.{fw} M2: mechanical shot -> one E-shutter sound with tone 1, volume high {cam.sounds}', cam.sounds == [(1, 2)])
    cam.tick_task()
    check(f'v1.{fw} M2: nothing more on the next task loop', cam.sounds == [(1, 2)])
    cam.tick = 5040; cam.shoot(c['site_b']); cam.tick_task()
    check(f'v1.{fw} M3: builder B for the same shot (40 ms later) adds no second sound', cam.sounds == [(1, 2)])
    cam.tick = 5200; got, _, _, _ = cam.shoot(c['site_b']); cam.tick_task()
    check(f'v1.{fw} M3: next shot through builder B (burst frame) -> sound', len(got) == 1 and got[0][0] == 'build_b' and cam.sounds == [(1, 2), (1, 2)])
    n = len(cam.sounds)
    cam.eshut = 1; cam.tick = 6000; cam.shoot(c['site_a']); cam.tick_task(); cam.eshut = 0
    check(f'v1.{fw} M4: electronic shutter active -> no extra sound (the firmware plays its own)', len(cam.sounds) == n)
    cam.w8(ST_S2 + 0x3d1, 1); cam.tick = 7000; cam.shoot(c['site_a']); cam.tick_task(); cam.w8(ST_S2 + 0x3d1, 0)
    check(f'v1.{fw} M5: recording a movie -> no sound', len(cam.sounds) == n)
    cam.w32(UI_APP, 2); cam.tick = 8000; got, _, _, _ = cam.shoot(c['site_a']); cam.tick_task(); cam.w32(UI_APP, 1)
    check(f'v1.{fw} M6: outside the shooting screen (playback RAW processing) -> builder runs, no sound', len(got) == 1 and len(cam.sounds) == n)
    cam.w8(ST_S + 0x33f, 0); cam.tick = 9000; cam.shoot(c['site_a']); cam.tick_task()
    check(f'v1.{fw} M7: E-Shutter Vol off -> no sound', len(cam.sounds) == n)
    cam.w8(ST_S + 0x33f, 1); cam.w8(ST_S + 0x340, 2); cam.tick = 10000; cam.shoot(c['site_a']); cam.tick_task()
    check(f'v1.{fw} M7: E-Shutter Vol low, tone 3 -> sound (2, 1)', cam.sounds[n:] == [(2, 1)])
    rc = cam.call(sym['shutsnd_hook_shots'])
    check(f'v1.{fw} M7: hooking again keeps the trampolines (rc {rc})', rc == 0 and cam.bl_target(c['site_a']) == sym['shot_tramp_a'] & ~1)
    cam = Cam(fw, code, sym); cam.card(data); cam.snd(stock_snd); cam.mu.mem_write(c['site_b'], b'\x00\xbf\x00\xbf'); boot = cam.boot()
    rc = cam.call(sym['shutsnd_hook_shots'])
    check(f'v1.{fw} M8: a changed call site is refused, the other site is left stock (boot {boot}, state {cam.state()}, rc {rc}, {cam.text()!r})',
          boot == RC['LOADED'] and cam.state() == RC['E_HOOK'] and rc == RC['E_HOOK'] and bytes(cam.mu.mem_read(c['site_a'], 4)) == orig['site_a']
          and cam.text() == 'Hook not as expected')

def far(fw, data, stock_snd):
    global LINK_AT
    keep = LINK_AT; LINK_AT = 0x6000000; code, sym = build(fw)
    c = FW[fw]; cam = Cam(fw, code, sym); LINK_AT = keep; cam.card(data); cam.snd(stock_snd); cam.boot()
    before = {k: bytes(cam.mu.mem_read(c[k], 4)) for k in ('site_a', 'site_b')}
    rc = cam.call(sym['shutsnd_hook_shots'])
    check(f'v1.{fw} M9: trampolines out of BL reach are refused, sites untouched (rc {rc})',
          rc == RC['E_HOOK'] and all(bytes(cam.mu.mem_read(c[k], 4)) == before[k] for k in before))

for fw in (12, 13):
    stock_snd = run(fw)
    code, sym = build(fw)
    rate = 44100; t = np.arange(4410) / rate
    tiny = wav(rate, 1, 16, np.stack([0.5 * np.sin(2 * np.pi * 800 * t)], axis=1))[0]
    mech(fw, code, sym, tiny, stock_snd); far(fw, tiny, stock_snd)
open(OUT + '/report.txt', 'w').write('\n'.join(report) + '\n')
print('ALL PASS' if ok else 'FAILED'); sys.exit(0 if ok else 1)
