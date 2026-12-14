/* a:\SHUTTER.WAV replaces the electronic-shutter sound: the beep player (0x2d31b6) DMAs 48 kHz s16 mono samples that
 * the sound table (25 x {id, pcm, bytes, vol *, flag}) points at; ids 11..22 own one contiguous sample block. */
#include "plat.h"
#include "gx80.h"
#include "gx80_state.h"
#include "shutsnd.h"

#define SND_TAB     0x00513240u
#define SND_ROW     20u
#define BLOCK_LO    0x0047ec00u
#define BLOCK_HI    0x0049ad40u
#define DMA_ALIGN   64u
#define RATE_OUT    48000u
#define W_BITS      14
#define FMT_PCM     1u
#define FMT_EXTENSIBLE 0xfffeu
#define FMT_EXT_BYTES  26u
#define TAIL_MAGIC  0x4e534853u
#define TAIL_BYTES  16u
#define BLOCK_BYTES (BLOCK_HI - BLOCK_LO)
#define BLOCK_CAP   ((BLOCK_BYTES - TAIL_BYTES) & ~(DMA_ALIGN - 1u))
#define STOCK_FNV   0x63b70246u   /* FNV-1a of the block in the v1.2 and v1.3 program images (identical) */
#define FNV_BASIS   0x811c9dc5u
#define FNV_PRIME   0x01000193u
#define FIRST_ID    11u
#define N_IDS       12u
#define BURST_LAST  13u

#define SITE_SHOT_A     0x00111c82u   /* bl to the still development-request builder A, once per pending shot */
#define SITE_SHOT_B     0x0024a624u   /* bl to builder B */
#define FN_BUILD_A      0x001263dau
#define FN_BUILD_B      0x00249e88u
#define FN_ESHUT_ACTIVE 0x002b2260u
#define FN_ESHUT_SOUND  0x002bff28u
#define SET_ESHUT_VOL   0x33fu
#define SET_ESHUT_TONE  0x340u
#define VOL_LOW         1u
#define VOL_HIGH        2u
#define UI_APP_SHOOTING 1
#define SHOT_GAP_MS     100u

static const u32 stock_pcm[N_IDS] = { 0x004843c0u, 0x0048c3c0u, 0x004987c0u, 0x004834c0u, 0x0048b1c0u, 0x00496600u,
                                      0x00481900u, 0x00489640u, 0x00493800u, 0x0047ec00u, 0x00486940u, 0x0048e940u };
static const u32 stock_len[N_IDS] = { 9600, 9600, 9600, 3840, 4608, 8640, 7104, 7040, 11776, 11520, 11520, 20160 };

static const char WAV_PATH[] = "a:\\SHUTTER.WAV", SND_PATH[] = "a:\\NOVASND.BIN";

static u32 row(u32 id) { return SND_TAB + id * SND_ROW; }

static int table_ours_or_stock(void)
{
    for (u32 i = 0; i < N_IDS; i++) {
        u32 r = row(FIRST_ID + i), pcm = p_peek32(r + 4);
        if (p_peek32(r) != FIRST_ID + i) return 0;
        if (pcm == BLOCK_LO) continue;
        if (pcm != stock_pcm[i] || p_peek32(r + 8) != stock_len[i]) return 0;
    }
    return 1;
}

static void table_point(u32 bytes)
{
    for (u32 i = 0; i < N_IDS; i++) {
        u32 id = FIRST_ID + i, len = bytes;
        if (id <= BURST_LAST && len > stock_len[i]) len = stock_len[i];
        p_poke32(row(id) + 4, BLOCK_LO);
        p_poke32(row(id) + 8, len);
    }
}

static u32 tail_word(u32 k) { return BLOCK_HI - TAIL_BYTES + 4 * k; }

