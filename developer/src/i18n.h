/* i18n.h -- NOVA's languages (phase 4, i18n.c). tr(english) returns the text in the current language, or the English text. */
#pragma once
#include "plat.h"
#include "assets.h"
#define NOVA_LANG_MAX 19                 /* cfg.lang: 0 = follow the camera, 1.. = i18n.c LANGS[] (1 English) */
#define I18N_NFONTS 8                    /* glyph packs per language: F_XS F_SM F_MD F_MDB F_LG F_ROW F_XL F_S9L */
#define I18N_DIRENT 44                   /* NOVALANG.BIN directory entry: code[4], offset u32, size u32, name[32] */
const char *tr(const char *en);
const char *tr_card(const char *en);    /* tr() for rarely drawn text a language may keep on the card; valid until the next call */
const glyph *i18n_glyph(const font *f, unsigned cp, const u8 **blob);   /* a letter from the language's glyph pack, or 0 */
int  i18n_adv16(const font *f, unsigned cp);   /* advance of a pack letter without loading it (measuring), or 0 = ask i18n_glyph */
void i18n_init(void);
void i18n_tick(void);                    /* NOVA's task: (re)load when cfg.lang or the camera language changed */
int  i18n_lang(void);                    /* LANGS index in RAM (1 = English) */
int  i18n_wanted(void);
u32  i18n_generation(void);              /* changes whenever the language changes (caches of drawn text) */
const char *i18n_lang_name(int i); int i18n_nlangs(void);
void i18n_defer(int on);                 /* 1: a glyph not in RAM is drawn blank and queued instead of read at once */
u32  i18n_deferred(void);                /* grows with every glyph queued */
void i18n_fetch_deferred(void);          /* reads the queued glyphs; uses p_scratch() */
