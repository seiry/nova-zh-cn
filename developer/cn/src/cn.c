/* cn.c -- the Chinese engine: strings in RAM, glyphs from the card, both cached.
 *
 * The camera has ~50 KiB of free RAM above NOVA's image (the same arena src/i18n.c uses; the exact figure comes out of
 * cn/build-cn.sh), and the Chinese glyph set is 900 KB, so glyphs cannot be resident. What is resident:
 *
 *   strtab   nstr x {u32 id, u16 offset}   sorted by FNV-1a of the English text, exactly like src/i18n.c
 *   pool     the UTF-8 translations, shared tails stored once (~18 KB)
 *   slot     256 probe entries {tag, gi, off, len, by, h, used}
 *   gblob    the RLE bytes the slots point at, packed; the glyphs drawn longest ago are evicted first
 *
 * Measuring text never touches the card: every character in the set is one em wide, so the advance is px*16 and a
 * missing glyph only matters when it is actually drawn. Inside menu_frame() a missing glyph is queued and the queue
 * is read in one pass per frame (cn_fetch_deferred); anywhere else it costs an open and two small reads.
 *
 * File format: cn/tools/mkzh.py. */
#include "cn.h"
#include "i18n.h"
#include "feat.h"
#include "natmenu.h"
#include "unhook.h"

#ifdef CN_HOST
#include <stdlib.h>
int  cn_io_open(const char *path); int cn_io_read(void *dst, u32 n); int cn_io_seek(u32 off); void cn_io_close(void);
#else
#define cn_io_open  p_fopen
#define cn_io_read  p_fread
#define cn_io_seek  p_fseek
#define cn_io_close p_fclose
#endif

#define CN_PATH "a:\\NOVAZH.BIN"
#define CN_NSLOT 256                     /* probe table; a screen's working set is ~80 glyphs, load ~0.3 */
#ifndef CN_PROBE
#define CN_PROBE 16                      /* linear probing: at ~40% load the average probe is 1.3 */
#endif
#define CN_HOTMAX 48                     /* glyphs prefilled per font at most (the hot prefix of the file) */

typedef struct { u8 id, px; u16 n; u32 idx, blob, blob_len; u16 hot; } cnf_t;
/* tg = tag << 16 | gi, tag = font id + 1 (0 = empty). The glyph index used to be 10 bits, which silently stopped
 * caching the moment the pack grew past 1024 characters: the top bit of gi spilled into the tag, probe() then saw a
 * different font and refetched the glyph on every frame. 16 bits costs 1 KiB of slot table and removes the cliff. */
typedef struct { u32 tg; u16 off, len; u8 by, h; u16 used; } cslot;   /* used: clk() at the last draw */
#define SLOT_TAG(e) ((e)->tg >> 16)
#define SLOT_GI(e)  ((e)->tg & 0xffff)
#define WANT 0xff                        /* by of a len-0 entry: drawn while deferred, cn_fetch_deferred() reads it */
#define BATCH_GAP 16384                  /* blob bytes read through rather than seeking past them */
#define TOMB 0xffffu                     /* an evicted entry: probing walks past it, insertion reuses it */
#define SLOT_LIVE(e) (SLOT_TAG(e) && SLOT_TAG(e) != TOMB)

