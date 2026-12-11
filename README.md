# Lumina Packages

Lumina is a Pacman-compatible repository of native tools and libraries for Android (Bionic), intended for application-owned installation roots.

**[Browse the package catalog](https://kudopixel.github.io/lumina-packages-v2/)** · [API reference](https://kudopixel.github.io/lumina-packages-v2/docs/api/) · [Published packages](https://github.com/KudoPixel/lumina-packages-v2/releases)

## Repository

Target profiles cover AArch64 (arm64-v8a), x86_64 and ARMv7 (armeabi-v7a) with Android API 28 and Bionic. Package availability varies by profile. Packages include executable tools, shared libraries and development toolchains, with detached signatures and standard Pacman indexes.

```ini
[lumina]
Server = https://github.com/KudoPixel/lumina-packages-v2/releases/download/$arch
```

The architecture release contains the signed bootstrap archive, package archives, repository indexes and signing public key. Establish the signing fingerprint through a trusted distribution channel before installation.

## Development

Package recipes reside in `packages/`, target profiles in `profiles/` and shared build utilities in `scripts/`. See the [repository contract](docs/CONTRACT.md) for build, publication and installation conventions.
