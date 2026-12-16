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

- Go: [github.com/se7enxweb/exponentialcms-client-go](https://pkg.go.dev/github.com/se7enxweb/exponentialcms-client-go)
- TypeScript: [@exponentialcms/client-typescript](https://www.npmjs.com/package/@exponentialcms/client-typescript) on npm
- Python: [exponentialcms-client](https://pypi.org/project/exponentialcms-client/) on PyPI
- Dart and Flutter: [exponentialcms_client](https://pub.dev/packages/exponentialcms_client) on pub.dev
- PHP: [se7enxweb/exponentialcms-client-php](https://packagist.org/packages/se7enxweb/exponentialcms-client-php) on Packagist
- Swift and Objective-C: [exponentialcms-client-swift](https://swiftpackageindex.com/se7enxweb/exponentialcms-client-swift) for Swift Package Manager
- C++/Qt (KDE): [exponentialcms-client-qt](https://github.com/se7enxweb/exponentialcms-client-qt)
- Vala/GObject (GNOME): [exponentialcms-client-vala](https://github.com/se7enxweb/exponentialcms-client-vala)
- Haiku: [exponentialcms-client-haiku](https://github.com/se7enxweb/exponentialcms-client-haiku), native C++ on the Network Kit
- Amiga: [exponentialcms-client-amiga](https://github.com/se7enxweb/exponentialcms-client-amiga), AmigaOS 3.x, 4.x and MorphOS
- A Flutter reader app built on the Dart client: [exponentialcms-example-flutter](https://github.com/se7enxweb/exponentialcms-example-flutter)

## Versions

The first version is 0.0.1 (`version` in `Cargo.toml`, `package exponential:client@0.0.1` in the WIT). A version is a
tag `v<version>` on `main`; a published version (its GitHub release and its OCI tag) is never changed or replaced.

## Licensing

MIT OR LGPL-2.1-or-later OR GPL-2.0-or-later, at your choice. See [LICENSING.md](LICENSING.md).
