/* cn.h -- the Chinese add-on for NOVA (developer/cn/).
 *
 * Upstream src/i18n.c is not compiled under its own name: cn/src/i18n_renamed.c includes it with its public
 * symbols renamed to real_tr(), real_i18n_glyph(), ..., and cn/src/cn_hooks.c defines the normal names again,
 * delegating to this module when Chinese is selected and to the real ones otherwise. The upstream text path
 * changes this needs are listed in cn/README.md.
 *
 * Chinese is language slot CN_LANG = 19, the last slot of NOVA_LANG_MAX (see src/i18n.h), so cfg.lang and the
 * Language row already have room for it. */
#pragma once
#include "plat.h"
#include "assets.h"

#define CN_LANG 19                       /* cfg.lang / i18n index of Chinese */

int  cn_load(void);                     /* 0 = Chinese is live */
void cn_init(void);                      /* after the real i18n_init(): load the language if it is Chinese */
void cn_tick(void);                      /* the real i18n_tick(): (re)load on a language change */
int  cn_active(void);                    /* 1 = Chinese strings and glyphs are live */
const char *cn_tr(const char *en);       /* translation, or en */
const char *cn_tr_card(const char *en);  /* the same, also from the pack's card-only strings */
const glyph *cn_glyph(const font *f, unsigned cp, const u8 **blob);   /* CJK glyph, or 0 */
int  cn_adv16(const font *f, unsigned cp);   /* advance of a pack glyph without reading it, or 0 */
void cn_io_retry(void);                  /* lift the hold on card reads that a failed fetch set */
u32  cn_generation(void);
int  cn_nlangs(void);                    /* real count + 1 */
const char *cn_lang_name(int i);
int  cn_wanted(void);
void cn_unload(void);
void cn_defer(int on);                   /* src/i18n.h i18n_defer() and friends */
u32  cn_deferred(void);
void cn_fetch_deferred(void);
extern volatile u32 cn_stats[8];         /* 0 loads 1 failures 2 hits 3 misses 4 card reads 5 prefill bytes
                                            6 evictions 7 glyphs drawn-from-card */
