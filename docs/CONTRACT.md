# Lumina Packages — repository contract v1
Status: normative; initial Android port experimental until device tests pass.

## Scope and boundaries
Lumina builds and distributes native Android/Bionic packages. Target artifacts are built from verified source archives using the declared toolchain profile. External patches must have recorded provenance and compatible licensing. CI orchestration, recipes, target profiles, packaging and publication have separate interfaces. Generated artifacts, credentials and build directories are excluded from version control.

## Target profiles
Initial profile: aarch64, arm64-v8a, aarch64-linux-android, API 28 (native glob requires API 28), Android NDK r27d, Bionic. API level is not targetSdk. Future profiles must be explicit. Runtime is confined to host application-owned storage and supported execution mechanisms. Never mix incompatible ABIs or libc. Paths in archives are relative to the installation root: bin/, lib/, include/, share/, etc/, var/. No Android app ID or host build path in production payload. Resolve paths from runtime configuration or executable location. No root or system directory modifications. Verify relocation in two independent roots.

## Recipe and engine
Each build group has packages/<name>/recipe.json with schema, version, source URLs and SHA-256, build adapter, dependencies and outputs. profiles/ owns ABI/NDK/API, scripts/ owns common orchestration, adapters/ owns build-system integration. Source downloads must be checked before unpacking. Each recipe installs to a fresh staging directory; no writes outside work area. Native build tools are separate from target artifacts. Build output includes package archives, source lock/provenance, license notices and checksums. A changed payload requires a new pkgrel or pkgver. Package metadata follows native Pacman format, not a private client protocol.

## Package layout
Use .pkg.tar.zst with .PKGINFO, .MTREE and relative payload. Package names are lowercase; pkgver/pkgrel follow Pacman semantics. Declare runtime dependencies accurately; static dependencies are recorded in build provenance rather than listed as install dependencies. Never overwrite immutable versioned assets. Split packages when needed for independent updates. Host-side repo-add generates indexes; target Pacman is itself a normal package.

## Repository and release transport
Stable repo name lumina; release tag lumina-$arch. Pages publishes only lumina.db, lumina.files, detached signatures and informational files under packages/$arch. Release hosts package archives and detached package signatures. Standard config:
```ini
[lumina]
Server = https://kudopixel.github.io/lumina-packages-v2/packages/$arch
CacheServer = https://github.com/KudoPixel/lumina-packages-v2/releases/download/$repo-$arch
```
CacheServer is tried for packages, not databases. No custom per-package URLs, client API tokens or custom downloader. Experimental builds are CI artifacts until validated; preview publication uses repo name lumina-preview and tag lumina-preview-$arch, same transport. Do not mix preview and stable. Keep old referenced assets; split repos before the asset limit. Pages publishes only after release assets are available; index and signature must be from one generation.

## Trust
Build jobs are read-only. Publication is a separately authorized job, using a protected OpenPGP signing key (GPG_PRIVATE_KEY, GPG_PASSPHRASE and GPG_FINGERPRINT Actions secrets). Verify the expected fingerprint, sign packages and indexes, fail closed on missing credentials. Clients must receive public-key fingerprint through an independently trusted host channel. Never disable signature checks for a published repository. Do not promote an unverified Android port. Record source provenance and provide corresponding source and applicable licenses.

## Bootstrap and acceptance
Phase 1: cross-compile Pacman with TLS and GPGME, create package and host-generated index in CI; check ELF, archive metadata, source hashes. Phase 2: complete GnuPG runtime, trust configuration, local database initialization and app-root path handling. Phase 3: device test TLS, signed sync, install/remove, upgrade including Pacman itself, recovery and two-root relocation. No public preview until phase 2 and device acceptance are explicitly confirmed. No stable promotion until all tests pass. Build success alone does not establish Android runtime compatibility.