static const u8 *strtab; static u16 nstr;
static u32 cs_off; static u16 cs_n;
#define CN_CREC 96
static struct { u32 id; u8 st; char t[CN_CREC]; } cc[2];   /* st: 0 empty, 1 translated, 2 not in the pack */
static u8 cc_last;
static const char *pool;
static const u16 *cpfreq; static u16 ncp;          /* code points, most used first; index = glyph index */
static cnf_t fnt[8]; static u8 nfnt;
static signed char fmap[8];                        /* font id -> record in fnt[]; -1 = no Chinese store for it */
static cslot *slot;
static u8 *gblob; static u32 gcap, gused;
static int loaded, io_held, defer; static u32 gen = 1, ndefer;
static glyph g_tmp;
volatile u32 cn_stats[8];
u32 cn_diag[8];                                    /* arena / prefill / glyph cap / - / live / lookups / card-string reads, hits */
static u16 clk(void) { return (u16)(cn_diag[5] >> 8); }   /* ticks every 256 glyph lookups, ~1/7 of a home-screen frame */
static void slot_put(cslot *e, int id, int gi, u32 off, u16 len, u8 by, u8 h)
{
    e->tg = (u32)(id + 1) << 16 | (u32)gi; e->off = (u16)off; e->len = len; e->by = by; e->h = h; e->used = clk();
}
static void slot_kill(cslot *e) { e->tg = TOMB << 16; e->len = 0; }

extern const font F_XS, F_SM, F_MD, F_MDB, F_LG, F_ROW, F_XL, F_S9L;
static const glyph *fkey(int i) { static const font *const F[8] = { &F_XS, &F_SM, &F_MD, &F_MDB, &F_LG, &F_ROW, &F_XL, &F_S9L }; return F[i]->g; }
/* font -> pack index; F_XL (50 px) has no Chinese store: it only draws film names, and falls back to F_LG like i18n.c */
static int font_id(const font *f)
{
    for (int i = 0; i < 8; i++) if (f->g == fkey(i)) return i == 6 ? 4 : i;
    return -1;
}

#ifdef CN_HOST
#ifndef CN_HOST_ARENA
#define CN_HOST_ARENA 47616              /* the v1.3 release payload's free RAM, as cn/build-cn.sh prints it */
#endif
static u8 host_arena[CN_HOST_ARENA] __attribute__((aligned(64)));
static u8 *arena_base(u32 *len) { *len = sizeof host_arena; return host_arena; }
#else
extern char _end[];
/* Up to the warm-restart journal, the same limit src/i18n.c uses. Taken from unhook.h rather than written out here:
 * it is a firmware address, and a second copy of it would have to be relocated by hand for a firmware-v1.3 build
 * (tools/port13/mkv13.py rewrites unhook.h; it cannot know that a literal in this file means the same thing). */
#define CN_ARENA_END ((u32)NJ_AT)
static u8 *arena_base(u32 *len) { u32 a = ((u32)_end + 63) & ~63u; *len = CN_ARENA_END > a ? CN_ARENA_END - a : 0; return (u8 *)a; }
#endif

#define CN_COLD __attribute__((minsize, cold))   /* load time and once per film: size over speed, every byte is cache */
static int rd16(const u8 *p) { return p[0] | p[1] << 8; }
static u32 rd32(const u8 *p) { return (u32)p[0] | (u32)p[1] << 8 | (u32)p[2] << 16 | (u32)p[3] << 24; }
static u32 fnv(const char *s) { u32 h = 0x811c9dc5u; while (*s) h = (h ^ (u8)*s++) * 0x01000193u; return h; }

void cn_unload(void)
{
    io_held = 0; strtab = 0; pool = 0; cpfreq = 0; nstr = ncp = 0; nfnt = 0; cs_off = 0; cs_n = 0; cc[0].st = cc[1].st = 0;
    slot = 0; gblob = 0; gcap = gused = 0; loaded = 0; gen++;
}

/* ---- glyph cache ---- */
/* A full mix, not a masked product. (cp * K) & 511 depends only on cp & 511, so taking the low bits made the table
 * behave as if it had 512 entries shared by characters 512 code points apart: on the home screen that alone turned
 * 90 distinct glyphs into 18870 card reads and 18 ms per frame. Two multiply/shift rounds cost nothing next to that. */
