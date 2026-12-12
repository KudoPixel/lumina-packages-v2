from native import finish

src = fetch(RECIPE["sources"][0])
cmake(src,
    "-DCMAKE_CXX_STANDARD=23",
    "-DCMAKE_PREFIX_PATH=" + str(DEPS),
    "-DCMAKE_FIND_ROOT_PATH=" + str(DEPS),
    "-Dabsl_DIR=" + str(DEPS / "lib/cmake/absl"),
    "-Dprotobuf_LOCAL_DEPENDENCIES_ONLY=ON",
    "-Dprotobuf_BUILD_TESTS=OFF",
    "-Dprotobuf_BUILD_PROTOC_BINARIES=ON",
    "-Dprotobuf_WITH_ZLIB=ON",
    "-DZLIB_LIBRARY=" + str(DEPS / "lib/libz.so"),
    "-DZLIB_INCLUDE_DIR=" + str(DEPS / "include"))
finish(globals(), src)
notice = WORK / "payload/share/licenses/libprotobuf"
import shutil
shutil.copy2(src / "third_party/utf8_range/LICENSE", notice / "utf8_range-LICENSE")
