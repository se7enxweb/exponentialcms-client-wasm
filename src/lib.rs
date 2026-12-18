//! The WebAssembly (WASI 0.2) component of the [Exponential](https://github.com/se7enxweb/exponential) content REST
//! API client.
//!
//! The component exports the world `exponential:client/client` (`wit/world.wit`): one function per operation of the
//! kernel's contract (GET, POST, PUT, PATCH and DELETE; a JSON request body is its JSON text). Each function takes
//! the [`bindings::Config`] of the installation (base URL, language, image aliases, token), sends the request through
//! `wasi:http/outgoing-handler`, checks the answer against the serde type of
//! [exponentialcms-client](https://crates.io/crates/exponentialcms-client) (the Rust client) and gives the JSON
//! document with its headers, or an [`bindings::Error`] with the problem details of the API.
//!
//! `wit/world.wit` and `src/operations.rs` are generated from the contract by `scripts/generate.sh`.

#![warn(missing_docs)]
// The error of every function is the WIT variant `error`, its size set by the world.
#![allow(clippy::result_large_err)]

/// The bindings of `wit/world.wit`.
#[allow(missing_docs, clippy::all)]
pub mod bindings {
    wit_bindgen::generate!({
        world: "client",
        path: "wit",
    });
}

pub mod client;
#[rustfmt::skip]
pub mod operations;
pub mod transport;

pub use operations::SCHEMA_HASH;

/// The component: the implementation of the world's exports.
pub struct Component;

bindings::export!(Component with_types_in bindings);

/// The user agent the component sends unless the config gives another.
pub const USER_AGENT: &str = concat!("exponentialcms-client-wasm/", env!("CARGO_PKG_VERSION"));
