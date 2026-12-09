# Lumina Packages — contract v1

Status: normative architecture; initial build adapter experimental.

## Scope
Lumina distributes native Android/Bionic packages with stock Pacman and libalpm. Recipes, target profiles, validation, package metadata and publication are independent of the underlying build engine. Use upstream source, pinned revisions, verified hashes and narrowly scoped patches. Preserve licenses and source provenance. Do not commit binaries or secrets.

## Target and installation ABI
Initial architecture: aarch64; Android Bionic. Future architectures require distinct profiles. Record minimum Android API, NDK, ABI, libc, prefix and source revision. Do not mix incompatible profiles. The portable profile uses an application-owned installation root with bin/, lib/, include/, share/, etc/, var/lib/pacman/ and var/cache/pacman/pkg/. Runtime paths must resolve relative to that root or explicit host configuration. No root or changes to system directories. Validate at two independent roots before claiming portability. The initial Termux source adapter uses a fixed build prefix and is experimental, not portable. Never distribute such packages under the portable channel.

## Recipe interface
Each build group has packages/<name>/recipe.json describing schema, adapter, upstream revision, build targets and output profile. Adapters accept a recipe, profile and output directory, build from source and emit standard package archives. Record actual source revision, target and SHA256 hashes. Dependency and file ownership metadata must be native Pacman metadata. A shared build may emit multiple packages. Package names are lowercase; use pkgver/pkgrel; changed payloads require new versions. Never silently overwrite a versioned package.

## Repository protocol
Use standard Pacman archives (.pkg.tar.zst or supported compression), repo-add indexes and OpenPGP signatures. Portable channel name: lumina. Public release tag: lumina-$arch. Server uses GitHub Releases /releases/download/$repo-$arch. The experimental profile uses immutable snapshot tags that identify the app ID, architecture and source revision. No custom URL protocol, GitHub Pages or client GitHub API. Retain referenced assets, and split channels before reaching the GitHub asset limit.

## Trust and publishing
Build and publish are separate jobs. Build jobs have read-only permissions. Publish requires explicit authorization and a trusted signing key, signs packages and database, and uploads packages before indexes. Never publish unsigned packages. The public key fingerprint must be obtained independently through a trusted channel. Stable index replacement is not atomic: clients must fail closed on signature mismatch and retry. Do not replace an immutable snapshot. Record provenance and preserve upstream licenses.

## Bootstrap
Pacman is itself a normal package. The bootstrap must seed executable, shared libraries, config, trust store and installed-package database consistently. Extracting packages alone does not register them. The first milestone is source builds, package metadata validation and repository index generation. Standalone bootstrap, self-update, relocation and device validation are subsequent gates.

## Acceptance
Verify archive metadata, dependency closure, target ELF, source provenance, signatures and file ownership. Device tests: launch, TLS download, signed install/remove, upgrade, interruption recovery, and two-root relocation. Build success does not prove runtime compatibility. No stable promotion until these tests pass.