static u32 slot_of(int id, unsigned cp)
{
    u32 h = cp * 2654435761u;
    h ^= h >> 16; h *= 2246822519u; h ^= h >> 13;
    return (h ^ ((u32)id * 0x9e3779b1u)) & (CN_NSLOT - 1);
}
/* A linear scan, on the miss path only: ~90 misses per screen against ~300 comparisons each is nothing next to one
 * card read, and it buys back the 2.4 KB a sorted copy of the table would take out of the glyph arena. */
static int find_gi(unsigned cp)
{
    for (int i = 0; i < ncp; i++) if (cpfreq[i] == cp) return i;
    return -1;
}
/* Direct mapping meant two glyphs that hashed to the same entry evicted each other on every single frame -- 90
 * distinct glyphs cost 18870 card reads. Linear probing removes that; eviction leaves a tombstone, so the chains of
 * the glyphs behind it stay reachable. Only a full probe window gives the home slot away. */
static cslot *probe(int id, unsigned cp, int *hit)
{
    u32 h = slot_of(id, cp), i = h; cslot *tomb = 0;
    for (int n = 0; n < CN_PROBE; n++, i = (i + 1) & (CN_NSLOT - 1)) {
        cslot *e = &slot[i];
        if (!SLOT_TAG(e)) { *hit = 0; return tomb ? tomb : e; }
        if (SLOT_TAG(e) == TOMB) { if (!tomb) tomb = e; continue; }
        if (SLOT_TAG(e) == (u16)(id + 1) && cpfreq[SLOT_GI(e)] == cp) { *hit = 1; return e; }
    }
    *hit = 0; return tomb ? tomb : &slot[h];
}
/* Glyphs come and go in a screen's working set, and a replacement is rarely the same size as what it replaces, so the
 * arena collects holes. Measured on the home screen: 78 live glyphs worth 11 KB sat in a full 36 KB arena, and the
 * resulting reset threw away a working set that would have fitted three times over. Packing them down is enough, and
 * the live set is small enough that the quadratic scan (78 x 1024) costs less than a single card read. */
static void mv(u8 *d, const u8 *s, u32 n) { if (d < s) { for (u32 i = 0; i < n; i++) d[i] = s[i]; } else { for (u32 i = n; i--;) d[i] = s[i]; } }
static void compact(void)
{
    u32 w = 0, last = 0, live = 0; int have = 0;
    for (;;) {
        int best = -1; u32 bo = 0xffffffffu;
        for (int i = 0; i < CN_NSLOT; i++) { const cslot *e = &slot[i];
            if (!SLOT_LIVE(e) || !e->len) continue;
            if ((have && e->off <= last) || e->off >= bo) continue;
            bo = e->off; best = i; }
        if (best < 0) break;
        cslot *e = &slot[best]; u32 len = e->len;
        if (e->off != w) mv(gblob + w, gblob + e->off, len);
        e->off = (u16)w; w += (len + 3) & ~3u; last = bo; have = 1; live++;
    }
    gused = w; cn_diag[4] = live | (w << 10);
}
/* A screen's glyphs are drawn every frame, the previous screen's are not: when the arena is full, the glyphs drawn
 * longest ago go first. Clearing the whole cache instead made a working set 1 KB too big reload in every frame. */
static int make_room(u32 need)
{
    if (gused + need <= gcap) return 1;
    compact();
    u32 live = gused; u16 now = clk();
    while (live + need > gcap) {
        cslot *old = 0; u16 worst = 0;
        for (int i = 0; i < CN_NSLOT; i++) { cslot *x = &slot[i];
            if (!SLOT_LIVE(x) || !x->len) continue;
            u16 age = (u16)(now - x->used); if (!old || age > worst) { old = x; worst = age; } }
        if (!old) return 0;
        live -= ((u32)old->len + 3) & ~3u; slot_kill(old); cn_stats[6]++;
    }
    compact();
    return gused + need <= gcap;
}
/* an index entry, read into aligned memory: x[0] blob offset / 4, x[1] len | by << 16 | h << 24. The offset is
 * checked before it is scaled: a damaged entry must not wrap past the blob's end. */
