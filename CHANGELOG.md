# Changelog

## 0.0.2

- Updated: The client is generated from the kernel's extended contract `share/api/exponential-extended.openapi.json`
  (schema `50720e4973cc`, published by se7enxweb/exponential since `d867300022`), every kernel feature set, instead of the core document (schema
  `da5fb4df49c5`). The scripts take `CONTRACT=core|extended`; this client defaults to extended.
- Added: The operations of the editorial, media and access feature sets (drafts, versions, diff, locks, locations,
  translations, approval, scheduling, preview tokens, uploads, image aliases and focal points, access checks) and every
  other kernel feature set of the extended contract.
- Updated: `GET /resolve` takes `urlAlias`; `path` is deprecated and still accepted.
- Updated: `Content` is one object schema instead of an `allOf`, every cacheable GET takes `If-None-Match`, and eztags
  fields carry `<field>_tags`.
- Added: The world exports every operation of the contract, GET, POST, PUT, PATCH and DELETE: a JSON request body is its JSON text (`body: string`, `option<string>` when optional), checked to be JSON (`invalid-argument` otherwise) and sent as `application/json`; a list parameter is a `list<...>`, sent comma separated. The transport sends the method and the body through `wasi:http/outgoing-handler`.
- Added: `resolve(config, url-alias)` sends the address as `urlAlias` and as the deprecated `path`, so that older kernels that require `path` still answer.
- Updated: Built on the Rust client exponentialcms-client 0.0.3 (the extended contract). Every cacheable GET takes `if-none-match` in its options, so `get-version`, `list-classes` and `get-class` take an options record now; a parameter enum of one operation is named after it.

## 0.0.1

- Added: The Exponential content REST API client as a WebAssembly component (WASI 0.2, `wasm32-wasip2`), built from
  the Rust client exponentialcms-client 0.0.2 (its value types, without its reqwest client): the world `exponential:client/client` exports one function per read
  operation of the kernel's core contract (schema da5fb4df49c5), generated from the contract with its options and
  enums, and checks every answer against the serde types of the Rust client.
- Added: The transport through `wasi:http/outgoing-handler` (feature `wasi-http`), with the base URL, language, image
  aliases, bearer token, user agent and timeout of a config record; answers with ETag, schema hash, cache tags and
  request id; errors with the RFC 9457 problem details of the API, `Retry-After` and 304 for `if-none-match`.
- Added: CI validates the contract, checks that the generated world is current, runs the native tests, builds the
  component, checks it with wasm-tools, runs every function in wasmtime and, transpiled by jco, in Node.js against a
  mock installation; the Contract workflow regenerates the world from the kernel's current contract and opens a pull
  request.
- Added: The release publishes the component, its WIT and SHA-256 sums on GitHub and the OCI artifact
  `ghcr.io/se7enxweb/exponentialcms-client-wasm` (Wasm OCI format).
- Added: Documentation for wasmtime, jco (Node.js and the browser), Spin and wasmCloud.
