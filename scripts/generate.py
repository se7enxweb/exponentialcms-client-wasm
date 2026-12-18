#!/usr/bin/env python3
"""Generates the WebAssembly component's interface from one of the kernel's contracts.

Reads schema/exponential-$CONTRACT.openapi.json (OpenAPI 3.1; CONTRACT=core|extended as in scripts/sync-contract.sh,
default extended) and writes
- wit/world.wit: the WIT world `exponential:client/client`, one exported function per operation of the contract
  (GET, POST, PUT, PATCH, DELETE; a JSON request body is its JSON text), with a record of the optional parameters of
  each operation and the enums of its parameters, and `resolve`, which sends a URL alias as urlAlias and path;
- src/operations.rs: the implementation of those functions (the request of each operation, sent by src/client.rs
  and checked against the serde type of exponentialcms-client, the Rust client the component is built on).

Never edit those two files: change this generator and run scripts/generate.sh. A construct of the contract this
generator does not know is an error, never a guess.
"""
import json
import os
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
# CONTRACT=core|extended picks the kernel document, as in scripts/sync-contract.sh (default extended)
CONTRACT = os.environ.get("CONTRACT", "extended")
if CONTRACT not in ("core", "extended"):
    sys.exit(f"FAIL CONTRACT={CONTRACT}: use core or extended")
SCHEMA = ROOT / "schema" / f"exponential-{CONTRACT}.openapi.json"
VERSION = re.search(r'^version = "([^"]+)"', (ROOT / "Cargo.toml").read_text(), re.M).group(1)
WIT_KEYWORDS = {"use", "type", "func", "u8", "u16", "u32", "u64", "s8", "s16", "s32", "s64", "f32", "f64", "char",
                "bool", "string", "record", "resource", "own", "borrow", "flags", "variant", "enum", "option",
                "result", "future", "stream", "list", "as", "from", "static", "interface", "tuple", "import",
                "export", "world", "package", "constructor", "include", "with", "async", "error-context"}
RUST_KEYWORDS = {"type", "ref", "match", "fn", "mod", "use", "impl", "trait", "struct", "enum", "loop", "move", "mut",
                 "pub", "static", "const", "where", "async", "await", "dyn", "in", "for", "if", "else", "while",
                 "break", "continue", "return", "let", "as", "extern", "unsafe", "true", "false", "self", "super",
                 "crate", "box", "yield", "try", "gen", "abstract", "become", "do", "final", "macro", "override",
                 "priv", "typeof", "unsized", "virtual"}


def fail(message):
    print(f"FAIL {message}", file=sys.stderr)
    sys.exit(1)


def words(name):
    text = re.sub(r"[^A-Za-z0-9]+", " ", name)
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    text = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", text)
    return [w.lower() for w in text.split()]


def kebab(name):
    return "-".join(words(name))


def wit_ident(name):
    ident = kebab(name)
    return "%" + ident if ident in WIT_KEYWORDS else ident


def snake(name):
    """The Rust name of a WIT name, as wit-bindgen writes it: a Rust keyword gets a trailing _."""
    ident = "_".join(words(name))
    return ident + "_" if ident in RUST_KEYWORDS else ident


def pascal(name):
    return "".join(w[:1].upper() + w[1:] for w in words(name))


def wit_doc(text, indent):
    text = " ".join((text or "").split())
    return [f"{indent}/// {text}"] if text else []


