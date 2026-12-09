## Generated lock layout from Termux reference (libgpg-error).
## https://github.com/termux/termux-packages/blob/331a36de17f00a50fdf905eea1170ad87c920f7b/packages/libgpg-error/lock-obj-pub.aarch64-unknown-linux-android.h
typedef struct
{
  long _vers;
  union {
    volatile char _priv[40];
    long _x_align;
    long *_xp_align;
  } u;
} gpgrt_lock_t;

#define GPGRT_LOCK_INITIALIZER {1,{{0}}}
