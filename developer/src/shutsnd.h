#pragma once
#include "plat.h"

enum { SHUTSND_NONE = 0, SHUTSND_LOADED = 1, SHUTSND_KEPT = 2, SHUTSND_E_TABLE = -1, SHUTSND_E_FORMAT = -2, SHUTSND_E_EMPTY = -3, SHUTSND_E_HOOK = -4 };

int shutsnd_boot(void);
int shutsnd_hook_shots(void);
void shutsnd_tick(void);
