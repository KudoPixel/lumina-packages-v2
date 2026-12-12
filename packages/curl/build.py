"""Build the curl command against the packaged libcurl."""
from native import finish
import re
import shutil
import subprocess

src = fetch(RECIPE["sources"][0])
library = DEPS / "lib/libcurl.so"
if not library.is_file():
    raise RuntimeError("Missing target libcurl")
def version_number(header):
    return re.search(r"(?m)^#define LIBCURL_VERSION_NUM\s+(0x[0-9a-fA-F]+)", header.read_text())[1]
if version_number(DEPS / "include/curl/curlver.h") != version_number(src / "include/curl/curlver.h"):
    raise RuntimeError("libcurl version mismatch")

# Use upstream configuration and tool sources with the installed target library.
cmake_file = src / "lib/CMakeLists.txt"
if 'configure_file("curl_config-cmake.h.in"' not in cmake_file.read_text():
    raise RuntimeError("Unexpected libcurl CMake configuration")
cmake_file.write_text(
    'configure_file("curl_config-cmake.h.in" "\x24{CMAKE_CURRENT_BINARY_DIR}/curl_config.h")\n'
    'add_library(\x24{LIB_SHARED} SHARED IMPORTED GLOBAL)\n'
    'set_target_properties(\x24{LIB_SHARED} PROPERTIES\n'
    '  IMPORTED_LOCATION "' + str(library) + '"\n'
    '  INTERFACE_INCLUDE_DIRECTORIES "' + str(DEPS / "include") + '")\n')

# The default CA bundle follows the installation root. Explicit certificate
# options and environment variables retain upstream precedence.
source = src / "src/tool_operate.c"
text = source.read_text()
needle = "  if(!result)\n    result = win32_setup_certs(config);"
if text.count(needle) != 1:
    raise RuntimeError("Unexpected curl certificate setup")
text = text.replace(needle, '''  if(!result && !config->cacert && !config->capath) {
    char path[PATH_MAX];
    ssize_t n = readlink("/proc/self/exe", path, sizeof(path) - 1);
    if(n > 0 && (size_t)n < sizeof(path) - 1) {
      char *slash;
      path[n] = '\\0';
      slash = strrchr(path, '/');
      if(slash) {
        static const char suffix[] = "/../etc/ssl/certs/ca-certificates.crt";
        size_t remaining = sizeof(path) - (size_t)(slash - path);
        if(sizeof(suffix) <= remaining) {
          memcpy(slash, suffix, sizeof(suffix));
          config->cacert = curlx_strdup(path);
          if(!config->cacert)
            result = CURLE_OUT_OF_MEMORY;
        }
      }
    }
  }

''' + needle)
source.write_text(text.replace('#include "tool_setup.h"', '#include "tool_setup.h"\n#include <limits.h>\n#include <unistd.h>', 1))

build = WORK / "cmake"
run("cmake", "-S", src, "-B", build, "-G", "Ninja",
    "-DCMAKE_TOOLCHAIN_FILE=" + str(TOOL.parents[3] / "build/cmake/android.toolchain.cmake"),
    "-DANDROID_ABI=" + PROFILE["abi"], "-DANDROID_PLATFORM=android-" + str(PROFILE["api"]),
    "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_INSTALL_PREFIX=" + str(PREFIX),
    "-DCMAKE_PREFIX_PATH=" + str(DEPS), "-DCMAKE_FIND_ROOT_PATH=" + str(DEPS),
    "-DOPENSSL_ROOT_DIR=" + str(DEPS),
    "-DBUILD_SHARED_LIBS=ON", "-DBUILD_STATIC_LIBS=OFF", "-DBUILD_STATIC_CURL=OFF",
    "-DBUILD_CURL_EXE=ON", "-DBUILD_TESTING=OFF", "-DBUILD_EXAMPLES=OFF",
    "-DBUILD_LIBCURL_DOCS=OFF", "-DBUILD_MISC_DOCS=OFF", "-DENABLE_CURL_MANUAL=OFF",
    "-DCURL_DISABLE_INSTALL=ON", "-DCURL_ENABLE_EXPORT_TARGET=OFF",
    "-DCURL_USE_OPENSSL=ON", "-DCURL_USE_LIBPSL=OFF", "-DCURL_USE_LIBSSH2=OFF",
    "-DCURL_BROTLI=OFF", "-DCURL_ZSTD=OFF", "-DUSE_NGHTTP2=OFF",
    "-DCURL_CA_BUNDLE=none", "-DCURL_CA_PATH=none", env=ENV)
run("cmake", "--build", build, "--target", "curl", "--parallel", JOBS, env=ENV)
(PREFIX / "bin").mkdir()
binary = PREFIX / "bin/curl"
shutil.copy2(build / "src/curl", binary)
dynamic = subprocess.check_output([str(TOOL / "bin/llvm-readelf"), "-d", str(binary)], text=True)
if "Shared library: [libcurl.so" not in dynamic:
    raise RuntimeError("curl is not linked to the packaged libcurl")
finish(globals(), src)
