#include "plat.h"

volatile u32 stub_file_at, stub_file_len, stub_file_pos, stub_file_open, stub_pokes;
static u8 scratch[0x10000] __attribute__((aligned(4)));

u32 p_peek32(u32 a) { return *(volatile u32 *)a; }
void p_poke32(u32 a, u32 v) { stub_pokes++; *(volatile u32 *)a = v; }
void *p_scratch(u32 *len) { *len = sizeof scratch; return scratch; }

int p_fopen(const char *path)
{
    (void)path;
    if (stub_file_len == 0xffffffffu) return -1;
    stub_file_pos = 0; stub_file_open = 1;
    return 0;
}

int p_fread(void *dst, u32 len)
{
    if (!stub_file_open) return -1;
    u32 left = stub_file_len - stub_file_pos, n = len < left ? len : left;
    for (u32 i = 0; i < n; i++) ((u8 *)dst)[i] = ((const u8 *)stub_file_at)[stub_file_pos + i];
    stub_file_pos += n;
    return (int)n;
}

void p_fclose(void) { stub_file_open = 0; }

u8 p_peek8(u32 a) { return *(volatile u8 *)a; }
void p_code_patch(u32 addr, const u8 *b, u32 n) { for (u32 i = 0; i < n; i++) ((volatile u8 *)addr)[i] = b[i]; }
u32 p_call(u32 fn, u32 a0, u32 a1, u32 a2, u32 a3) { return ((u32 (*)(u32, u32, u32, u32))fn)(a0, a1, a2, a3); }
