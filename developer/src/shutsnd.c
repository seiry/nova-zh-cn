/* a:\SHUTTER.WAV replaces the electronic-shutter sound: the beep player (0x2d31b6) DMAs 48 kHz s16 mono samples that
 * the sound table (25 x {id, pcm, bytes, vol *, flag}) points at; ids 11..22 own one contiguous sample block. */
#include "plat.h"
#include "gx80.h"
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
#define BLOCK_CAP   ((BLOCK_HI - BLOCK_LO - TAIL_BYTES) & ~(DMA_ALIGN - 1u))
#define FIRST_ID    11u
#define N_IDS       12u
#define BURST_LAST  13u

static const u32 stock_pcm[N_IDS] = { 0x004843c0u, 0x0048c3c0u, 0x004987c0u, 0x004834c0u, 0x0048b1c0u, 0x00496600u,
                                      0x00481900u, 0x00489640u, 0x00493800u, 0x0047ec00u, 0x00486940u, 0x0048e940u };
static const u32 stock_len[N_IDS] = { 9600, 9600, 9600, 3840, 4608, 8640, 7104, 7040, 11776, 11520, 11520, 20160 };

static const char WAV_PATH[] = "a:\\SHUTTER.WAV";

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

int shutsnd_boot(void)
{
    if (!table_ours_or_stock()) return SHUTSND_E_TABLE;
    if (p_fopen(WAV_PATH)) {
        u32 kept = tail_read();
        if (!kept) return SHUTSND_NONE;
        table_point(kept);
        return SHUTSND_KEPT;
    }
    u32 buf_len; u8 *buf = p_scratch(&buf_len);
    u32 bytes = 0; int rc = wav_to_block(buf, buf_len, &bytes);
    p_fclose();
    if (rc != SHUTSND_LOADED) return rc;
    tail_write(bytes);
    dcache_clean((void *)BLOCK_LO, BLOCK_HI - BLOCK_LO);
    table_point(bytes);
    return SHUTSND_LOADED;
}