static int blob_ok(const cnf_t *F, const u32 *x) { u32 ln = x[1] & 0xffff; return ln && ln <= 1023 && ln <= F->blob_len && x[0] <= (F->blob_len - ln) / 4; }
static int fetch(int id, int gi, cslot *e)
{
    const cnf_t *F = &fnt[fmap[id]]; u32 ib[2]; int ok = 0, io_err = 1;
    /* the platform has one sequential stream at a time (src/plat.h), and it is not ours to keep: open per glyph */
    if (cn_io_open(CN_PATH)) { io_held = 1; return 0; }
    if (!cn_io_seek(F->idx + (u32)gi * 8) && cn_io_read(ib, 8) == 8) {
        io_err = 0;
        u32 o4 = ib[0]; u16 ln = (u16)ib[1];
        if (blob_ok(F, ib)) {
            u32 need = (ln + 3) & ~3u, dst = 0, gused0 = gused; int have = 0, reuse = 0;
            /* overwrite the entry being evicted when it is big enough: a replacement then costs no space at all */
            if (SLOT_LIVE(e) && e->len && (((u32)e->len + 3) & ~3u) >= need) { dst = e->off; have = reuse = 1; }
            else if (make_room(need)) { dst = gused; gused += need; have = 1; gused0 = dst; }
            if (have) io_err = cn_io_seek(F->blob + o4 * 4) || cn_io_read(gblob + dst, ln) != (int)ln;
            if (have && !io_err) {
                slot_put(e, id, gi, dst, ln, (u8)(ib[1] >> 16), (u8)(ib[1] >> 24));
                cn_stats[4]++; cn_stats[7]++; ok = 1;
            } else if (have) {
                if (reuse) slot_kill(e);                          /* its bytes may be half overwritten */
                else gused = gused0;
            }
        }
    }
    cn_io_close();
    if (io_err) io_held = 1;                                  /* card busy or gone: no more opens until cn_io_retry() */
    return ok;
}
const glyph *cn_glyph(const font *f, unsigned cp, const u8 **blob)
{
    if (!loaded || cp < 0x2e80) return 0;
    int id = font_id(f); if (id < 0 || fmap[id] < 0) return 0;
    int hit = 0; cslot *e = probe(id, cp, &hit);
    cn_diag[5]++;
    if (!hit || !e->len) {
        int gi = hit ? (int)SLOT_GI(e) : find_gi(cp); if (gi < 0) return 0;
        int ok = 0;
        if (defer && !(SLOT_LIVE(e) && e->len)) {
            if (!hit || e->by != WANT) slot_put(e, id, gi, 0, 0, WANT, 0);
            ndefer++;
        } else { cn_stats[3]++; ok = !io_held && fetch(id, gi, e); }
        if (!ok) {                                          /* queued, or not readable now: blank, same width */
            g_tmp.off = 0; g_tmp.bx = 0; g_tmp.by = 0; g_tmp.w = 0; g_tmp.h = 0;
            g_tmp.adv16 = (unsigned short)(fnt[fmap[id]].px * 16); *blob = gblob; return &g_tmp;
        }
    } else { cn_stats[2]++; e->used = clk(); }
    const cnf_t *F = &fnt[fmap[id]];
    g_tmp.off = 0; g_tmp.bx = 0; g_tmp.by = (signed char)e->by; g_tmp.w = F->px; g_tmp.h = e->h;
    g_tmp.adv16 = (unsigned short)(F->px * 16);
    *blob = gblob + e->off;
    return &g_tmp;
}

/* Every glyph in the pack is one em wide, so measuring needs no bytes. A glyph measured but not drawn is entered with
 * len 0: the next measurement is a probe, and drawing it later fetches into that entry. */