class Contract:
    def __init__(self, document):
        self.document = document
        self.enums = {}  # wit name -> (values, description)
        self.operations = []

    def resolve(self, item):
        ref = item.get("$ref")
        if not ref:
            return item
        prefix = "#/components/parameters/"
        if not ref.startswith(prefix):
            fail(f"unknown parameter reference {ref}")
        return self.document["components"]["parameters"][ref[len(prefix):]]

    def scalar(self, schema, name, where):
        kind = schema.get("type")
        if isinstance(kind, list):
            kinds = [k for k in kind if k != "null"]  # a parameter that may be null is one that is not sent
            kind = kinds[0] if len(kinds) == 1 else None
        if "enum" in schema:
            if kind != "string":
                fail(f"{where}: an enum of {kind}")
            enum = kebab(name)
            values = [v for v in schema["enum"] if v is not None]
            if enum in self.enums and self.enums[enum] != values:
                fail(f"{where}: two different enums named {enum}")
            self.enums[enum] = values
            return enum, "enum", values
        if kind == "string":
            return "string", "string", None
        if kind == "integer":
            if schema.get("minimum", 0) < 0:
                return "s64", "integer", None
            return "u32", "integer", None
        if kind == "boolean":
            return "bool", "boolean", None
        if kind == "array":
            # a list, comma separated (style form, explode false)
            item, item_kind, values = self.scalar(schema.get("items", {}), name, where)
            if item_kind == "enum":
                return f"list<{wit_ident(item)}>", "list-enum", values
            if item_kind not in ("string", "integer"):
                fail(f"{where}: a list of {item_kind}")
            return f"list<{item}>", "list", None
        fail(f"{where}: the generator does not know the parameter type {schema}")

    def response_type(self, operation, where):
        answer = operation["responses"].get("200") or fail(f"{where}: no 200 answer")
        content = answer.get("content", {})
        if list(content) != ["application/json"]:
            fail(f"{where}: the generator does not know the media types {list(content)}")
        schema = content["application/json"]["schema"]
        ref = schema.get("$ref")
        if ref:
            return "exponentialcms_client::models::" + pascal(ref.rsplit("/", 1)[1])
        if schema.get("type") == "array" and "$ref" in schema.get("items", {}):
            return "Vec<" + self.response_type_of(schema["items"], where) + ">"
        variants = schema.get("oneOf") or schema.get("anyOf")
        if variants:
            others = [v for v in variants if v.get("type") != "null"]
            if len(others) == 1 and "$ref" in others[0]:
                inner = self.response_type_of(others[0], where)
                return f"Option<{inner}>" if len(others) != len(variants) else inner
            return "serde_json::Value"
        if schema.get("type") == "object":
            return "serde_json::Value"
        fail(f"{where}: the generator does not know the answer schema {schema}")

    def response_type_of(self, schema, where):
        return "exponentialcms_client::models::" + pascal(schema["$ref"].rsplit("/", 1)[1])

    def read(self):
        for path, item in self.document["paths"].items():
            for method, operation in item.items():
                if method == "parameters":
                    continue
                where = f"{method.upper()} {path}"
                if method not in ("get", "post", "put", "patch", "delete"):
                    fail(f"{where}: the generator does not know the method")
                params = []
                for raw in operation.get("parameters", []):
                    param = self.resolve(raw)
                    location = param["in"]
                    if location not in ("path", "query", "header"):
                        fail(f"{where}: a parameter in {location}")
                    name = param["name"]
                    if param["schema"].get("type") == "array" and (
                            param.get("style", "form") != "form" or param.get("explode", True)):
                        fail(f"{where}: the list parameter {name} is not style form, explode false")
                    # an enum of a shared parameter is named after it (sort, order), another after its operation
                    enum_name = raw["$ref"].rsplit("/", 1)[1] if "$ref" in raw else operation["operationId"] + "-" + name
                    wit_type, kind, values = self.scalar(param["schema"], enum_name, f"{where} {name}")
                    params.append({
                        "name": name,
                        "in": location,
                        "required": bool(param.get("required")) or location == "path",
                        "wit": wit_type,
                        "kind": kind,
                        "values": values,
                        "description": param.get("description") or param["schema"].get("description"),
                    })
                body = None
                if "requestBody" in operation:
                    request = operation["requestBody"]
                    if set(request.get("content", {})) != {"application/json"}:
                        fail(f"{where}: the request body is not application/json")
                    body = {"required": bool(request.get("required")), "description": request.get("description")}
                    if any(p["name"] == "body" for p in params):
                        fail(f"{where}: a parameter is named body")
                segments = [s for s in path.strip("/").split("/") if s]
                self.operations.append({
                    "id": operation["operationId"],
                    "method": method.upper(),
                    "body": body,
                    "path": path,
                    "segments": segments,
                    "summary": operation.get("summary") or "",
                    "params": params,
                    "type": self.response_type(operation, where),
                })
        self.operations.sort(key=lambda op: op["id"])