static u32 tail_read(void)
{
    u32 n = p_peek32(tail_word(1));
    if (p_peek32(tail_word(0)) != TAIL_MAGIC || p_peek32(tail_word(2)) != ~n || p_peek32(tail_word(3)) != (n ^ TAIL_MAGIC)) return 0;
    return n && n <= BLOCK_CAP && !(n % DMA_ALIGN) ? n : 0;
}

static void tail_write(u32 n)
{
    volatile u32 *t = (volatile u32 *)tail_word(0);
    t[0] = TAIL_MAGIC; t[1] = n; t[2] = ~n; t[3] = n ^ TAIL_MAGIC;
}

typedef struct { u16 tag, ch; u32 rate; u16 align, bits; } wav_fmt;
typedef struct { i16 *out; u32 n, cap; u32 rate_in, acc; i32 s0, s1; u32 seen; } resampler;

static u32 rd16(const u8 *p) { return (u32)p[0] | (u32)p[1] << 8; }
static u32 rd32(const u8 *p) { return rd16(p) | rd16(p + 2) << 16; }

static int fread_all(u8 *dst, u32 len) { return p_fread(dst, len) == (int)len ? 0 : -1; }

static int skip(u32 len, u8 *buf, u32 buf_len)
{
    while (len) { u32 k = len < buf_len ? len : buf_len; if (fread_all(buf, k)) return -1; len -= k; }
    return 0;
}

static i32 sample_at(const u8 *p, u32 bits)
{
    switch (bits) {
    case 8:  return ((i32)p[0] - 128) << 8;
    case 16: return (i16)rd16(p);
    case 24: return (i16)rd16(p + 1);
    default: return (i16)rd16(p + 2);
    }
}

static void rs_push(resampler *r, i32 x)
{
    r->s0 = r->s1; r->s1 = x;
    if (r->seen++ == 0) return;
    while (r->acc < RATE_OUT && r->n < r->cap) {
        i32 w = (i32)((r->acc << W_BITS) / RATE_OUT);
        r->out[r->n++] = (i16)(r->s0 + (((r->s1 - r->s0) * w) >> W_BITS));
        r->acc += r->rate_in;
    }
    r->acc -= RATE_OUT;
}

static int fmt_ok(const wav_fmt *f)
{
    int pcm = f->tag == FMT_PCM;
    int bits = f->bits == 8 || f->bits == 16 || f->bits == 24 || f->bits == 32;
    return pcm && bits && f->ch >= 1 && f->ch <= 8 && f->align == f->ch * f->bits / 8 && f->rate >= 8000 && f->rate <= 96000;
}

