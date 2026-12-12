#include <androidfw/LocaleDataLookup.h>

static_assert(android::packLocale("fa", "AF") == 0x66614146u);
static_assert(android::packScript("Arab") == 0x41726162u);
constexpr char bytes[] = {
    static_cast<char>(0x80), static_cast<char>(0xff), 0, static_cast<char>(0xa5)
};
static_assert(android::packLocale(bytes, bytes + 2) == 0x80ff00a5u);
static_assert(android::packScript(bytes) == 0x80ff00a5u);
