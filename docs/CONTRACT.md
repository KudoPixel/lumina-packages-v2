# Lumina Packages — repository contract v2

Lumina distributes native Android tools and libraries for application-owned installation roots. The repository uses the Pacman package format, dependency model and repository protocol.

## Target profiles

Profiles in `profiles/` define the package architecture, Android ABI, compiler and sysroot triples, ELF identity, minimum API level, libc, pinned NDK and permitted system libraries. Toolchain-specific target identifiers are also defined by the profile. The Android profiles target API 28 with Bionic and NDK r27d.

## Recipes and build inputs

Each package base has a directory under `packages/` with a `recipe.json` manifest. The manifest defines its version, package revision, supported target profiles (`profiles`), metadata, licenses, source inputs, dependencies and outputs. A recipe may produce multiple independently installable packages. Output-specific metadata overrides the base manifest. Dependencies identify packages; build scheduling resolves their owning recipes and transitive dependency closure.

Upstream archives use pinned versions and cryptographic checksums. Imported port files use a pinned upstream revision and Git blob hashes. Recipe-local source files, patches and custom build adapters form part of the build input. Shared adapters and packaging utilities reside in `scripts/`; additional shared inputs are declared through `build_inputs`.

Builds use isolated source, dependency, staging and output directories. Published build dependencies are signature-verified and extracted into a separate dependency root. Host tools and target objects use their respective toolchains. Standard CMake and Autotools adapters and recipe-local Python adapters provide the build interface.

## Package format and installation

Packages use `.pkg.tar.zst` archives containing `.PKGINFO`, `.BUILDINFO` and `.MTREE`. Payload paths are relative to the installation root. Native objects must match the target ABI and resolve their ELF dependencies through the declared package closure or permitted system libraries. Embedded-target objects are admitted through explicit `target_artifacts` declarations. Symlinks must resolve within the package or its declared dependency closure. Packages include applicable license notices and source provenance.

Installations use application-owned storage. Executable and library paths, package configuration and package-manager state are resolved relative to the installation root where supported by the corresponding tools. The signed `lumina-bootstrap.tar.gz` archive provides Pacman, its runtime dependency closure and a populated native local package database; extract it into a fresh installation root.

Increment `version` for upstream releases and `pkgrel` for changes to the payload of an existing version. A published package filename and its detached signature are immutable.

## Repository and trust

Each architecture uses a GitHub Release tagged with its architecture name. The repository name is `lumina`.

```ini
[lumina]
Server = https://github.com/KudoPixel/lumina-packages-v2/releases/download/$arch
```

Release assets include package archives, detached signatures, `lumina.db`, `lumina.files`, their signatures, the signing public key and the signed bootstrap archive. The indexes contain the newest available signed version of each package.

Publication validates candidate checksums, package identity, architecture and build key. Packages and signatures are uploaded before indexes are regenerated with `repo-add`. The publisher verifies signed assets and replaces the repository indexes and bootstrap artifacts. Publication jobs serialize writes through a separate concurrency group for each target profile. The Publish Bootstrap workflow independently regenerates and signs the gzip bootstrap from the signed package index and its verified Pacman dependency closure.

Signing uses the configured GPG private key, passphrase and expected fingerprint. The repository public key is published once and verified against the configured fingerprint on subsequent publications. The bootstrap client requires repository package signatures; database and local package signatures are optional under its default policy. Establish the signing fingerprint through a trusted distribution channel.

## Build planning and publication recovery

For each target profile, the planner resolves its supported recipe catalog against uploaded package archives, detached signatures and repository index entries. A recipe is pending if any current output is missing its archive, signature or index entry.

Pushes select pending changed recipes, their pending dependencies and affected pending dependents. Changes to shared scripts, profiles or package build workflows (`build.yml` and `recipe.yml`) select all pending recipes. Manual dispatch selects all target profiles or a single profile and accepts comma- or space-separated recipe or package names; an empty package selection processes all pending recipes.

On automatic runs, additional pending recipes with complete signed assets, a matching successful build receipt or an exact successful package cache are eligible for publication recovery. A recovery recipe is selected only when its pending dependencies are selected for build or recovery. Named manual dispatches retain their explicit scope.