static int wav_to_block(u8 *buf, u32 buf_len, u32 *out_bytes)
{
    u8 h[FMT_EXT_BYTES]; wav_fmt f = {0}; int have_fmt = 0;
    if (fread_all(h, 12) || rd32(h) != 0x46464952u || rd32(h + 8) != 0x45564157u) return SHUTSND_E_FORMAT;
    for (;;) {
        if (fread_all(h, 8)) return SHUTSND_E_FORMAT;
        u32 id = rd32(h), len = rd32(h + 4), pad = len & 1;
        if (id == 0x20746d66u) {
            u32 head = len >= FMT_EXT_BYTES ? FMT_EXT_BYTES : 16;
            if (len < 16 || fread_all(h, head)) return SHUTSND_E_FORMAT;
            f.tag = (u16)rd16(h); f.ch = (u16)rd16(h + 2); f.rate = rd32(h + 4); f.align = (u16)rd16(h + 12); f.bits = (u16)rd16(h + 14);
            if (f.tag == FMT_EXTENSIBLE) f.tag = head == FMT_EXT_BYTES ? (u16)rd16(h + FMT_EXT_BYTES - 2) : 0;
            if (skip(len - head + pad, buf, buf_len)) return SHUTSND_E_FORMAT;
            have_fmt = 1;
            continue;
        }
        if (id != 0x61746164u) { if (skip(len + pad, buf, buf_len)) return SHUTSND_E_FORMAT; continue; }
        if (!have_fmt || !fmt_ok(&f)) return SHUTSND_E_FORMAT;
        resampler r = { (i16 *)BLOCK_LO, 0, BLOCK_CAP / 2, f.rate, 0, 0, 0, 0 };
        u32 bps = f.bits / 8, chunk = buf_len - buf_len % f.align, frames_left = len / f.align;
        while (frames_left && r.n < r.cap) {
            u32 want = frames_left * f.align < chunk ? frames_left * f.align : chunk;
            int got = p_fread(buf, want);
            if (got <= 0) break;
            u32 frames = (u32)got / f.align;
            for (u32 k = 0; k < frames; k++) {
                const u8 *fr = buf + k * f.align; i32 sum = 0;
                for (u32 c = 0; c < f.ch; c++) sum += sample_at(fr + c * bps, f.bits);
                rs_push(&r, sum / (i32)f.ch);
            }
            frames_left -= frames;
            if ((u32)got < want) break;
        }
        if (r.seen == 1 && r.n < r.cap) r.out[r.n++] = (i16)r.s1;
        if (!r.n) return SHUTSND_E_EMPTY;
        u32 bytes = (r.n * 2 + DMA_ALIGN - 1) & ~(DMA_ALIGN - 1);
        for (u32 b = r.n * 2; b < bytes; b += 2) *(volatile i16 *)(BLOCK_LO + b) = 0;
        *out_bytes = bytes;
        return SHUTSND_LOADED;
    }
}

static u32 fnv(const u8 *p, u32 n, u32 h)
{
    while (n--) h = (h ^ *p++) * FNV_PRIME;
    return h;
}

static int block_is_stock(void) { return fnv((const u8 *)BLOCK_LO, BLOCK_BYTES, FNV_BASIS) == STOCK_FNV; }

static void table_stock(void)
{
    for (u32 i = 0; i < N_IDS; i++) {
        p_poke32(row(FIRST_ID + i) + 8, stock_len[i]);
        p_poke32(row(FIRST_ID + i) + 4, stock_pcm[i]);
    }
}

/* 1 when a:\NOVASND.BIN is exactly the stock block; into_block also copies it there */
static int backup_read(int into_block)
{
    if (p_fopen(SND_PATH)) return 0;
    u32 len, at = 0, h = FNV_BASIS; u8 *buf = p_scratch(&len); int got;
    while (at < BLOCK_BYTES && (got = p_fread(buf, BLOCK_BYTES - at < len ? BLOCK_BYTES - at : len)) > 0) {
        h = fnv(buf, (u32)got, h);
        if (into_block) for (int i = 0; i < got; i++) ((volatile u8 *)BLOCK_LO)[at + i] = buf[i];
        at += (u32)got;
    }
    int extra = p_fread(buf, 1);
    p_fclose();
    return at == BLOCK_BYTES && extra <= 0 && h == STOCK_FNV;
}

static void backup_write(void)
{
    if (!block_is_stock()) return;
    dcache_clean((void *)BLOCK_LO, BLOCK_BYTES);
    p_file_write(SND_PATH, (const void *)BLOCK_LO, BLOCK_BYTES);
}

static void silence(void)
{
    for (u32 b = 0; b < DMA_ALIGN; b += 4) *(volatile u32 *)(BLOCK_LO + b) = 0;
    tail_write(DMA_ALIGN);
    dcache_clean((void *)BLOCK_LO, BLOCK_BYTES);
    table_point(DMA_ALIGN);
}

static int to_stock(u32 kept)
{
    if (!backup_read(0)) {
        if (!kept) return SHUTSND_OFF;
        table_point(kept);
        return kept == DMA_ALIGN ? SHUTSND_SILENT : SHUTSND_KEPT;
    }
    if (!backup_read(1) || !block_is_stock()) { silence(); return SHUTSND_SILENT; }
    dcache_clean((void *)BLOCK_LO, BLOCK_BYTES);
    table_stock();
    return SHUTSND_OFF;
}

