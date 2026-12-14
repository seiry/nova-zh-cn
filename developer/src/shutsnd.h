#pragma once
#include "plat.h"

enum { SHUTSND_NONE = 0, SHUTSND_LOADED = 1, SHUTSND_KEPT = 2, SHUTSND_OFF = 3, SHUTSND_PENDING = 4, SHUTSND_SILENT = 5,
       SHUTSND_E_TABLE = -1, SHUTSND_E_FORMAT = -2, SHUTSND_E_EMPTY = -3, SHUTSND_E_HOOK = -4 };
enum { SHUTSND_MECH_OFF, SHUTSND_MECH_CAMERA, SHUTSND_MECH_LOW, SHUTSND_MECH_HIGH };

int shutsnd_boot(int want);
int shutsnd_hook_shots(void);
void shutsnd_tick(int want, int mech);
int shutsnd_state(void);
const char *shutsnd_text(void);
int shutsnd_may_write(void);
int nova_fs_ok(void);
