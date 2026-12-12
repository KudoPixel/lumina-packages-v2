import shlex
import shutil
import subprocess
import zipfile
from native import finish, port_files

source = RECIPE["git_source"]
src = WORK / "android-build-tools"
run("git", "clone", "--depth", "1", "--branch", source["tag"], "--no-recurse-submodules",
    source["url"], src)
def revision(path):
    return subprocess.check_output(["git", "-C", str(path), "rev-parse", "HEAD"], text=True).strip()

if revision(src) != source["revision"]:
    raise RuntimeError("Android build tools revision mismatch")
run("git", "submodule", "update", "--init", "--depth", "1", "--jobs", "4", cwd=src)
for path, expected in source["submodules"].items():
    if revision(src / path) != expected:
        raise RuntimeError("AOSP revision mismatch: " + path)

def patch(directory, path):
    run("patch", "-p1", "--batch", "--forward", "--dry-run", "-i", path, cwd=directory)
    run("patch", "-p1", "--batch", "--forward", "-i", path, cwd=directory)

for name, original in sorted(port_files(globals()).items()):
    local = WORK / name
    local.write_text(original.read_text().replace("__TERMUX__", "LUMINA_ANDROID_HOST_TOOLS"))
    patch(src, local)

for path in sorted(source["submodules"]):
    for original in sorted((src / "patches" / path.split("/")[-1]).glob("*.patch")):
        patch(src / path, original)

# SDK tools use the upstream host logging backend even on Android.
log_properties = src / "vendor/logging/liblog/properties.cpp"
content = log_properties.read_text()
guard = "#ifdef __ANDROID__"
if content.count(guard) != 1:
    raise RuntimeError("Unexpected liblog platform guard")
log_properties.write_text(content.replace(
    guard, "#if defined(__ANDROID__) && !defined(LUMINA_ANDROID_HOST_TOOLS)"))

# Read property values and serials together through the public NDK callback.
base_properties = src / "vendor/libbase/properties.cpp"
content = base_properties.read_text()
old = """    // `__system_property_find` is expensive, so only retry if a property
    // has been created since last time we checked.
    uint32_t property_area_serial = __system_property_area_serial();
    if (property_area_serial != cached_area_serial_) {
      prop_info_ = __system_property_find(property_name_.c_str());
      cached_area_serial_ = property_area_serial;
    }"""
new = """    prop_info_ = __system_property_find(property_name_.c_str());"""
if content.count(old) != 1:
    raise RuntimeError("Unexpected libbase property lookup")
content = content.replace(old, new)
old = """    // Only bother re-reading the property if it's actually changed since last time.
    uint32_t property_serial = __system_property_serial(prop_info_);
    if (property_serial != cached_property_serial_) {"""
new = """    {
      // The public read callback provides the value and its serial atomically."""
if content.count(old) != 1:
    raise RuntimeError("Unexpected libbase property cache")
content = content.replace(old, new)
base_properties.write_text(content)

patch(src, RECIPE_DIR / "locale-constexpr.patch")
for signedness in ("-fsigned-char", "-funsigned-char"):
    run(*shlex.split(ENV["CXX"]), "-std=c++23", signedness, "-fsyntax-only",
        "-I" + str(src / "vendor/base/libs/androidfw/include"),
        RECIPE_DIR / "locale-check.cpp")

spec = RECIPE["sources"][0]
archive = WORK / "downloads" / spec["url"].rsplit("/", 1)[-1]
if not archive.is_file() or digest(archive) != spec["sha256"]:
    partial = archive.with_suffix(".part")
    run("curl", "--fail", "--location", "--retry", "3", "-o", partial, spec["url"])
    if digest(partial) != spec["sha256"]:
        partial.unlink()
        raise RuntimeError("Host protoc checksum mismatch")
    partial.replace(archive)
protoc = WORK / "protoc"
with zipfile.ZipFile(archive) as zipped:
    protoc.write_bytes(zipped.read("bin/protoc"))
