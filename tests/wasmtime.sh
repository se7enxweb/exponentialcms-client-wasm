#!/usr/bin/env bash
# Runs the component in wasmtime against tests/mock_server.py: tests/wasmtime.sh <component.wasm> [port]
# Every function is called with --invoke (WAVE arguments); the answers are checked, PASS/FAIL per call.
set -uo pipefail
wasm=${1:?the component}
port=${2:-8765}
base="http://127.0.0.1:$port/api/content/v1"
config="{base-url: \"$base\", language: some(\"eng-GB\"), token: some(\"expk_test\")}"
failed=0

call() {  # call <name> <expected text> <invocation>
    local output
    output=$(wasmtime run -S http --invoke "$3" "$wasm" 2>&1)
    if grep -qF -- "$2" <<<"$output"; then
        echo "PASS $1"
    else
        echo "FAIL $1: expected $2"; echo "$output" | head -c 2000; echo
        failed=1
    fi
}

call get-version 'ok({status: 200' "get-version($config, {:})"
call get-version-body '\"kernel\":\"6.0.15stable\"' "get-version($config, {:})"
call list-classes '\"identifier\":\"article\"' "list-classes($config, {:})"
call get-class 'ok({status: 200' "get-class($config, \"article\", {:})"
call get-content 'etag: some("\"content.json\"")' "get-content($config, 57, {:})"
call get-content-by-remote-id 'ok({status: 200' "get-content-by-remote-id($config, \"9b47a1c2\", {lang: some(\"ger-DE\")})"
call get-location 'schema-hash: some("da5fb4df49c5")' "get-location($config, 59, {:})"
call list-children '\"items\":[' "list-children($config, 2, {limit: some(2), sort: some(published), order: some(desc)})"
call resolve 'ok({status: 200' "resolve($config, \"/news/hello\")"
call resolve-path 'ok({status: 200' "resolve-path($config, {url-alias: some(\"/news/hello\"), path: some(\"/news/hello\")})"
call post-body '\"nodeId\":59' "editorial-location-move($config, 59, \"{\\\"newParentNodeId\\\":2}\")"
call forbidden 'code: "forbidden"' "editorial-location-move($config, 59, \"{\\\"newParentNodeId\\\":3}\")"
call invalid-body 'err(invalid-argument(' "editorial-location-move($config, 59, \"not json\")"
call search 'ok({status: 200' "search($config, \"hello world\", {parent-location-id: some(2)})"
call not-found 'err(api({status: 404' "get-content($config, 1, {:})"
call not-found-code 'code: "not_found"' "get-content($config, 1, {:})"
call not-modified 'err(not-modified(' "get-content($config, 57, {if-none-match: some(\"\\\"content.json\\\"\")})"
call bad-request 'code: "bad_request"' "list-children($config, 2, {limit: some(3)})"
call invalid-config 'err(invalid-config(' "get-version({base-url: \"ftp://example.com/\"}, {:})"
call transport 'err(transport(' "get-version({base-url: \"http://127.0.0.1:9/api/content/v1\"}, {:})"

if [ "$failed" -ne 0 ]; then echo "FAIL the component in wasmtime"; exit 1; fi
echo "PASS the component in wasmtime $(wasmtime --version)"