int cn_adv16(const font *f, unsigned cp)
{
    if (!loaded || cp < 0x2e80) return 0;
    int id = font_id(f); if (id < 0 || fmap[id] < 0) return 0;
    int hit = 0; cslot *e = probe(id, cp, &hit);
    if (!hit) {
        int gi = find_gi(cp); if (gi < 0) return 0;
        if (SLOT_LIVE(e) && (e->len || e->by == WANT)) return fnt[fmap[id]].px * 16;   /* never evict drawn or queued glyphs to measure */
        slot_put(e, id, gi, 0, 0, 0, 0);
    }
    return fnt[fmap[id]].px * 16;
}
void cn_io_retry(void) { io_held = 0; }

void cn_defer(int on) { defer = on; }
u32  cn_deferred(void) { return ndefer; }
/* The queued glyphs in pack order (font, then glyph index, which is also blob order): per font one read of its index
 * span, then a blob window from the first glyph outside the last one, reading through gaps under BATCH_GAP.
 * A failed span or window spans bytes nobody asked for, so it stops the batch only: the redraw fetches glyph by glyph. */
CN_COLD void cn_fetch_deferred(void)
{
    if (!loaded || io_held) return;
    u8 w[CN_NSLOT]; int n = 0;
    for (int i = 0; i < CN_NSLOT; i++) { cslot *e = &slot[i];
        if (!SLOT_LIVE(e) || e->len || e->by != WANT) continue;
        e->by = 0; cn_stats[3]++;
        int k = n++; while (k && slot[w[k - 1]].tg > e->tg) { w[k] = w[k - 1]; k--; } w[k] = (u8)i; }
    if (!n) return;
    u32 cap = 0, tag = 0, g0 = 0, il = 0, ws = 0, we = 0; u32 *I = (u32 *)p_scratch(&cap); u8 *B = 0; const cnf_t *F = 0;
    if (cn_io_open(CN_PATH)) { io_held = 1; return; }
    for (int k = 0; k < n; k++) {
        cslot *e = &slot[w[k]];
        if (SLOT_TAG(e) != tag) {
            int b = k; tag = SLOT_TAG(e); F = &fnt[fmap[tag - 1]]; g0 = SLOT_GI(e); ws = we = 0;
            while (b + 1 < n && SLOT_TAG(&slot[w[b + 1]]) == tag) b++;
            il = (SLOT_GI(&slot[w[b]]) - g0 + 1) * 8; B = (u8 *)I + il;
            if (il + 1024 > cap || cn_io_seek(F->idx + g0 * 8) || cn_io_read(I, il) != (int)il) break;
        }
        const u32 *x = I + (SLOT_GI(e) - g0) * 2; u32 o = x[0] * 4, ln = x[1] & 0xffff;
        if (!blob_ok(F, x)) continue;                          /* a damaged entry: left to fetch() */
        if (o < ws || o + ln > we) {
            ws = o; we = o + ln;
            for (int j = k + 1; j < n && SLOT_TAG(&slot[w[j]]) == tag; j++) {
                const u32 *y = I + (SLOT_GI(&slot[w[j]]) - g0) * 2; u32 t = y[0] * 4 + (y[1] & 0xffff);
                if (!blob_ok(F, y) || y[0] * 4 > we + BATCH_GAP || t < we || t - ws > cap - il) break;
                we = t;
            }
            if (cn_io_seek(F->blob + ws) || cn_io_read(B, we - ws) != (int)(we - ws)) break;
        }
        u32 need = (ln + 3) & ~3u;
        if (!make_room(need)) break;
        for (u32 i = 0; i < ln; i++) gblob[gused + i] = B[o - ws + i];
        slot_put(e, (int)tag - 1, (int)SLOT_GI(e), gused, (u16)ln, (u8)(x[1] >> 16), (u8)(x[1] >> 24)); gused += need;
        cn_stats[4]++; cn_stats[7]++;
    }
    cn_io_close();
}

