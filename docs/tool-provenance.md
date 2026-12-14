# Building and qualifying Nest tools

Build the entire tool from source in Nest, including compilers, runtimes and dependencies. The same rule applies to a one-off experiment, a CI candidate and a delegated qualification. Include it in the handoff. Use upstream source and verified Nest-built cache artifacts only. Do not substitute third-party binaries, prebuilt images, downloaded private toolchains or cached copies of them. Deploying an upstream infrastructure distribution is a separate operation.

Record the Nest builder digest, source revisions, actual compiler and runtime paths, package receipts and resulting binary metadata. A Stage1 label alone is not proof. Start with empty binary caches unless their Nest provenance is known. If an input is missing, build it through Nest or select compatible maintained source. Never lower a module requirement to make it pass.

## Go

Set `GOTOOLCHAIN=local` before the first Go command. Use `files/build/nest-go` instead of a bare `go` for qualification. For example, from this checkout with a verified local Stage1 image digest in `STAGE1` and a Go source tree in `SOURCE`:

```sh
podman run --rm --pull=never --env=GOTOOLCHAIN=local \
  -v "$PWD/files/build/nest-go:/usr/local/bin/nest-go:ro" \
  -v "$SOURCE:/src:ro" -w /src "$STAGE1" bash -ec '
    readlink -f "$(command -v go)"
    nest-go env GOTOOLCHAIN GOVERSION GOROOT GOTOOLDIR
    nest-go build -o /tmp/probe .
    nest-go version -m /tmp/probe
  '
```

Use a main package for this example. Review nested build scripts too. Keep normal source module resolution and CPU parallelism. If Go is too old, update the managed package or change source versions. Do not enable automatic switching or point PATH or GOROOT at a cached SDK.

The launcher checks the selected driver, compiler, assembler and linker against the installed `dev-lang/go` file list and checksums before building. That detects accidental substitution, not forgery of the package database. It assumes a trusted Nest root and package store. CI exercises the launcher with a real build, a future module, a local proxy and a decoy cached toolchain. The Eyrie control build uses it directly.

## Enforcement boundaries

The stage and tool plans set the container environment explicitly. Podman defaults cover new ad hoc containers on managed hosts; they do not change running containers, republish old images or prevent an explicit environment override. The recipe check catches literal selector overrides in this repository, not arbitrary generated commands or external repositories. Use the launcher even with a configured host. Portage and general build scripts get defaults, not a sandbox.

For other languages, check Cargo build scripts and native dependencies (including Gufo), Python wheels and virtual environments, npm install hooks and native addons, and CMake downloads. Lockfiles alone do not prove binary origin. At the shared tool build boundary, prefer Nest-only artifact stores, clean per-build executable caches, package ownership checks and a recorded input manifest before publication. These are review requirements, not automated non-Go enforcement.