def positional(op):
    path_names = re.findall(r"\{([^}]+)\}", op["path"])
    by_name = {p["name"]: p for p in op["params"]}
    ordered = [by_name[name] for name in path_names]
    ordered += [p for p in op["params"] if p["required"] and p["in"] != "path"]
    return ordered


def optional(op):
    return [p for p in op["params"] if not p["required"]]


def write_wit(contract, schema_hash):
    out = [
        f"// Generated by scripts/generate.py from schema/exponential-{CONTRACT}.openapi.json (schema {schema_hash}).",
        "// Do not edit: change the generator and run scripts/generate.sh.",
        "",
        f"package exponential:client@{VERSION};",
        "",
        "/// The operations of the Exponential content REST API (`/api/content/v1`), one function per operation of the",
        f"/// kernel's {CONTRACT} contract (GET, POST, PUT, PATCH and DELETE; a JSON request body is its JSON text). The",
        "/// component sends its requests through `wasi:http/outgoing-handler`.",
        "world client {",
        "    /// The installation and the client settings every function takes.",
        "    record config {",
        "        /// The base URL of the API, `https://www.example.com/api/content/v1`.",
        "        base-url: string,",
        "        /// The translation the content operations read (`lang`) unless the call sets its own.",
        "        language: option<string>,",
        "        /// The image aliases image fields list (`imageAliases`, comma separated) unless the call sets its own.",
        "        image-aliases: option<string>,",
        "        /// A personal API key (`expk_...`) or an OAuth2 access token, sent as `Authorization: Bearer`.",
        "        token: option<string>,",
        "        /// The `User-Agent` (default `exponentialcms-client-wasm/<version>`).",
        "        user-agent: option<string>,",
        "        /// The timeout of connecting and of the first byte, in milliseconds (default 30000).",
        "        timeout-ms: option<u32>,",
        "    }",
        "",
        "    /// A successful answer: the JSON document (checked against the type of the contract) and its headers.",
        "    record answer {",
        "        status: u16,",
        "        /// The JSON document of the answer.",
        "        body: string,",
        "        /// `ETag`, for `if-none-match`.",
        "        etag: option<string>,",
        "        /// `X-Exponential-Schema`: the schema hash of the installation's contract.",
        "        schema-hash: option<string>,",
        "        /// `X-Exponential-Cache-Tags`.",
        "        cache-tags: option<string>,",
        "        /// `X-Request-Id`.",
        "        request-id: option<string>,",
        "    }",
        "",
        "    /// The problem details (RFC 9457) of an error answer.",
        "    record problem {",
        "        status: u16,",
        "        /// `type`.",
        "        problem-type: string,",
        "        title: string,",
        "        /// `bad_request`, `unauthorized`, `forbidden`, `not_found`, `not_acceptable`, `rate_limited` ...",
        "        code: string,",
        "        detail: option<string>,",
        "        request-id: option<string>,",
        "        /// `Retry-After`, in seconds.",
        "        retry-after: option<u32>,",
        "    }",
        "",
        "    /// An error answer without problem details.",
        "    record http-status {",
        "        status: u16,",
        "        body: string,",
        "        retry-after: option<u32>,",
        "    }",
        "",
        "    variant error {",
        "        /// An error answer of the API, with its problem details.",
        "        api(problem),",
        "        /// An error answer without problem details.",
        "        status(http-status),",
        "        /// 304: the ETag given as `if-none-match` is current (the ETag of the answer).",
        "        not-modified(option<string>),",
        "        /// The request could not be sent or the answer not read.",
        "        transport(string),",
        "        /// The answer is not the JSON document of the contract.",
        "        decode(string),",
        "        /// The base URL or a header value is not valid.",
        "        invalid-config(string),",
        "        /// A request body that is not JSON.",
        "        invalid-argument(string),",
        "    }",
        "",
        "    /// The content at a URL alias of the site (`GET /resolve`): the address is sent as `urlAlias` and as the",
        "    /// deprecated `path`; current kernels take `urlAlias`, older ones require `path`.",
        "    export resolve: func(config: config, url-alias: string) -> result<answer, error>;",
    ]
    for enum, values in sorted(contract.enums.items()):
        out += ["", f"    enum {wit_ident(enum)} {{"]
        out += [f"        {wit_ident(v)}," for v in values]
        out += ["    }"]
    for op in contract.operations:
        opts = optional(op)
        if opts:
            out += ["", f"    /// The optional parameters of `{kebab(op['id'])}`.", f"    record {kebab(op['id'])}-options {{"]
            for p in opts:
                out += wit_doc(p["description"], "        ")
                out.append(f"        {wit_ident(p['name'])}: option<{wit_ident(p['wit']) if p['kind'] == 'enum' else p['wit']}>,")
            out.append("    }")
    for op in contract.operations:
        args = ["config: config"]
        args += [f"{wit_ident(p['name'])}: {p['wit']}" for p in positional(op)]
        if op["body"]:
            # the JSON request body, its JSON text, after the required parameters
            args.append("body: string" if op["body"]["required"] else "body: option<string>")
        if optional(op):
            args.append(f"options: {kebab(op['id'])}-options")
        out += [""]
        out += wit_doc(op["summary"], "    ")
        out.append(f"    /// `{op['method']} {op['path']}` (`{op['id']}`).")
        out.append(f"    export {kebab(op['id'])}: func({', '.join(args)}) -> result<answer, error>;")
    out += ["}", ""]
    (ROOT / "wit" / "world.wit").write_text("\n".join(out))


