//! What every function of the world shares: the address and headers of a request and the reading of an answer.

use serde::de::DeserializeOwned;
use url::Url;

use crate::bindings::{Answer, Config, Error, HttpStatus, Problem};

/// The timeout of connecting and of the first byte when the config gives none.
pub const DEFAULT_TIMEOUT_MS: u32 = 30_000;

/// One request of an operation, as `src/operations.rs` builds it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Request {
    /// The operation id of the contract.
    pub operation: &'static str,
    /// The HTTP method: GET, POST, PUT, PATCH or DELETE.
    pub method: &'static str,
    /// The path segments below the base URL, not yet encoded.
    pub path: Vec<String>,
    /// The query parameters.
    pub query: Vec<(&'static str, String)>,
    /// The headers of the operation (`If-None-Match`).
    pub headers: Vec<(&'static str, String)>,
    /// Whether the operation takes `lang`.
    pub accepts_language: bool,
    /// Whether the operation takes `imageAliases`.
    pub accepts_image_aliases: bool,
    /// The JSON request body, sent as `application/json`.
    pub body: Option<String>,
}

impl Request {
    /// A request of `operation` with the method `method` at the path `path`.
    pub fn new(
        operation: &'static str,
        method: &'static str,
        path: Vec<String>,
        accepts_language: bool,
        accepts_image_aliases: bool,
    ) -> Self {
        Self {
            operation,
            method,
            path,
            query: Vec::new(),
            headers: Vec::new(),
            accepts_language,
            accepts_image_aliases,
            body: None,
        }
    }

    /// Sets the JSON request body; `invalid-argument` when the text is not JSON.
    pub fn body(&mut self, json: String) -> Result<(), Error> {
        if let Err(error) = serde_json::from_str::<serde_json::Value>(&json) {
            return Err(Error::InvalidArgument(format!("{}: the request body is not JSON: {error}", self.operation)));
        }
        self.body = Some(json);
        Ok(())
    }

    /// Adds a query parameter.
    pub fn query(&mut self, name: &'static str, value: String) {
        self.query.push((name, value));
    }

    /// Adds a header.
    pub fn header(&mut self, name: &'static str, value: String) {
        self.headers.push((name, value));
    }

    /// The address: the base URL, the path segments (each percent-encoded) and the query, with the config's
    /// language and image aliases when the operation takes them and the request sets none.
    pub fn url(&self, config: &Config) -> Result<Url, Error> {
        let invalid = |reason: &str| Error::InvalidConfig(format!("base URL {}: {reason}", config.base_url));
        let mut url = Url::parse(config.base_url.trim()).map_err(|error| invalid(&error.to_string()))?;
        if !matches!(url.scheme(), "http" | "https") || url.cannot_be_a_base() || url.host_str().is_none() {
            return Err(invalid("not an http or https address"));
        }
        url.path_segments_mut().map_err(|()| invalid("not a base"))?.pop_if_empty().extend(&self.path);
        let mut pairs: Vec<(&str, &str)> = self.query.iter().map(|(name, value)| (*name, value.as_str())).collect();
        let defaults = [
            (self.accepts_language, "lang", &config.language),
            (self.accepts_image_aliases, "imageAliases", &config.image_aliases),
        ];
        for (accepts, name, value) in defaults {
            if accepts && !pairs.iter().any(|(set, _)| *set == name) {
                if let Some(value) = value {
                    pairs.push((name, value.as_str()));
                }
            }
        }
        url.set_query(None);
        if !pairs.is_empty() {
            url.query_pairs_mut().extend_pairs(pairs);
        }
        Ok(url)
    }

    /// The headers: `Accept`, `User-Agent`, `Authorization` when the config has a token, and the operation's own.
    pub fn header_list(&self, config: &Config) -> Result<Vec<(String, String)>, Error> {
        let mut headers = vec![
            ("accept".to_string(), "application/json, application/problem+json".to_string()),
            ("user-agent".to_string(), config.user_agent.clone().unwrap_or_else(|| crate::USER_AGENT.to_string())),
        ];
        if let Some(token) = config.token.as_deref().map(str::trim).filter(|token| !token.is_empty()) {
            headers.push(("authorization".to_string(), format!("Bearer {token}")));
        }
        if self.body.is_some() {
            headers.push(("content-type".to_string(), "application/json".to_string()));
        }
        for (name, value) in &self.headers {
            headers.push((name.to_ascii_lowercase(), value.clone()));
        }
        for (name, value) in &headers {
            if value.bytes().any(|b| b == b'\r' || b == b'\n' || b == 0) {
                return Err(Error::InvalidConfig(format!("the header {name} is not valid")));
            }
        }
        Ok(headers)
    }
}

/// An answer as the transport reads it.
#[derive(Debug, Clone, Default)]
pub struct RawAnswer {
    /// The HTTP status.
    pub status: u16,
    /// The headers, names in lower case.
    pub headers: Vec<(String, String)>,
    /// The body.
    pub body: Vec<u8>,
}

impl RawAnswer {
    /// The first value of the header `name` (lower case).
    pub fn header(&self, name: &str) -> Option<String> {
        self.headers.iter().find(|(set, _)| set.eq_ignore_ascii_case(name)).map(|(_, value)| value.clone())
    }
}

/// Sends a request and reads its answer as `T`.
pub fn execute<T: DeserializeOwned>(config: &Config, request: Request) -> Result<Answer, Error> {
    let url = request.url(config)?;
    let headers = request.header_list(config)?;
    let timeout = config.timeout_ms.unwrap_or(DEFAULT_TIMEOUT_MS);
    let raw = crate::transport::send(request.method, &url, &headers, request.body.as_deref(), timeout)
        .map_err(Error::Transport)?;
    decode::<T>(request.operation, raw)
}

/// Reads an answer: the document of a 2xx answer (checked against `T`), `not-modified` for 304, `api` for problem
/// details and `status` for any other error answer.
pub fn decode<T: DeserializeOwned>(operation: &str, raw: RawAnswer) -> Result<Answer, Error> {
    let retry_after = raw.header("retry-after").and_then(|value| value.trim().parse::<u32>().ok());
    if raw.status == 304 {
        return Err(Error::NotModified(raw.header("etag")));
    }
    let body = String::from_utf8_lossy(&raw.body).into_owned();
    if (200..300).contains(&raw.status) {
        if let Err(error) = serde_json::from_slice::<T>(&raw.body) {
            return Err(Error::Decode(format!("{operation}: {error}")));
        }
        return Ok(Answer {
            status: raw.status,
            etag: raw.header("etag"),
            schema_hash: raw.header("x-exponential-schema"),
            cache_tags: raw.header("x-exponential-cache-tags"),
            request_id: raw.header("x-request-id"),
            body,
        });
    }
    match serde_json::from_slice::<exponentialcms_client::models::Problem>(&raw.body) {
        Ok(problem) => Err(Error::Api(Problem {
            status: u16::try_from(problem.status).unwrap_or(raw.status),
            problem_type: problem.r#type,
            title: problem.title,
            code: serde_json::to_value(problem.code)
                .ok()
                .and_then(|value| value.as_str().map(str::to_string))
                .unwrap_or_default(),
            detail: problem.detail,
            request_id: problem.request_id.or_else(|| raw.header("x-request-id")),
            retry_after,
        })),
        Err(_) => Err(Error::Status(HttpStatus { status: raw.status, body, retry_after })),
    }
}
