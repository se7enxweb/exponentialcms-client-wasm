# exponentialcms-client-wasm (WebAssembly, WASI 0.2)

The [Exponential](https://github.com/se7enxweb/exponential) content REST API client (`/api/content/v1`) as a
WebAssembly component: one `.wasm` file for every runtime that speaks the WebAssembly component model and WASI 0.2
(wasmtime, Node.js and browsers through jco, Spin, wasmCloud ...). It is built from the Rust client
[exponentialcms-client](https://crates.io/crates/exponentialcms-client) for the target `wasm32-wasip2` and sends its
requests through `wasi:http/outgoing-handler`, so the host decides how (and whether) the component reaches the
network.

The world `exponential:client/client` ([wit/world.wit](wit/world.wit)) exports one function per read operation of the
kernel's core contract, the OpenAPI 3.1 document every installation serves at `/api/openapi.json` and the kernel
keeps as `share/api/exponential-core.openapi.json` (copied to `schema/`, with its source commit and schema hash in
`schema/SOURCE.json`):

| Function | Operation |
|---|---|
| `get-version(config)` | `GET /version` |
| `list-classes(config)`, `get-class(config, identifier)` | `GET /classes`, `GET /classes/{identifier}` |
| `get-content(config, content-id, options)` | `GET /content/{contentId}` |
| `get-content-by-remote-id(config, remote-id, options)` | `GET /content/remote/{remoteId}` |
| `get-location(config, location-id, options)` | `GET /locations/{locationId}` |
| `list-children(config, location-id, options)` | `GET /locations/{locationId}/children` |
| `resolve-path(config, path, options)` | `GET /resolve` |
| `search(config, q, options)` | `GET /search` |
| `get-open-api-document(config)` | `GET /openapi.json` |

- `config` is the installation: `base-url` (`https://www.example.com/api/content/v1`), and optionally `language`,
  `image-aliases`, `token` (a personal API key `expk_...` or an OAuth2 access token, sent as `Authorization: Bearer`;
  without one the requests run as the anonymous user), `user-agent` and `timeout-ms` (30000).
- `options` is a record of the operation's optional parameters (`lang`, `image-aliases`, `limit`, `offset`, `cursor`,
  `sort`, `order`, `class`, `depth`, `parent-location-id`, `if-none-match`), each an `option`.
- A function gives `result<answer, error>`. An `answer` is the JSON document (`body`, checked against the serde type
  of the Rust client before it is given) with `status`, `etag`, `schema-hash` (`X-Exponential-Schema`),
  `cache-tags` and `request-id`. An `error` is `api(problem)` with the RFC 9457 problem details (`status`, `code`,
  `title`, `detail`, `request-id`, `retry-after`), `status(http-status)` for an error answer without them,
  `not-modified(etag)` for 304 to `if-none-match`, `transport`, `decode` or `invalid-config`.

Nothing in `wit/world.wit` and `src/operations.rs` is written by hand: `scripts/generate.sh` generates them from the
contract, and CI fails when the committed files differ from what the contract generates. The Contract workflow takes
the kernel's current contract every day, validates it as OpenAPI 3.1, regenerates them and opens a pull request.

## Get it

Each release carries the component, its WIT and SHA-256 sums:

```sh
curl -fLO https://github.com/se7enxweb/exponentialcms-client-wasm/releases/download/v0.0.1/exponentialcms-client-0.0.1.wasm
```

The same component is an OCI artifact on the GitHub Container Registry (the Wasm OCI format of the CNCF TAG Runtime):

```sh
wkg oci pull ghcr.io/se7enxweb/exponentialcms-client-wasm:0.0.1 -o exponentialcms-client.wasm
# or: oras pull ghcr.io/se7enxweb/exponentialcms-client-wasm:0.0.1
```

`wasm-tools component wit exponentialcms-client.wasm` prints the world it exports and the WASI interfaces it
imports (`wasi:http/outgoing-handler@0.2`, `wasi:cli`, `wasi:io`, `wasi:clocks`, `wasi:random`).

## wasmtime

Every function can be called from the command line with `--invoke` and WAVE arguments; `-S http` gives the component
outgoing HTTP:

```sh
wasmtime run -S http --invoke \
  'get-version({base-url: "https://www.example.com/api/content/v1"})' exponentialcms-client-0.0.1.wasm

wasmtime run -S http --invoke \
  'list-children({base-url: "https://www.example.com/api/content/v1", language: some("eng-GB")}, 2, {limit: some(10), sort: some(published), order: some(desc)})' \
  exponentialcms-client-0.0.1.wasm
```

From a Rust host, `wasmtime::component::bindgen!` on [wit/world.wit](wit/world.wit) with `wasmtime-wasi-http`
linked in gives typed calls of the same functions.

## Node.js and the browser (jco)

[jco](https://github.com/bytecodealliance/jco) transpiles the component into an ES module; the WASI imports come from
`@bytecodealliance/preview2-shim` (Node.js and browsers):

```sh
npm install @bytecodealliance/jco @bytecodealliance/preview2-shim
npx jco transpile exponentialcms-client-0.0.1.wasm -o exponentialcms-client --name exponentialcms-client
```

```js
import { getVersion, listChildren } from './exponentialcms-client/exponentialcms-client.js';

const config = { baseUrl: 'https://www.example.com/api/content/v1', language: 'eng-GB' };
console.log(JSON.parse(getVersion(config).body).kernel);

try {
  const page = JSON.parse(listChildren(config, 2, { limit: 10, sort: 'published' }).body);
  for (const item of page.items) console.log(item.id, item.name);
} catch (error) {
  // a ComponentError: error.payload is { tag: 'api', val: { status, code, title, detail, ... } } and so on
  console.error(error.payload);
}
```

Records are objects with camelCase keys, an `option` is a value or `undefined`, an enum is its name as a string and
an `error` is thrown as `ComponentError` with the variant in `payload`. In a browser the shim sends the requests
with synchronous `XMLHttpRequest`, so the installation must allow the page's origin (CORS); call the component from
a Web Worker to keep the page responsive. For plain JavaScript without WebAssembly there is the
[TypeScript client](https://github.com/se7enxweb/exponentialcms-client-typescript).

## Spin (Fermyon)

A Spin HTTP component (in any language with component-model bindings) imports the world's functions after
composing it with this component. Generate the bindings from [wit/world.wit](wit/world.wit), then plug the client
into the app's component with [WAC](https://github.com/bytecodealliance/wac):

```sh
wac plug my-app.wasm --plug exponentialcms-client-0.0.1.wasm -o my-app-composed.wasm
```

and point `spin.toml` at the composed file, allowing the installation as an outbound host:

```toml
[component.my-app]
source = "my-app-composed.wasm"
allowed_outbound_hosts = ["https://www.example.com"]
```

Spin answers `wasi:http/outgoing-handler` itself and refuses any host not in `allowed_outbound_hosts`.

## wasmCloud

wasmCloud runs components from OCI references, so the artifact on ghcr.io can be used directly. Compose it into
your component as above (`wac plug`) or keep it as its own component linked through the WIT interface, and give the
component the HTTP client capability in the application manifest (wadm):

```yaml
spec:
  components:
    - name: my-app
      type: component
      properties:
        image: ghcr.io/my-org/my-app-composed:0.1.0
      traits:
        - type: link
          properties:
            target:
              name: httpclient
            namespace: wasi
            package: http
            interfaces: [outgoing-handler]
    - name: httpclient
      type: capability
      properties:
        image: ghcr.io/wasmcloud/http-client:<version>   # the current release of the provider
```

The wasmCloud HTTP client provider answers `wasi:http/outgoing-handler` for the composed component (the manifest
format of wadm in wasmCloud 1.x).

## Build

CI builds and tests everything; to build locally you need Rust with the `wasm32-wasip2` target and
[wasm-tools](https://github.com/bytecodealliance/wasm-tools):

```sh
rustup target add wasm32-wasip2
scripts/build.sh                                        # dist/exponentialcms-client.wasm, checked with wasm-tools
cargo test                                              # the functions natively, with a recording transport
python3 tests/mock_server.py 8765 & tests/wasmtime.sh dist/exponentialcms-client.wasm 8765
```

The cargo feature `wasi-http` (default) is the transport; without it the component builds but answers every call
with `error::transport`. The component checks each answer against the types of the Rust client of the same
contract: a test fails when the schema hash of `schema/` differs from the one `exponentialcms-client` was generated
from.

## Your own classes

The component covers the kernel's core contract: the operations every installation has. A class's content comes as
the JSON of `Content`, its fields keyed by the attribute identifier; read them with the JSON tools of the host
language, or generate typed code of your site's own classes from its `https://www.example.com/api/openapi.json`
with one of the other clients.

## Other clients

The same contract, generated for other platforms. The contract itself is described in the
[headless guides](https://github.com/se7enxweb/exponential/tree/main/doc/eng-us/headless) and on
[eZpedia](https://ezpedia.exponential.earth/en/exp/headless).

- **TypeScript**: typed client for browsers, Node.js and edge runtimes. `npm install @exponentialcms/client-typescript` from [npm](https://www.npmjs.com/package/@exponentialcms/client-typescript), source [exponentialcms-client-typescript](https://github.com/se7enxweb/exponentialcms-client-typescript).
- **Dart and Flutter**: client for Dart and Flutter apps on every Flutter platform. `dart pub add exponentialcms_client` from [pub.dev](https://pub.dev/packages/exponentialcms_client), source [exponentialcms-client-dart](https://github.com/se7enxweb/exponentialcms-client-dart).
- **PHP**: client for PHP applications. `composer require se7enxweb/exponentialcms-client-php` from [Packagist](https://packagist.org/packages/se7enxweb/exponentialcms-client-php), source [exponentialcms-client-php](https://github.com/se7enxweb/exponentialcms-client-php).
- **Python**: client for Python, also from PyQt and PyGObject applications. `pip install exponentialcms-client` from [PyPI](https://pypi.org/project/exponentialcms-client/), source [exponentialcms-client-python](https://github.com/se7enxweb/exponentialcms-client-python).
- **Swift and Objective-C**: Swift package for Linux and Apple platforms, with an Objective-C bridge and SwiftUI examples. `.package(url: "https://github.com/se7enxweb/exponentialcms-client-swift.git", from: "0.0.2")` from [Swift Package Index](https://swiftpackageindex.com/se7enxweb/exponentialcms-client-swift), source [exponentialcms-client-swift](https://github.com/se7enxweb/exponentialcms-client-swift).
- **.NET (C#)**: client for .NET 8 and .NET Standard 2.0 (.NET Framework 4.6.2+, Unity, MAUI). `dotnet add package ExponentialCMS.Client` from [NuGet](https://www.nuget.org/packages/ExponentialCMS.Client), source [exponentialcms-client-dotnet](https://github.com/se7enxweb/exponentialcms-client-dotnet).
- **PowerShell**: module on the .NET client for Windows PowerShell 5.1 and PowerShell 7. `Install-Module ExponentialCMS` from [PowerShell Gallery](https://www.powershellgallery.com/packages/ExponentialCMS), source [exponentialcms-powershell](https://github.com/se7enxweb/exponentialcms-powershell).
- **Rust**: async client on reqwest and Tokio, with an optional blocking feature ([docs.rs](https://docs.rs/exponentialcms-client/0.0.1/exponentialcms_client/)). `cargo add exponentialcms-client` from [crates.io](https://crates.io/crates/exponentialcms-client), source [exponentialcms-client-rust](https://github.com/se7enxweb/exponentialcms-client-rust).
- **Go**: client on the standard library's net/http. `go get github.com/se7enxweb/exponentialcms-client-go@v0.0.1` from [pkg.go.dev](https://pkg.go.dev/github.com/se7enxweb/exponentialcms-client-go), source [exponentialcms-client-go](https://github.com/se7enxweb/exponentialcms-client-go).
- **Zig**: native client on std.http.Client and std.json for Zig 0.17 and 0.16. `zig fetch --save git+https://github.com/se7enxweb/exponentialcms-client-zig#v0.0.1` from [GitHub releases](https://github.com/se7enxweb/exponentialcms-client-zig/releases), source [exponentialcms-client-zig](https://github.com/se7enxweb/exponentialcms-client-zig).
- **WebAssembly (WASI)** (this repo): WASI 0.2 component built from the Rust client on wasi-http, for wasmtime, jco (Node.js and browsers), Spin and wasmCloud. `wkg oci pull ghcr.io/se7enxweb/exponentialcms-client-wasm:0.0.1` from [GitHub Container Registry](https://github.com/se7enxweb/exponentialcms-client-wasm/pkgs/container/exponentialcms-client-wasm), source [exponentialcms-client-wasm](https://github.com/se7enxweb/exponentialcms-client-wasm).
- **Kotlin and Java**: client for Android (API 24+) and the JVM (11+). `implementation("earth.exponential:exponentialcms-client:0.0.1")` from [Maven Central](https://central.sonatype.com/artifact/earth.exponential/exponentialcms-client), source [exponentialcms-client-kotlin](https://github.com/se7enxweb/exponentialcms-client-kotlin).
- **Java**: pure Java client for Java 11+ on java.net.http and Jackson, synchronous and CompletableFuture, with a JPMS module. `implementation("earth.exponential:exponentialcms-client-java:0.0.1")` from [Maven Central](https://central.sonatype.com/artifact/earth.exponential/exponentialcms-client-java), source [exponentialcms-client-java](https://github.com/se7enxweb/exponentialcms-client-java).
- **Ruby**: client for Ruby 3.1+ on Faraday 2. `gem install exponentialcms-client` from [RubyGems](https://rubygems.org/gems/exponentialcms-client), source [exponentialcms-client-ruby](https://github.com/se7enxweb/exponentialcms-client-ruby).
- **Elixir and Erlang**: client on Req and Finch with Telemetry events, and the module exponentialcms for Erlang and rebar3. `{:exponentialcms_client, "~> 0.0.1"}` from [Hex](https://hex.pm/packages/exponentialcms_client), source [exponentialcms-client-elixir](https://github.com/se7enxweb/exponentialcms-client-elixir).
- **Lua**: client for Lua 5.1 to 5.4 and LuaJIT, on OpenResty (lua-resty-http), LuaSocket and Neovim. From [GitHub releases](https://github.com/se7enxweb/exponentialcms-client-lua/releases), source [exponentialcms-client-lua](https://github.com/se7enxweb/exponentialcms-client-lua).
- **Perl**: CPAN distribution for Perl 5.16 and later, on HTTP::Tiny, LWP or Mojo::UserAgent. From [GitHub releases](https://github.com/se7enxweb/exponentialcms-client-perl/releases), source [exponentialcms-client-perl](https://github.com/se7enxweb/exponentialcms-client-perl).
- **Tcl**: package for Tcl 8.6 and 9, on the http and tls packages. From [GitHub releases](https://github.com/se7enxweb/exponentialcms-client-tcl/releases), source [exponentialcms-client-tcl](https://github.com/se7enxweb/exponentialcms-client-tcl).
- **R**: R package on httr2, with content lists as data frames (tibbles when installed). From [GitHub releases](https://github.com/se7enxweb/exponentialcms-client-r/releases), source [exponentialcms-client-r](https://github.com/se7enxweb/exponentialcms-client-r).
- **Julia**: Julia package ExponentialCMS on HTTP.jl and JSON3, with typed results. From [GitHub releases](https://github.com/se7enxweb/exponentialcms-client-julia/releases), source [exponentialcms-client-julia](https://github.com/se7enxweb/exponentialcms-client-julia).
- **D**: DUB package on Phobos (std.net.curl, std.json) for DMD and LDC on Linux, macOS and Windows. From [GitHub releases](https://github.com/se7enxweb/exponentialcms-client-d/releases), source [exponentialcms-client-d](https://github.com/se7enxweb/exponentialcms-client-d).
- **C++/Qt**: library for KDE and other Qt 5 and Qt 6 applications, built with CMake. From [GitHub releases](https://exponential.gateway.scarf.sh/exponentialcms-client-qt/releases), source [exponentialcms-client-qt](https://github.com/se7enxweb/exponentialcms-client-qt).
- **Vala/GObject**: library for GNOME applications, built with Meson. From [GitHub releases](https://exponential.gateway.scarf.sh/exponentialcms-client-vala/releases), source [exponentialcms-client-vala](https://github.com/se7enxweb/exponentialcms-client-vala).
- **Haiku**: native C++ on the Network Kit, with a HaikuPorts recipe. From [GitHub releases](https://exponential.gateway.scarf.sh/exponentialcms-client-haiku/releases), source [exponentialcms-client-haiku](https://github.com/se7enxweb/exponentialcms-client-haiku).
- **Amiga**: C89 library for AmigaOS 3.x with HTTPS through AmiSSL, also AmigaOS 4.x and MorphOS, as LHA archives. From [GitHub releases](https://exponential.gateway.scarf.sh/exponentialcms-client-amiga/releases), source [exponentialcms-client-amiga](https://github.com/se7enxweb/exponentialcms-client-amiga).
- **C++/WinRT**: header-only client for Windows 10 1809+ desktop and packaged apps, with a vcpkg port. From [GitHub releases](https://exponential.gateway.scarf.sh/exponentialcms-client-cppwinrt/releases), source [exponentialcms-client-cppwinrt](https://github.com/se7enxweb/exponentialcms-client-cppwinrt).
- **C++**: standard C++17 library on libcurl and nlohmann/json for Linux, macOS and Windows, with a CMake package, pkg-config, a vcpkg port and a Conan recipe. From [GitHub releases](https://exponential.gateway.scarf.sh/exponentialcms-client-cpp/releases), source [exponentialcms-client-cpp](https://github.com/se7enxweb/exponentialcms-client-cpp).
- **C for Windows**: WinHTTP client from Windows 7 SP1 to 11, with a legacy build for Windows 2000 to Vista. From [GitHub releases](https://exponential.gateway.scarf.sh/exponentialcms-client-win32/releases), source [exponentialcms-client-win32](https://github.com/se7enxweb/exponentialcms-client-win32).
- **C for DOS**: client for 32-bit DOS with DJGPP and Watt-32, TLS through Mbed TLS. From [GitHub releases](https://exponential.gateway.scarf.sh/exponentialcms-client-dos/releases), source [exponentialcms-client-dos](https://github.com/se7enxweb/exponentialcms-client-dos).
- **C for POSIX and embedded systems**: libexponentialcms for Linux, the BSDs, macOS and illumos (libcurl or Mbed TLS) and for ESP-IDF, Zephyr and FreeRTOS with lwIP, with expcat and the curses reader expread; the canonical copy of the shared C core. From [GitHub releases](https://exponential.gateway.scarf.sh/exponentialcms-client-c/releases), source [exponentialcms-client-c](https://github.com/se7enxweb/exponentialcms-client-c).
- **COBOL**: batch programs on fixed-length records generated from the contract: GnuCOBOL 3.x on libexponentialcms (Linux, the BSDs, macOS, Windows) and a z/OS Enterprise COBOL set on the Client Web Enablement Toolkit (HWTHTTP, HWTJSON). From [GitHub releases](https://github.com/se7enxweb/exponentialcms-client-cobol/releases), source [exponentialcms-client-cobol](https://github.com/se7enxweb/exponentialcms-client-cobol).
- **Scala**: client for Scala 3 and 2.13 on sttp client 4 and circe, for any sttp backend (JDK HTTP client, Futures, cats-effect, ZIO). `libraryDependencies += "earth.exponential" %% "exponentialcms-client-scala" % "0.0.1"` from [Maven Central](https://central.sonatype.com/artifact/earth.exponential/exponentialcms-client-scala_3), source [exponentialcms-client-scala](https://github.com/se7enxweb/exponentialcms-client-scala).
- **Flutter example**: a reader app built on the Dart client, source [exponentialcms-example-flutter](https://github.com/se7enxweb/exponentialcms-example-flutter).
- **Swift server example**: a Vapor web server that renders a site and serves JSON for apps, built on the Swift client, source [exponential-swift-server](https://github.com/se7enxweb/exponential-swift-server).

### Tools

- **Command line and shells**: `exp`, the content tree as a file system, with an interactive shell and completion for bash, zsh and fish. `pipx install exponentialcms-cli` from [PyPI](https://pypi.org/project/exponentialcms-cli/), source [exponentialcms-cli](https://github.com/se7enxweb/exponentialcms-cli).
- **DuckDB extension**: table functions exp_children, exp_search, exp_content, exp_resolve and exp_classes, with filter pushdown, paging and secrets. From [GitHub releases](https://github.com/se7enxweb/exponentialcms-duckdb/releases), source [exponentialcms-duckdb](https://github.com/se7enxweb/exponentialcms-duckdb).
- **PostgreSQL foreign data wrapper**: foreign tables exp_locations, exp_content and exp_search, IMPORT FOREIGN SCHEMA per content class, qual and LIMIT pushdown. From [GitHub releases](https://github.com/se7enxweb/exponentialcms-pg-fdw/releases), source [exponentialcms-pg-fdw](https://github.com/se7enxweb/exponentialcms-pg-fdw).

<img referrerpolicy="no-referrer-when-downgrade" src="https://static.scarf.sh/a.png?x-pxid=869297bb-1dda-405a-a9e2-5536a4422dde" alt="" />

## Versions

The first version is 0.0.1 (`version` in `Cargo.toml`, `package exponential:client@0.0.1` in the WIT). A version is a
tag `v<version>` on `main`; a published version (its GitHub release and its OCI tag) is never changed or replaced.

## Licensing

MIT OR LGPL-2.1-or-later OR GPL-2.0-or-later, at your choice. See [LICENSING.md](LICENSING.md).