def rust_value(p, var):
    if p["kind"] == "enum":
        return f"{var}.wire().to_string()"
    if p["kind"] == "string":
        return var
    if p["kind"] == "list":
        # comma separated (style form, explode false)
        return f'{var}.iter().map(|item| item.to_string()).collect::<Vec<_>>().join(",")'
    if p["kind"] == "list-enum":
        return f'{var}.iter().map(|item| item.wire()).collect::<Vec<_>>().join(",")'
    return f"{var}.to_string()"


def rust_type(wit):
    if wit.startswith("list<"):
        return f"Vec<{rust_type(wit[5:-1].lstrip('%'))}>"
    return {"string": "String", "u32": "u32", "s64": "i64", "bool": "bool"}.get(wit, pascal(wit))


def write_rust(contract, schema_hash):
    out = [
        f"// Generated by scripts/generate.py from schema/exponential-{CONTRACT}.openapi.json (schema {schema_hash}).",
        "// Do not edit: change the generator and run scripts/generate.sh.",
        "",
        "//! The functions of the world: the request of each operation of the contract.",
        "",
        "use crate::bindings::*;",
        "use crate::client::{execute, Request};",
        "",
        "/// The schema hash of the contract the component was generated from.",
        f'pub const SCHEMA_HASH: &str = "{schema_hash}";',
        "",
        "/// The operations of the contract, by operation id.",
        "pub const OPERATIONS: &[&str] = &[" + ", ".join(f'"{op["id"]}"' for op in contract.operations) + "];",
    ]
    for enum, values in sorted(contract.enums.items()):
        out += ["", f"impl {pascal(enum)} {{", "    /// The value the contract sends.", "    pub fn wire(self) -> &'static str {",
                "        match self {"]
        out += [f'            Self::{pascal(v)} => "{v}",' for v in values]
        out += ["        }", "    }", "}"]
    resolve = next((op for op in contract.operations if op["id"] == "resolvePath"), None)
    out += ["", "impl Guest for crate::Component {"]
    if resolve:
        opts = optional(resolve)
        if positional(resolve) or not any(p["name"] == "urlAlias" for p in opts) or not any(p["name"] == "path" for p in opts):
            fail("resolvePath does not take urlAlias and path as optional parameters")
        # the address goes as urlAlias and as path (moved last)
        fields = [f"{snake(p['name'])}: None" for p in opts if p["name"] not in ("urlAlias", "path")]
        fields = ", ".join(["url_alias: Some(url_alias.clone())"] + fields + ["path: Some(url_alias)"])
        out += ["    fn resolve(config: Config, url_alias: String) -> Result<Answer, Error> {",
                f"        Self::resolve_path(config, ResolvePathOptions {{ {fields} }})",
                "    }"]
    for op in contract.operations:
        args = ["config: Config"]
        for p in positional(op):
            args.append(f"{snake(p['name'])}: {rust_type(p['wit'])}")
        if op["body"]:
            args.append("body: String" if op["body"]["required"] else "body: Option<String>")
        if optional(op):
            args.append(f"options: {pascal(op['id'])}Options")
        accepts_lang = any(p["in"] == "query" and p["name"] == "lang" for p in op["params"])
        accepts_aliases = any(p["in"] == "query" and p["name"] == "imageAliases" for p in op["params"])
        segments = []
        for segment in op["segments"]:
            match = re.fullmatch(r"\{([^}]+)\}", segment)
            if match:
                p = next(p for p in op["params"] if p["name"] == match.group(1))
                segments.append(rust_value(p, snake(p["name"])))
            else:
                segments.append(f'"{segment}".to_string()')
        out += ["", f"    fn {snake(op['id'])}({', '.join(args)}) -> Result<Answer, Error> {{"]
        mutable = "mut " if (op["params"] and any(p["in"] != "path" for p in op["params"])) or op["body"] else ""
        out.append(f"        let {mutable}request = Request::new(")
        out.append(f'            "{op["id"]}",')
        out.append(f'            "{op["method"]}",')
        out.append(f"            vec![{', '.join(segments)}],")
        out.append(f"            {str(accepts_lang).lower()},")
        out.append(f"            {str(accepts_aliases).lower()},")
        out.append("        );")
        for p in positional(op):
            if p["in"] == "path":
                continue
            method = "query" if p["in"] == "query" else "header"
            out.append(f'        request.{method}("{p["name"]}", {rust_value(p, snake(p["name"]))});')
        for p in optional(op):
            method = "query" if p["in"] == "query" else "header"
            out.append(f"        if let Some(value) = options.{snake(p['name'])} {{")
            out.append(f'            request.{method}("{p["name"]}", {rust_value(p, "value")});')
            out.append("        }")
        if op["body"] and op["body"]["required"]:
            out.append("        request.body(body)?;")
        elif op["body"]:
            out.append("        if let Some(body) = body {")
            out.append("            request.body(body)?;")
            out.append("        }")
        out.append(f"        execute::<{op['type']}>(&config, request)")
        out.append("    }")
    out += ["}", ""]
    (ROOT / "src" / "operations.rs").write_text("\n".join(out))


def main():
    document = json.loads(SCHEMA.read_text())
    if not str(document.get("openapi", "")).startswith("3.1"):
        fail("the contract is not OpenAPI 3.1")
    schema_hash = document["info"]["x-exponential-schema-hash"]
    contract = Contract(document)
    contract.read()
    write_wit(contract, schema_hash)
    write_rust(contract, schema_hash)
    print(f"PASS wit/world.wit and src/operations.rs from schema {schema_hash}: {len(contract.operations)} operations")


if __name__ == "__main__":
    main()
