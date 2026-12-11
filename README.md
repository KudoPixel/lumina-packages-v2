# Lumina Packages

Lumina is a Pacman-compatible repository of native tools and libraries for Android (Bionic), intended for application-owned installation roots.

**[Browse the package catalog](https://kudopixel.github.io/lumina-packages-v2/)** · [API reference](https://kudopixel.github.io/lumina-packages-v2/docs/api/) · [Published packages](https://github.com/KudoPixel/lumina-packages-v2/releases/tag/aarch64)

## Repository

The current target is AArch64 (arm64-v8a), Android API 28 and Bionic. Packages include executable tools, shared libraries and development toolchains, with detached signatures and standard Pacman indexes.

```ini
[lumina]
Server = https://github.com/KudoPixel/lumina-packages-v2/releases/download/$arch
```

The architecture release contains the signed bootstrap archive, package archives, repository indexes and signing public key. Establish the signing fingerprint through a trusted distribution channel before installation.

## Development

Package recipes reside in `packages/`, target profiles in `profiles/` and shared build utilities in `scripts/`. See the [repository contract](docs/CONTRACT.md) for build, publication and installation conventions.