static int load(void)
{
    if (p_fopen(WAV_PATH)) return SHUTSND_NONE;
    u32 buf_len; u8 *buf = p_scratch(&buf_len);
    u32 bytes = 0; int rc = wav_to_block(buf, buf_len, &bytes);
    p_fclose();
    if (rc != SHUTSND_LOADED) return rc;
    tail_write(bytes);
    dcache_clean((void *)BLOCK_LO, BLOCK_BYTES);
    table_point(bytes);
    return SHUTSND_LOADED;
}

static int apply(int want, int without_backup)
{
    if (!table_ours_or_stock()) return SHUTSND_E_TABLE;
    u32 kept = tail_read();
    int stock = !kept && block_is_stock(), rc = SHUTSND_NONE;
    if (want && !p_fopen(WAV_PATH)) {
        p_fclose();
        if (stock && !without_backup && !backup_read(0)) return SHUTSND_PENDING;
        rc = load();
        if (rc == SHUTSND_LOADED) return rc;
    }
    int now = stock ? SHUTSND_OFF : to_stock(kept);
    if (rc < 0) return rc;
    return want && now == SHUTSND_OFF ? SHUTSND_NONE : now;
}

static int state = SHUTSND_NONE, applied = -1, hook_tried, hook_bad;

/* Mechanical / EFC shots: the firmware plays the E-shutter sound only for the electronic shutter, so a hook on both
 * development-request builders counts the other shots and NOVA's task plays the same sound for them. */
const u32 shot_fn_a = FN_BUILD_A | 1u, shot_fn_b = FN_BUILD_B | 1u;
volatile u32 shot_seq, shot_last_tick;
static u32 shot_seen;
static int shot_sound_on;

void shot_note(void)
{
    u32 now = sys_ticks();
    if (!shot_sound_on || st_ui_app() != UI_APP_SHOOTING || st_recording()) return;
    if (shot_seq && now - shot_last_tick < SHOT_GAP_MS) return;
    if (p_call(FN_ESHUT_ACTIVE | 1u, 0, 0, 0, 0)) return;
    shot_last_tick = now;
    shot_seq++;
}

__asm__(
"  .text\n  .thumb\n  .syntax unified\n  .p2align 2\n"
"  .global shot_tramp_a\n  .type shot_tramp_a, %function\n  .thumb_func\n"
"shot_tramp_a:\n"
"  push {r0, r1, r2, r3, r4, lr}\n"
"  bl   shot_note\n"
"  pop  {r0, r1, r2, r3, r4, lr}\n"
"  ldr  ip, 1f\n"
"  ldr  ip, [ip]\n"
"  bx   ip\n"
"  .p2align 2\n"
"1: .word shot_fn_a\n"
"  .global shot_tramp_b\n  .type shot_tramp_b, %function\n  .thumb_func\n"
"shot_tramp_b:\n"
"  push {r0, r1, r2, r3, r4, lr}\n"
"  bl   shot_note\n"
"  pop  {r0, r1, r2, r3, r4, lr}\n"
"  ldr  ip, 2f\n"
"  ldr  ip, [ip]\n"
"  bx   ip\n"
"  .p2align 2\n"
"2: .word shot_fn_b\n"
);
void shot_tramp_a(void); void shot_tramp_b(void);

static void bl_enc(u32 from, u32 to, u8 *o)
{
    i32 off = (i32)((to & ~1u) - (from + 4));
    u32 s = ((u32)off >> 24) & 1, i1 = ((u32)off >> 23) & 1, i2 = ((u32)off >> 22) & 1;
    u32 j1 = (~(i1 ^ s)) & 1, j2 = (~(i2 ^ s)) & 1;
    u32 hi = 0xf000 | (s << 10) | (((u32)off >> 12) & 0x3ff);
    u32 lo = 0xd000 | (j1 << 13) | (j2 << 11) | (((u32)off >> 1) & 0x7ff);
    o[0] = (u8)hi; o[1] = (u8)(hi >> 8); o[2] = (u8)lo; o[3] = (u8)(lo >> 8);
}

