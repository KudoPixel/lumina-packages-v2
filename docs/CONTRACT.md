# Lumina Packages — repository contract v2

## Build
Lumina distributes native Android/Bionic packages. Target profiles define ABI, API, pinned NDK and system libraries. Each package has a directory under packages/ containing recipe.json, source versions and SHA-256 hashes, metadata, build options and an optional custom build.py. Shared build and packaging logic belongs in scripts/. Build source groups in isolated work directories; a recipe may define multiple outputs, each with its own name, version, description and runtime dependencies. Build dependencies are ordered by recipe and staged separately from output payloads; published build inputs are signature-verified. Generic CMake and Autotools adapters are available; specialized builds use a recipe-local adapter. Runtime dependency names use Pacman metadata.

## Package format
Archives use .pkg.tar.zst, .PKGINFO, .MTREE and .BUILDINFO. Payload paths are relative to the installation root. ELF objects must target the profile architecture and use compatible libraries. Record source provenance and include applicable license notices. Increment pkgrel when the package payload changes; increment pkgver for upstream updates. Published versioned package files and their detached signatures are immutable.

## Repository
Each architecture has a GitHub Release tagged with its architecture name. The release holds packages, detached signatures, lumina.db, lumina.files, their signatures and the public signing key. There is one repository named lumina.

```ini
[lumina]
Server = https://github.com/KudoPixel/lumina-packages-v2/releases/download/$arch
```

Use the standard Pacman protocol. Repository indexes are generated with repo-add from signed packages, selecting the newest version of each package. Index files are replaceable; versioned package assets are not. Publish package assets before replacing indexes.

## CI and trust
A push selects changed recipes and unpublished dependencies or affected unpublished dependents; shared build changes select all unpublished recipes. Manual dispatch selects named recipes/packages (comma or space separated), or all unpublished versions when empty. Each recipe has independent build and publish jobs; dependent recipes wait for their required publishers, while independent recipes continue after other failures. Run `python3 scripts/generate-workflow.py` after adding a recipe or changing its dependency graph. Source archives, pinned NDK archive, ccache objects and successful package archives use GitHub Actions caches. Package cache keys cover the recipe, dependency recipes, target profile and shared build scripts. Successful candidates are cached before publication. The publish job serializes repository writes using GitHub concurrency with queue: max; the architecture currently uses the legacy lumina-main group to avoid racing an older workflow. Published versions are skipped; increment pkgrel for a changed payload. A manual dispatch can repair an uploaded package missing from the index without recompilation. Publication uses GPG_PRIVATE_KEY, GPG_PASSPHRASE and GPG_FINGERPRINT; validate the signing fingerprint and signatures. The default client signature policy requires repository package signatures; database and local package signatures are optional. The public key fingerprint must be established through a trusted distribution channel.

## Installation
The signed lumina-bootstrap.tar.zst contains Pacman and its runtime dependency closure with a native Pacman local database. Extract it into a fresh application-owned directory. Existing manually extracted monolithic installations should bootstrap into a new directory to avoid unowned file conflicts. Pacman ships with the default Lumina repository configuration. Executable-relative paths locate the installation root, configuration, database, cache and keyring. The installation remains in application-owned storage.

## Native C toolchain
Install clang to obtain LLVM, LLD, the API 28 Android sysroot, compiler builtins and the shared C++ runtime. The first target is AArch64. GNU Make, Ninja and pkgconf are separate optional packages. The sysroot and builtins are taken from the profile's pinned NDK, while LLVM/Clang/LLD are built from their shared upstream source. CMake, Git and Python are independent native developer tools. CPython uses a matching host interpreter for cross-build code generation; SQLite, libffi, Expat, XZ and bzip2 are independently versioned packages. The initial Python recipe targets CLI scripting with SSL, ctypes, SQLite and compression support; GUI, readline, curses and pip installation are deferred. Git initially provides the core CLI and HTTPS transport (SSH needs an external client); optional GUI, Perl and Rust components are disabled.
