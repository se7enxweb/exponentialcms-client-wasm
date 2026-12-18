//! The transport: `wasi:http/outgoing-handler` in the component (feature `wasi-http`, target wasm32-wasip2).
//! Elsewhere, for the native tests, a request is given to the answer a test has set (`testing`), or fails.

use url::Url;

use crate::client::RawAnswer;

#[cfg(all(target_arch = "wasm32", feature = "wasi-http"))]
/// Sends a request through `wasi:http/outgoing-handler`, with its body when it has one, and reads the whole answer.
pub fn send(
    method: &str,
    url: &Url,
    headers: &[(String, String)],
    body: Option<&str>,
    timeout_ms: u32,
) -> Result<RawAnswer, String> {
    use wasi::http::outgoing_handler;
    use wasi::http::types::{Fields, IncomingBody, Method, OutgoingBody, OutgoingRequest, RequestOptions, Scheme};
    use wasi::io::streams::StreamError;

    let list: Vec<(String, Vec<u8>)> =
        headers.iter().map(|(name, value)| (name.clone(), value.clone().into_bytes())).collect();
    let fields = Fields::from_list(&list).map_err(|error| format!("headers: {error:?}"))?;
    let request = OutgoingRequest::new(fields);
    let method = match method {
        "GET" => Method::Get,
        "POST" => Method::Post,
        "PUT" => Method::Put,
        "PATCH" => Method::Patch,
        "DELETE" => Method::Delete,
        other => Method::Other(other.to_string()),
    };
    request.set_method(&method).map_err(|()| "method".to_string())?;
    let scheme = if url.scheme() == "https" { Scheme::Https } else { Scheme::Http };
    request.set_scheme(Some(&scheme)).map_err(|()| "scheme".to_string())?;
    let host = url.host_str().ok_or("no host")?;
    let authority = match url.port() {
        Some(port) => format!("{host}:{port}"),
        None => host.to_string(),
    };
    request.set_authority(Some(authority.as_str())).map_err(|()| "authority".to_string())?;
    let path = match url.query() {
        Some(query) => format!("{}?{query}", url.path()),
        None => url.path().to_string(),
    };
    request.set_path_with_query(Some(path.as_str())).map_err(|()| "path".to_string())?;

    let options = RequestOptions::new();
    let nanos = u64::from(timeout_ms) * 1_000_000;
    let _ = options.set_connect_timeout(Some(nanos));
    let _ = options.set_first_byte_timeout(Some(nanos));
    let _ = options.set_between_bytes_timeout(Some(nanos));

    let outgoing = request.body().map_err(|()| "request body".to_string())?;
    let future = outgoing_handler::handle(request, Some(options)).map_err(|error| format!("{url}: {error:?}"))?;
    if let Some(text) = body {
        let stream = outgoing.write().map_err(|()| "request body stream".to_string())?;
        // blocking_write_and_flush takes at most 4096 bytes at a time
        for chunk in text.as_bytes().chunks(4096) {
            stream.blocking_write_and_flush(chunk).map_err(|error| format!("{url}: writing the body: {error:?}"))?;
        }
        drop(stream);
    }
    OutgoingBody::finish(outgoing, None).map_err(|error| format!("{url}: finishing the body: {error:?}"))?;
    future.subscribe().block();
    let response = match future.get() {
        Some(Ok(Ok(response))) => response,
        Some(Ok(Err(error))) => return Err(format!("{url}: {error:?}")),
        Some(Err(())) => return Err(format!("{url}: the answer was taken already")),
        None => return Err(format!("{url}: no answer")),
    };
    let status = response.status();
    let mut answer_headers = Vec::new();
    for (name, value) in response.headers().entries() {
        answer_headers.push((name.to_ascii_lowercase(), String::from_utf8_lossy(&value).into_owned()));
    }
    let body = response.consume().map_err(|()| "body".to_string())?;
    let mut bytes = Vec::new();
    {
        let stream = body.stream().map_err(|()| "body stream".to_string())?;
        loop {
            match stream.blocking_read(64 * 1024) {
                Ok(chunk) => bytes.extend_from_slice(&chunk),
                Err(StreamError::Closed) => break,
                Err(StreamError::LastOperationFailed(error)) => {
                    return Err(format!("{url}: reading the answer: {}", error.to_debug_string()))
                }
            }
        }
    }
    let _ = IncomingBody::finish(body);
    Ok(RawAnswer { status, headers: answer_headers, body: bytes })
}

#[cfg(all(target_arch = "wasm32", not(feature = "wasi-http")))]
/// Without the `wasi-http` feature there is no transport: every request fails.
pub fn send(
    _method: &str,
    url: &Url,
    _headers: &[(String, String)],
    _body: Option<&str>,
    _timeout_ms: u32,
) -> Result<RawAnswer, String> {
    Err(format!("{url}: built without the wasi-http feature, the component has no transport"))
}

#[cfg(not(target_arch = "wasm32"))]
/// Natively the request goes to the recording transport of the tests ([`testing`]).
pub fn send(
    method: &str,
    url: &Url,
    headers: &[(String, String)],
    body: Option<&str>,
    _timeout_ms: u32,
) -> Result<RawAnswer, String> {
    testing::take(method, url, headers, body)
}

/// The transport of the native tests: records each request and gives the answer the test has set.
#[cfg(not(target_arch = "wasm32"))]
pub mod testing {
    use std::cell::RefCell;

    use url::Url;

    use crate::client::RawAnswer;

    /// A request recorded: address, headers, method and body.
    pub type Recorded = (Url, Vec<(String, String)>, String, Option<String>);

    /// The requests recorded.
    pub type Sent = Vec<Recorded>;

    thread_local! {
        static NEXT: RefCell<Option<RawAnswer>> = const { RefCell::new(None) };
        static SEEN: RefCell<Sent> = const { RefCell::new(Vec::new()) };
    }

    /// The answer the next request gets.
    pub fn answer(raw: RawAnswer) {
        NEXT.with(|next| *next.borrow_mut() = Some(raw));
    }

    /// The requests sent so far (address, headers, method and body), emptied.
    pub fn sent() -> Sent {
        SEEN.with(|seen| std::mem::take(&mut *seen.borrow_mut()))
    }

    pub(crate) fn take(
        method: &str,
        url: &Url,
        headers: &[(String, String)],
        body: Option<&str>,
    ) -> Result<RawAnswer, String> {
        SEEN.with(|seen| {
            seen.borrow_mut().push((url.clone(), headers.to_vec(), method.to_string(), body.map(str::to_string)))
        });
        NEXT.with(|next| next.borrow_mut().take()).ok_or_else(|| format!("{url}: no answer set"))
    }
}