protoc.chmod(0o755)
run(protoc, "--version")
schema = WORK / "host-protoc-check.proto"
schema.write_text('syntax = "proto3";\nmessage Example { string value = 1; }\n')
run(protoc, "--proto_path=" + str(WORK), "--cpp_out=" + str(WORK), schema)
for suffix in (".pb.cc", ".pb.h"):
    if not (WORK / ("host-protoc-check" + suffix)).is_file():
        raise RuntimeError("Host protoc did not generate " + suffix)

# Use the host compiler for schema generation and the target Protobuf runtime for linking.
cmake_file = src / "CMakeLists.txt"
content = cmake_file.read_text()
marker = "find_package(Protobuf REQUIRED)"
if content.count(marker) != 1:
    raise RuntimeError("Unexpected Protobuf configuration")
if content.count("find_package(EXPAT REQUIRED)") != 1:
    raise RuntimeError("Unexpected Expat configuration")
content = content.replace("find_package(EXPAT REQUIRED)", "find_package(EXPAT REQUIRED MODULE)")
cmake_file.write_text(content.replace(marker, marker + '\n'
    'set_property(TARGET protobuf::protoc PROPERTY IMPORTED_LOCATION "${LUMINA_HOST_PROTOC}")\n'
    'get_target_property(_protoc_configs protobuf::protoc IMPORTED_CONFIGURATIONS)\n'
    'foreach(_config IN LISTS _protoc_configs)\n'
    '  set_property(TARGET protobuf::protoc PROPERTY IMPORTED_LOCATION_${_config} "${LUMINA_HOST_PROTOC}")\n'
    'endforeach()\n'
    'set(Protobuf_PROTOC_EXECUTABLE "${LUMINA_HOST_PROTOC}")\n'
    'set(protobuf_PROTOC_EXE "${LUMINA_HOST_PROTOC}")\n'))

flags = "-fPIC -DNDEBUG -D__ANDROID_SDK_VERSION__=__ANDROID_API__ -D_FILE_OFFSET_BITS=64 -DLUMINA_ANDROID_HOST_TOOLS"
cmake(src,
    "-DANDROID_STL=c++_shared",
    "-DBUILD_SHARED_LIBS=OFF",
    "-DZOPFLI_BUILD_SHARED=OFF",
    "-DANDROID_BUILD_TOOLS_PATCH_VENDOR=OFF",
    "-DCMAKE_PREFIX_PATH=" + str(DEPS),
    "-DCMAKE_FIND_ROOT_PATH=" + str(DEPS),
    "-DCMAKE_FIND_PACKAGE_PREFER_CONFIG=ON",
    "-Dfmt_DIR=" + str(DEPS / "lib/cmake/fmt"),
    "-DGTest_DIR=" + str(DEPS / "lib/cmake/GTest"),
    "-DProtobuf_DIR=" + str(DEPS / "lib/cmake/protobuf"),
    "-Dprotobuf_MODULE_COMPATIBLE=ON",
    "-DProtobuf_PROTOC_EXECUTABLE=" + str(protoc),
    "-Dprotobuf_generate_PROTOC_EXE=" + str(protoc),
    "-DLUMINA_HOST_PROTOC=" + str(protoc),
    "-DEXPAT_LIBRARY=" + str(DEPS / "lib/libexpat.so"),
    "-DEXPAT_INCLUDE_DIR=" + str(DEPS / "include"),
    "-DCMAKE_C_FLAGS=" + flags,
    "-DCMAKE_CXX_FLAGS=" + flags + " -DPROTOBUF_USE_DLLS")
for name in ("aapt", "aapt2", "aidl", "zipalign", "sysprop_cpp", "sysprop_java"):
    if not (PREFIX / "bin" / name).is_file():
        raise RuntimeError("Missing Android build tool: " + name)
finish(globals(), src)
notice = WORK / "payload/share/licenses/android-build-tools"
for path in source["submodules"]:
    destination = notice / path.split("/")[-1]
    for item in (src / path).iterdir():
        if item.is_file() and item.name.upper().startswith(("LICENSE", "COPYING", "NOTICE")):
            destination.mkdir(exist_ok=True)
            shutil.copy2(item, destination / item.name)
