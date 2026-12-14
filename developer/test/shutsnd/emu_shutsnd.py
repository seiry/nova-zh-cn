#!/usr/bin/env python3
"""SHUTTER.WAV end to end in the emulator, on the real v1.2 and v1.3 program images.

  S1 a 44.1 kHz stereo 24-bit WAV with a LIST chunk (odd size) before fmt and data: shutsnd_boot loads it; the firmware's
     own sample lookup (0x339126 / v1.3 0x339206) returns the new block for every E-shutter id, burst ids capped at their
     stock length; the block holds the mono 48 kHz signal (bit-exact against an integer model, close to a float resample).
  S2 power-switch restart: the journal put the table back to stock, the card no longer has SHUTTER.WAV: the sound is kept.
  S3 a table entry that is neither stock nor ours: refused, nothing written.
  S4 a 32-bit float WAV: refused, table and block untouched.
Artifacts: out/test/shutsnd/block_v1x.wav (what the camera would play) and report.txt.
usage (from developer/): GX80_ROOT=... $PY test/shutsnd/emu_shutsnd.py"""
import os, sys, struct, subprocess, tempfile
import numpy as np
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL, UC_HOOK_CODE
from unicorn.arm_const import UC_CPU_ARM_CORTEX_A15, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2

HERE = os.path.dirname(os.path.abspath(__file__)); MOD = os.path.abspath(HERE + '/../..')
G = os.environ.get('GX80_ROOT', MOD + '/..'); OUT = MOD + '/out/test/shutsnd'; os.makedirs(OUT, exist_ok=True)
CF = ['--target=armv7a-none-eabi', '-mthumb', '-mcpu=cortex-a7', '-mfloat-abi=soft', '-O3', '-ffreestanding', '-fno-builtin', '-nostdlib',
      '-fno-pic', '-mno-unaligned-access', '-ffunction-sections', '-fdata-sections', '-Wall', '-Werror']
LINK_AT, FILE_AT, STACK_TOP, STOP = 0x6000000, 0x6400000, 0x7f00000, 0x7ff0000
FW = {12: dict(src=MOD + '/src', sdk=MOD + '/sdk', img='decrypted_v12', tab=0x513240, lo=0x47ec00, hi=0x49ad40, look=0x339126, clean=0x43413c),
      13: dict(src=MOD + '/out/v13/tree/src', sdk=MOD + '/out/v13/tree/sdk13', img='decrypted_v13', tab=0x513340, lo=0x47ed00, hi=0x49ae40,
               look=0x339206, clean=0x43423c)}
STOCK_LEN = {11: 9600, 12: 9600, 13: 9600, 14: 3840, 15: 4608, 16: 8640, 17: 7104, 18: 7040, 19: 11776, 20: 11520, 21: 11520, 22: 20160}
RC = {'NONE': 0, 'LOADED': 1, 'KEPT': 2, 'E_TABLE': -1, 'E_FORMAT': -2}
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
    subprocess.run(['ld.lld', '-T', ld, '--gc-sections', '-e', 'shutsnd_boot', '-u', 'stub_file_at', *objs, '-o', t + '/t.elf'], check=True)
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
        self.mu.mem_write(0x20000, self.prog); self.mu.mem_write(LINK_AT, code)
        self.mu.hook_add(UC_HOOK_CODE, self._clean, begin=self.c['clean'], end=self.c['clean'])
        self.cleaned = []
    def _clean(self, mu, addr, size, _):
        self.cleaned.append((mu.reg_read(UC_ARM_REG_R0), mu.reg_read(UC_ARM_REG_R1)))
        mu.reg_write(UC_ARM_REG_PC, mu.reg_read(UC_ARM_REG_LR))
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
    def boot(self): return self.call(self.sym['shutsnd_boot'])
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

    cam = Cam(fw, code, sym); cam.card(data); before = cam.block()
    rc = cam.boot()
    check(f'v1.{fw} S1: shutsnd_boot loads SHUTTER.WAV (rc {rc})', rc == RC['LOADED'])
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

    cam.restore_stock_table(); cam.card(None)
    rc = cam.boot()
    check(f'v1.{fw} S2: restart without SHUTTER.WAV keeps the sound (rc {rc})', rc == RC['KEPT'] and cam.lookup(20) == (lo, nbytes))
    rc = cam.boot()
    check(f'v1.{fw} S2: a second start with the table already ours is accepted (rc {rc})', rc == RC['KEPT'] and cam.lookup(22) == (lo, nbytes))

    cam = Cam(fw, code, sym); cam.card(data); cam.w32(c['tab'] + 17 * 20 + 8, 7000); tb, bb = cam.table(), cam.block()
    rc = cam.boot()
    check(f'v1.{fw} S3: an unexpected table row is refused, nothing written (rc {rc})', rc == RC['E_TABLE'] and cam.table() == tb and cam.block() == bb)

    cam = Cam(fw, code, sym); fdata, _ = wav(48000, 1, 32, np.stack([left[:4800]], axis=1), tag=3); cam.card(fdata)
    tb, bb = cam.table(), cam.block(); rc = cam.boot()
    check(f'v1.{fw} S4: a float WAV is refused, table and block untouched (rc {rc})', rc == RC['E_FORMAT'] and cam.table() == tb and cam.block() == bb)

    cam = Cam(fw, code, sym); fmt = struct.pack('<HHIIHHHHI', 0xfffe, 1, 48000, 192000, 4, 32, 22, 32, 4) + struct.pack('<H', 3) + bytes(14)
    raw = np.round(left[:4800] * 0.5).astype('<f4').tobytes()
    body = b'WAVE' + chunk(b'fmt ', fmt) + chunk(b'data', raw); cam.card(b'RIFF' + struct.pack('<I', len(body)) + body)
    tb, bb = cam.table(), cam.block(); rc = cam.boot()
    check(f'v1.{fw} S4b: an extensible WAV with a float subformat is refused (rc {rc})', rc == RC['E_FORMAT'] and cam.table() == tb and cam.block() == bb)

    cam = Cam(fw, code, sym); fmt = struct.pack('<HHIIHHHHI', 0xfffe, 2, 32000, 128000, 4, 16, 22, 16, 3) + struct.pack('<H', 1) + bytes(14)
    pcm16 = (np.stack([left[:3200], right[:3200]], axis=1) * 32767).astype('<i2').tobytes()
    body = b'WAVE' + chunk(b'fmt ', fmt) + chunk(b'data', pcm16); cam.card(b'RIFF' + struct.pack('<I', len(body)) + body)
    rc = cam.boot(); w2, _ = model(pcm16, 32000, 2, 16, ((hi - lo - 16) & ~63) // 2)
    check(f'v1.{fw} S4c: an extensible 32 kHz stereo PCM WAV loads (rc {rc}, {len(w2)} samples)', rc == RC['LOADED'] and np.array_equal(np.frombuffer(cam.block()[:len(w2) * 2], '<i2'), w2))

    cam = Cam(fw, code, sym); cam.card(None); tb = cam.table(); rc = cam.boot()
    check(f'v1.{fw} S5: no SHUTTER.WAV on a fresh camera: nothing happens (rc {rc})', rc == RC['NONE'] and cam.table() == tb)

for fw in (12, 13): run(fw)
open(OUT + '/report.txt', 'w').write('\n'.join(report) + '\n')
print('ALL PASS' if ok else 'FAILED'); sys.exit(0 if ok else 1)
