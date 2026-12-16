# Changelog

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