The independent `build-state` Git branch stores successful build receipts at `{profile}/{recipe}.json`. Each receipt identifies the profile and recipe and contains the set of successful build keys. Validated package candidates are recorded before publication. Receipt updates merge successful keys and use non-forced Git pushes with bounded retries to preserve concurrent updates.

Every selected recipe has a build job and a publication job. The build job restores an exact package cache when available and checks current release assets. Missing package archives or signatures require a candidate; when the cache is absent, the selected recipe builds a new candidate. Complete signed assets can be indexed without compilation. Cache retention does not determine whether a recorded successful build remains eligible for publication recovery.

Package cache keys follow `packages-v1-{profile}-{recipe}-{build_key}`. The build key covers the recipe, transitive dependency recipes, target profile and shared build inputs. Successful candidates are cached before publication and transferred to the publisher as workflow artifacts. Source archives, NDK archives and compiler objects use separate caches. Compiler caches may retain objects from unsuccessful builds; only successful package candidates qualify for publication recovery.

Dependencies must complete publication before selected dependents proceed. The Pacman recipe establishes the signed bootstrap closure before other recipes publish to a new architecture repository. Independent recipes can build and publish despite failures elsewhere in the graph.

The `Build and publish Lumina` workflow resolves the selected recipe/profile pairs at runtime. Its scheduler dispatches the shared recipe workflow for ready pairs, with the planned source commit and build key, and releases dependents only after successful publication. All ready recipe/profile pairs are dispatched, with execution capacity managed by GitHub Actions. Build coordinators are queued; publications retain their per-profile serialization. The coordinator completes after its selected runs finish, reporting unsuccessful and blocked recipes. The scheduling window is bounded by the hosted runner lifetime; interrupted or timed-out builds can resume through normal planning and publication recovery. Adding recipes or changing dependencies requires only recipe changes.

## Public catalog

The website is generated from the signed Pacman indexes in each published architecture release. Package metadata and file listings represent the published repository snapshot, independently of recipe versions and build state. The generator verifies the index signatures against the configured signing fingerprint, checks index consistency and confirms the referenced release assets before generating HTML and JSON.

Website source resides in `website/`. Its independent workflow runs after completion of the package build workflow, on website changes, on manual dispatch and daily reconciliation. The site is regenerated in full and deployed as a GitHub Pages artifact. Package build and publication jobs have no dependency on the catalog.

The public read-only API uses `api/v1/search-index.json` for discovery and `api/v1/packages/{architecture}/{name}.json` for exact package lookup. Returned paths are relative to the site root. Package metadata, HTML pages and file lists are generated from the same snapshot. The API reference defines the public response fields.

## Runtime validation

The independent validation workflow reads the signed x86_64 repository snapshot after package or bootstrap workflow completion, on validation input changes and on manual dispatch. Smoke tests are defined by output package in `validation/smoke.json` as command argument arrays with expected exit codes (default zero), optional exact trimmed stdout and timeouts (default 60 seconds). Optional test packages extend the installed runtime dependency closure. Small text fixtures support compilation and build-tool commands. Library probes load a package-owned shared object or verify a static archive header; archive and resource probes inspect representative package-owned files selected from the signed file index.

Validation uses one hardware-accelerated Android API 28 x86_64 emulator and a debuggable instrumentation APK. Each test clears application data, downloads the signed bootstrap and required archives over HTTPS, verifies their content against the host-verified release snapshot and extracts the bootstrap into application-private storage. Native Pacman verifies package signatures and installs the runtime dependency closure. Commands execute under the application UID in its private installation root and working directory. The SDK, compiled validation APK and clean pre-installation AVD snapshot use independent caches.

The independent `validation-state` branch stores the latest result per architecture and package. The validation key covers the tested package, installed dependency and bootstrap package digests, test definition and execution environment. Matching successful results are skipped; failed, missing or changed results are selected for validation. Infrastructure errors are recorded separately from package failures. Validation does not modify package archives, release indexes or build receipts.
