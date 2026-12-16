#!/usr/bin/env bash
# Builds the component: dist/exponentialcms-client.wasm (wasm32-wasip2, release), and checks it with wasm-tools:
# valid, exporting the world's functions and importing wasi:http/outgoing-handler.
set -euo pipefail
cd "$(dirname "$0")/.."
cargo build --release --target wasm32-wasip2
mkdir -p dist
cp target/wasm32-wasip2/release/exponentialcms_client_wasm.wasm dist/exponentialcms-client.wasm
wasm-tools validate --features component-model dist/exponentialcms-client.wasm
wasm-tools component wit dist/exponentialcms-client.wasm > dist/exponentialcms-client.wit
for need in 'import wasi:http/outgoing-handler@0.2' 'export get-version: func' 'export list-children: func'; do
    grep -qF "$need" dist/exponentialcms-client.wit || { echo "FAIL the component lacks: $need"; cat dist/exponentialcms-client.wit; exit 1; }
done
if grep -q "wasi:sockets" dist/exponentialcms-client.wit; then echo "FAIL the component imports wasi:sockets"; grep import dist/exponentialcms-client.wit; exit 1; fi
echo "PASS dist/exponentialcms-client.wasm ($(wc -c < dist/exponentialcms-client.wasm) bytes)"