static int bytes_are(u32 a, const u8 *b)
{
    return p_peek8(a) == b[0] && p_peek8(a + 1) == b[1] && p_peek8(a + 2) == b[2] && p_peek8(a + 3) == b[3];
}

#define BL_REACH 0x1000000

static int bl_ok(u32 site, u32 fn, u32 tramp)
{
    u8 orig[4], mine[4];
    i32 off = (i32)((tramp & ~1u) - (site + 4));
    if (off < -BL_REACH || off >= BL_REACH) return 0;
    bl_enc(site, fn, orig); bl_enc(site, tramp, mine);
    return bytes_are(site, orig) || bytes_are(site, mine);
}

static void patch_bl(u32 site, u32 fn, u32 tramp)
{
    u8 orig[4], mine[4];
    bl_enc(site, fn, orig); bl_enc(site, tramp, mine);
    if (bytes_are(site, orig)) p_code_patch(site, mine, 4);
}

int shutsnd_hook_shots(void)
{
    hook_tried = 1;
    hook_bad = !bl_ok(SITE_SHOT_A, FN_BUILD_A, (u32)shot_tramp_a) || !bl_ok(SITE_SHOT_B, FN_BUILD_B, (u32)shot_tramp_b);
    if (hook_bad) return SHUTSND_E_HOOK;
    shot_seen = shot_seq;
    shot_sound_on = 1;
    patch_bl(SITE_SHOT_A, FN_BUILD_A, (u32)shot_tramp_a);
    patch_bl(SITE_SHOT_B, FN_BUILD_B, (u32)shot_tramp_b);
    return 0;
}

static int custom(void) { return state == SHUTSND_LOADED || state == SHUTSND_KEPT; }

static int settle(int rc)
{
    state = rc;
    if (custom() && !hook_tried) shutsnd_hook_shots();
    return rc;
}

int shutsnd_boot(int want)
{
    applied = nova_fs_ok() ? want : -1;
    hook_tried = 0;
    return settle(apply(want, 0));
}

int shutsnd_state(void) { return custom() && hook_bad ? SHUTSND_E_HOOK : state; }

const char *shutsnd_text(void)
{
    static const char *const text[] = { "Hook not as expected", "No audio in the file", "Needs a PCM WAV", "Sound table changed",
                                        "No SHUTTER.WAV", "SHUTTER.WAV", "Until the battery is out", "Camera sound",
                                        "Saving camera sound", "Silent until battery out" };
    return text[shutsnd_state() - SHUTSND_E_HOOK];
}

static u32 mech_vol(int mech)
{
    u32 cam = p_peek8(ST_S + SET_ESHUT_VOL);
    if (mech == SHUTSND_MECH_CAMERA) return cam == VOL_LOW || cam == VOL_HIGH ? cam : 0;
    return mech == SHUTSND_MECH_LOW ? VOL_LOW : mech == SHUTSND_MECH_HIGH ? VOL_HIGH : 0;
}

void shutsnd_tick(int want, int mech)
{
    if (want != applied && nova_fs_ok()) { applied = want; settle(apply(want, 0)); }
    else if (state == SHUTSND_PENDING && shutsnd_may_write()) { backup_write(); settle(apply(want, 1)); }
    u32 seq = shot_seq, vol;
    if (seq == shot_seen) return;
    shot_seen = seq;
    if (want && custom() && (vol = mech_vol(mech))) p_call(FN_ESHUT_SOUND | 1u, p_peek8(ST_S + SET_ESHUT_TONE), vol, 0, 0);
}
