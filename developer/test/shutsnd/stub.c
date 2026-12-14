#include "plat.h"

volatile u32 stub_file_at, stub_file_len, stub_snd_at, stub_snd_len, stub_snd_cut, stub_snd_opens, stub_wav_opens;
volatile u32 stub_pokes, stub_may_write, stub_write_fail, stub_writes, stub_write_bad_path, stub_fs_shut;
volatile u32 stub_poke_log[512][2];
static volatile u32 open_at, open_len, open_pos, open_is;
static u8 scratch[0x10000] __attribute__((aligned(4)));

u32 p_peek32(u32 a) { return *(volatile u32 *)a; }
void p_poke32(u32 a, u32 v)
{
    if (stub_pokes < 512) { stub_poke_log[stub_pokes][0] = a; stub_poke_log[stub_pokes][1] = v; }
    stub_pokes++;
    *(volatile u32 *)a = v;
}
int nova_fs_ok(void) { return !stub_fs_shut; }
void *p_scratch(u32 *len) { *len = sizeof scratch; return scratch; }
int shutsnd_may_write(void) { return (int)stub_may_write; }

static int is_snd(const char *path) { return path[3] == 'N'; }

int p_fopen(const char *path)
{
    if (stub_fs_shut) return -1;
    if (is_snd(path)) {
        stub_snd_opens++;
        if (stub_snd_len == 0xffffffffu) return -1;
        open_at = stub_snd_at; open_len = stub_snd_len;
        if (stub_snd_cut && stub_snd_opens >= stub_snd_cut) open_len /= 2;
    } else {
        stub_wav_opens++;
        if (stub_file_len == 0xffffffffu) return -1;
        open_at = stub_file_at; open_len = stub_file_len;
    }
    open_pos = 0; open_is = 1;
    return 0;
}

int p_fread(void *dst, u32 len)
{
    if (!open_is) return -1;
    u32 left = open_len - open_pos, n = len < left ? len : left;
    for (u32 i = 0; i < n; i++) ((u8 *)dst)[i] = ((const u8 *)open_at)[open_pos + i];
    open_pos += n;
    return (int)n;
}

void p_fclose(void) { open_is = 0; }

int p_file_write(const char *path, const void *src, u32 len)
{
    stub_writes++;
    if (stub_fs_shut) return -1;
    if (!is_snd(path)) { stub_write_bad_path++; return -1; }
    if (stub_write_fail) return -1;
    for (u32 i = 0; i < len; i++) ((u8 *)stub_snd_at)[i] = ((const u8 *)src)[i];
    stub_snd_len = len;
    return (int)len;
}

u8 p_peek8(u32 a) { return *(volatile u8 *)a; }
void p_code_patch(u32 addr, const u8 *b, u32 n) { for (u32 i = 0; i < n; i++) ((volatile u8 *)addr)[i] = b[i]; }
u32 p_call(u32 fn, u32 a0, u32 a1, u32 a2, u32 a3) { return ((u32 (*)(u32, u32, u32, u32))fn)(a0, a1, a2, a3); }
