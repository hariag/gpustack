# TokenFlash gateway plugins

The API serves these WebAssembly extensions at `/wasm-plugins`. The Go workspace
contains the twelve controller-managed extensions from release 0.7.5, adapted
for the TokenFlash package names, routes, headers, consumer IDs and configuration.
The controller, API server, worker and gateway must be upgraded together.

Rebuild from the repository root with Go 1.24.12 and Python 3.11 or newer.

```sh
./gateway-plugins/build.sh
git diff --stat -- tokenflash_higress_plugins
for module in gateway-plugins/extensions/*/go.mod; do
    (cd "$(dirname "$module")" && go test -timeout 60m ./...) || exit 1
done
```

The build uses the version of each extension declared in its VERSION file,
checks the release manifest, and replaces the binaries only after all builds
succeed. The three unrelated extensions for statistics, data masking and
transformation remain at their packaged versions. See the repository LICENSE
for attribution. A Python wheel includes the compiled plugins and requires
neither Go nor a plugin download at startup.