/* ---- strings ---- */
/* No pointer-keyed memo here on purpose. Callers do pass reusable buffers (menu.c builds a tile's subtitle into one
 * char[128] and calls tr() on it once per tile), so a cache that keys on the address alone hands back the previous
 * tile's answer -- or, worse, the buffer itself, which by then holds the new English text. Ten comparisons over 765
 * entries are cheaper than being wrong. */
const char *cn_tr(const char *en)
{
    if (!loaded || !en || !*en) return en;
    u32 h = fnv(en), lo = 0, hi = nstr;
    while (lo < hi) { u32 m = (lo + hi) >> 1; u32 id = rd32(strtab + 6 * m);
        if (id == h) return pool + rd16(strtab + 6 * m + 4); if (id < h) lo = m + 1; else hi = m; }
    return en;
}

/* ---- card strings: translations drawn too rarely to keep in RAM (the film shelf's taglines) ----
 * One is on screen at a time, so a two-entry cache turns paging through films into one read per new film. A string
 * the pack does not have is remembered too, or a card look's tagline would cost a read every frame. */
CN_COLD static int card_find(u32 h)
{
    u8 b[128];
    for (u32 i = 0; i < cs_n; i += 32) {
        u32 m = cs_n - i < 32 ? cs_n - i : 32;
        if (cn_io_seek(cs_off + i * 4) || cn_io_read(b, m * 4) != (int)(m * 4)) return -2;
        for (u32 j = 0; j < m; j++) { u32 id = rd32(b + j * 4); if (id == h) return (int)(i + j); if (id > h) return -1; }
    }
    return -1;
}
CN_COLD const char *cn_tr_card(const char *en)
{
    const char *r = cn_tr(en);
    if (r != en || !cs_n) return r;
    u32 h = fnv(en);
    for (int i = 0; i < 2; i++) if (cc[i].st && cc[i].id == h) { cc_last = (u8)i; cn_diag[7]++; return cc[i].st == 1 ? cc[i].t : en; }
    if (io_held) return en;
    int v = !cc[0].st ? 0 : !cc[1].st ? 1 : cc_last ^ 1, k = -2;
    cc[v].st = 0; cn_diag[6]++;
    if (!cn_io_open(CN_PATH)) {
        k = card_find(h);
        if (k >= 0 && (cn_io_seek(cs_off + (u32)cs_n * 4 + (u32)k * CN_CREC) || cn_io_read(cc[v].t, CN_CREC) != CN_CREC)) k = -2;
        cn_io_close();
    }
    if (k == -2) { io_held = 1; return en; }
    cc[v].id = h; cc[v].st = k >= 0 ? 1 : 2; cc[v].t[CN_CREC - 1] = 0; cc_last = (u8)v;
    return cc[v].st == 1 ? cc[v].t : en;
}

/* ---- loading ---- */
static const u16 CN_HOT[8] = { 40, 24, 24, 32, 8, 40, 0, 24 };   /* F_XS F_SM F_MD F_MDB F_LG F_ROW F_XL F_S9L */
/* The hot prefix turns the first frame's most common glyphs into one contiguous read per font instead of an open each.
 * They are ordinary entries stamped at load time, so they are the first to go when a screen needs the space. */
