/* cn/host/pfile.c -- card file access for the PC simulator.
 * The camera build uses the platform layer (p_fopen/p_fread/p_fseek/p_fclose, src/plat.h); host/sim.c's versions only
 * know NOVALUTS.BIN and NOVALANG.BIN, so the simulator gets its own, mapping the camera's "a:\" to out/. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../../src/plat.h"

static FILE *f;

static const char *map(const char *path)
{
    static char buf[512];
    const char *env = strstr(path, "NOVAZH") ? getenv("NOVAZH") : 0;
    if (env) return env;
    if (path[0] == 'a' && path[1] == ':' && (path[2] == '\\' || path[2] == '/')) {
        snprintf(buf, sizeof buf, "out/%s", path + 3);
        return buf;
    }
    return path;
}

/* NOVACN_FAILIO=<n>: the n opens after the pack load fail, then the card answers again; NOVACN_FAILFROM=<m> lets
 * the first m opens after the load succeed before that.
 * NOVACN_SHORTREAD=<k>: every k-th glyph bitmap read comes back one byte short.
 * NOVACN_FAILBIG=1: after the load, every read longer than one glyph's bitmap (1023 B) fails, as a bad sector would. */
static unsigned io_opens, io_reads, io_calls;
static unsigned env_u(const char *k) { const char *v = getenv(k); return v ? (unsigned)strtoul(v, 0, 10) : 0; }
int cn_io_open(const char *path)
{
    unsigned n = io_opens++;
    unsigned from = env_u("NOVACN_FAILFROM");
    if (n > from && n <= from + env_u("NOVACN_FAILIO")) return -1;
    f = fopen(map(path), "rb"); return f ? 0 : -1;
}
int cn_io_read(void *dst, u32 n)
{
    if (!f) return -1;
    io_calls++;
    if (io_opens > 1 && n > 1023 && env_u("NOVACN_FAILBIG")) return -1;
    unsigned k = env_u("NOVACN_SHORTREAD");
    if (k && n > 8 && n < 1024 && ++io_reads % k == 0) return (int)fread(dst, 1, n - 1, f);
    return (int)fread(dst, 1, n, f);
}
int cn_io_seek(u32 off) { return f && !fseek(f, (long)off, SEEK_SET) ? 0 : -1; }
void cn_io_close(void) { if (f) fclose(f); f = 0; }

/* NOVACN_STATS=1 prints the engine counters at exit; they are what cn/README.md quotes */
extern volatile u32 cn_stats[8];
extern u32 cn_diag[8];
extern volatile u32 g_text_cut;
static void cn_host_stats(void)
{
    if (!getenv("NOVACN_STATS")) return;
    fprintf(stderr, "cn: loads %u fail %u | glyph hits %u misses %u | card reads %u | prefill %u B | evictions %u\n",
            cn_stats[0], cn_stats[1], cn_stats[2], cn_stats[3], cn_stats[4], cn_stats[5], cn_stats[6]);
    fprintf(stderr, "cn: arena %u B | hot %u B | scratch cap %u B | %u glyph lookups", cn_diag[0], cn_diag[1], cn_diag[2], cn_diag[5]);
    if (cn_diag[4]) fprintf(stderr, " | last compaction packed %u glyphs into %u B", cn_diag[4] & 1023, cn_diag[4] >> 10);
    fprintf(stderr, "\ncn: io opens %u reads %u | card strings read %u hit %u | text cuts %u\n", io_opens, io_calls, cn_diag[6], cn_diag[7], g_text_cut);
}

/* NOVACN_LANG=6 starts with the camera set to one of its Chinese variants (see host/nm_mock.c) */
extern int nm_mock_lang;
__attribute__((constructor)) static void cn_host_lang(void)
{
    const char *s = getenv("NOVACN_LANG");
    if (s) nm_mock_lang = atoi(s);
    atexit(cn_host_stats);
}
