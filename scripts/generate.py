#!/usr/bin/env python3
"""Generates the WebAssembly component's interface from the kernel's core contract.

Reads schema/exponential-core.openapi.json (OpenAPI 3.1) and writes
- wit/world.wit: the WIT world `exponential:client/client`, one exported function per operation of the contract,
  with a record of the optional parameters of each operation and the enums of its parameters;
- src/operations.rs: the implementation of those functions (the request of each operation, sent by src/client.rs
  and checked against the serde type of exponentialcms-client, the Rust client the component is built on).

Never edit those two files: change this generator and run scripts/generate.sh. A construct of the contract this
generator does not know is an error, never a guess.
"""
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCHEMA = ROOT / "schema" / "exponential-core.openapi.json"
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
    ident = "_".join(words(name))
    return "r#" + ident if ident in RUST_KEYWORDS else ident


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
        if "enum" in schema:
            if kind != "string":
                fail(f"{where}: an enum of {kind}")
            enum = kebab(name)
            values = list(schema["enum"])
            if enum in self.enums and self.enums[enum] != values:
                fail(f"{where}: two different enums named {enum}")
            self.enums[enum] = values
            return enum, "enum", values
        if kind == "string":
            return "string", "string", None
        if kind == "integer":
            if schema.get("minimum", 0) < 0:
                fail(f"{where}: a negative integer")
            return "u32", "integer", None
        if kind == "boolean":
            return "bool", "boolean", None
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
        if schema.get("type") == "object":
            return "serde_json::Value"
        fail(f"{where}: the generator does not know the answer schema {schema}")

    def read(self):
        for path, item in self.document["paths"].items():
            for method, operation in item.items():
                where = f"{method.upper()} {path}"
                if method != "get":
                    fail(f"{where}: the component covers read operations only")
                params = []
                for raw in operation.get("parameters", []):
                    param = self.resolve(raw)
                    location = param["in"]
                    if location not in ("path", "query", "header"):
                        fail(f"{where}: a parameter in {location}")
                    name = param["name"]
                    wit_type, kind, values = self.scalar(param["schema"], name, f"{where} {name}")
                    params.append({
                        "name": name,
                        "in": location,
                        "required": bool(param.get("required")) or location == "path",
                        "wit": wit_type,
                        "kind": kind,
                        "values": values,
                        "description": param.get("description") or param["schema"].get("description"),
                    })
                segments = [s for s in path.strip("/").split("/") if s]
                self.operations.append({
                    "id": operation["operationId"],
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
        f"// Generated by scripts/generate.py from schema/exponential-core.openapi.json (schema {schema_hash}).",
        "// Do not edit: change the generator and run scripts/generate.sh.",
        "",
        f"package exponential:client@{VERSION};",
        "",
        "/// The read operations of the Exponential content REST API (`/api/content/v1`), one function per operation",
        "/// of the kernel's core contract. The component sends its requests through `wasi:http/outgoing-handler`.",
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
        "    }",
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
        if optional(op):
            args.append(f"options: {kebab(op['id'])}-options")
        out += [""]
        out += wit_doc(op["summary"], "    ")
        out.append(f"    /// `GET {op['path']}` (`{op['id']}`).")
        out.append(f"    export {kebab(op['id'])}: func({', '.join(args)}) -> result<answer, error>;")
    out += ["}", ""]
    (ROOT / "wit" / "world.wit").write_text("\n".join(out))


def rust_value(p, var):
    if p["kind"] == "enum":
        return f"{var}.wire().to_string()"
    if p["kind"] == "string":
        return var
    return f"{var}.to_string()"


def write_rust(contract, schema_hash):
    out = [
        f"// Generated by scripts/generate.py from schema/exponential-core.openapi.json (schema {schema_hash}).",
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
    out += ["", "impl Guest for crate::Component {"]
    for op in contract.operations:
        args = ["config: Config"]
        for p in positional(op):
            rust_type = {"string": "String", "u32": "u32", "bool": "bool"}.get(p["wit"], pascal(p["wit"]))
            args.append(f"{snake(p['name'])}: {rust_type}")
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
        mutable = "mut " if op["params"] and any(p["in"] != "path" for p in op["params"]) else ""
        out.append(f"        let {mutable}request = Request::new(")
        out.append(f'            "{op["id"]}",')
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