CN_COLD static void prefill(void)
{
#ifdef CN_HOST
    if (getenv("NOVACN_NOPREFILL")) return;
#endif
    u8 ib[CN_HOTMAX * 8];
    u32 per = gcap / 8 / (nfnt ? nfnt : 1);
    for (int k = 0; k < nfnt; k++) {
        cnf_t *F = &fnt[k];
        if (F->id >= 8) continue;
        int hot = CN_HOT[F->id]; if (hot > F->hot) hot = F->hot; if (hot > CN_HOTMAX) hot = CN_HOTMAX; if (hot > ncp) hot = ncp;
        if (hot <= 0) continue;
        u32 nb = (u32)hot * 8;
        if (cn_io_seek(F->idx) || cn_io_read(ib, nb) != (int)nb) continue;
        int sound = 0;                                      /* entries the pack generator would write: ordered, disjoint */
        for (u32 end = 0; sound < hot; sound++) {
            u32 o4 = rd32(ib + sound * 8), ln = rd16(ib + sound * 8 + 4);
            if (!ln || ln > 1023 || o4 >= 0x4000000u || o4 * 4 < end || o4 * 4 + ln > F->blob_len) break;
            end = o4 * 4 + ln;
        }
        if (sound < hot) continue;                         /* a damaged index: fetch these on demand instead */
        while (hot > 0) {                                  /* the largest prefix that fits this font's share */
            u32 bytes = (rd32(ib + (hot - 1) * 8) * 4 + rd16(ib + (hot - 1) * 8 + 4) + 3) & ~3u;
            if (bytes <= per && gused + bytes <= gcap) break;
            hot--;
        }
        if (hot <= 0) continue;
        u32 bytes = (rd32(ib + (hot - 1) * 8) * 4 + rd16(ib + (hot - 1) * 8 + 4) + 3) & ~3u;
        if (cn_io_seek(F->blob) || cn_io_read(gblob + gused, bytes) != (int)bytes) continue;
        for (int i = 0; i < hot; i++) {
            u32 o4 = rd32(ib + i * 8); u16 ln = rd16(ib + i * 8 + 4);
            int hit; cslot *e = probe(F->id, cpfreq[i], &hit);
            slot_put(e, F->id, i, gused + o4 * 4, ln, ib[i * 8 + 6], ib[i * 8 + 7]);
        }
        gused += bytes; cn_stats[5] += bytes; cn_diag[1] = gused;
    }
}
/* ---- one-shot diagnostic: what characters does the firmware's own text actually use? ----
 * The S9 menu draws every row it does not translate with nm_title(), i.e. with the camera's own Chinese, and that
 * text is not in any image we can read offline: the UI app builds a UTF-16 block in RAM at 0x051dcd00 from a
 * compressed resource. Without the character set of that block, deciding what to put in the glyph pack is guesswork
 * (that is how "智能HDR" came out as "?能HDR", and how the pack ended up missing 250 characters the menus do use).
 *
 * Put an empty a:\CNDUMP on the card and the next boot writes a:\CNBITS.BIN: 8192 bytes, one bit per BMP code point,
 * every UTF-16 unit in the block. Nothing happens without that marker, so a normal card never gets written to.
 * < 300 distinct characters means the block was not up yet and nothing is written, so it simply retries. */
#ifndef CN_HOST
#define CN_TEXT_LO 0x051dcd00u
#define CN_TEXT_HI 0x05204d00u
CN_COLD static void cn_dump_text(void)
{
    if (cn_io_open("a:\\CNDUMP") != 0) return;          /* no marker: not a maintenance boot */
    cn_io_close();
    u32 alen = 0; u8 *bm = arena_base(&alen);
    if (!bm || alen < 8192) return;
    for (u32 i = 0; i < 8192; i++) bm[i] = 0;
    for (u32 a = CN_TEXT_LO; a < CN_TEXT_HI; a += 2) { u16 c = p_peek16(a); bm[c >> 3] |= (u8)(1u << (c & 7)); }
    int n = 0;
    for (u32 i = 0; i < 8192; i++) for (int b = 0; b < 8; b++) n += (bm[i] >> b) & 1;
    if (n > 300) p_file_write("a:\\CNBITS.BIN", bm, 8192);
}
#endif

CN_COLD int cn_load(void)
{
    cn_unload();
#ifndef CN_HOST
    cn_dump_text();
#endif
    u32 alen = 0; u8 *A = arena_base(&alen);
    if (!A || alen < 16384) { cn_stats[1]++; return -1; }
    if (cn_io_open(CN_PATH)) { cn_stats[1]++; return -2; }
    u8 h[48]; int r = -3, ver = 0;
    if (cn_io_read(h, 40) == 40 && h[0] == 'N' && h[1] == 'Z' && h[2] == 'H' && h[3] == '1') ver = rd16(h + 4);
    if (ver == 2 && (cn_io_read(h + 40, 8) != 8 || rd16(h + 46) != CN_CREC)) ver = 1;   /* another record size: load without the card strings */
    if (ver == 1 || ver == 2) {
        u8 nf = h[6]; u16 nc = rd16(h + 8), ns = rd16(h + 10);
        u32 so = rd32(h + 12), po = rd32(h + 16), pl = rd32(h + 20), co = rd32(h + 24), fo = rd32(h + 28);
        u32 need = (u32)ns * 6 + pl + (u32)nc * 2 + (u32)nf * 20 + CN_NSLOT * sizeof(cslot) + 1024;
        if (nf && nf <= 8 && nc && ns && need < alen) {
            u32 off = 0;
            u8 *st = A + off; off += ((u32)ns * 6 + 3) & ~3u;
            char *plp = (char *)(A + off); off += (pl + 3) & ~3u;
            u16 *cps = (u16 *)(A + off); off += ((u32)nc * 2 + 3) & ~3u;
            cslot *sl = (cslot *)(A + off); off += CN_NSLOT * sizeof(cslot); off = (off + 63) & ~63u;
            if (cn_io_seek(so) == 0 && cn_io_read(st, (u32)ns * 6) == (int)((u32)ns * 6) &&
                cn_io_seek(po) == 0 && cn_io_read(plp, pl) == (int)pl &&
                cn_io_seek(co) == 0 && cn_io_read(cps, (u32)nc * 2) == (int)((u32)nc * 2) &&
                cn_io_seek(fo) == 0 && cn_io_read(fnt, (u32)nf * 20) == (int)((u32)nf * 20)) {
                /* the pack's records are ordered by font id but not dense (F_XL is not in it), so index by id */
                for (int i = 0; i < 8; i++) fmap[i] = -1;
                for (int i = 0; i < nf; i++) if (fnt[i].id < 8) fmap[fnt[i].id] = (signed char)i;
                strtab = st; pool = plp; cpfreq = cps; nstr = ns; ncp = nc; nfnt = nf;
                slot = sl; for (int i = 0; i < CN_NSLOT; i++) sl[i].tg = 0;
                gblob = A + off; gcap = alen - off; gused = 0;
                cn_diag[0] = alen; cn_diag[2] = gcap;
                if (gcap > 0xffff) gcap = 0xffff;          /* slot offsets are u16 */
                prefill();
                if (ver == 2 && rd32(h + 40) >= 48 && rd32(h + 40) + (u32)rd16(h + 44) * (4 + CN_CREC) <= rd32(h + 32)) { cs_off = rd32(h + 40); cs_n = (u16)rd16(h + 44); }
                loaded = 1; gen++; cn_stats[0]++; r = 0;
            }
        }
    }
    cn_io_close();
    if (r) { cn_unload(); cn_stats[1]++; }
    return r;
}

/* ---- language selection ---- */
int cn_active(void) { return loaded; }
u32 cn_generation(void) { return gen; }
int cn_wanted(void)
{
    int l = cfg.lang;
    if (l == CN_LANG) return CN_LANG;
    if (l > 0) return l;                               /* a normal NOVA language (or out of range: the real code decides) */
    int cam = nm_language();
    return (cam == 6 || cam == 7) ? CN_LANG : 0;        /* the camera's two Chinese variants; 0 = let the real one decide */
}
int cn_nlangs(void) { return CN_LANG + 1; }
const char *cn_lang_name(int i) { return i == CN_LANG ? "\xe4\xb8\xad\xe6\x96\x87" : 0; }   /* 中文 */
