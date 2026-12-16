//! The functions of the world, natively: the request each one builds and the reading of the answer.

use exponentialcms_client_wasm::bindings::{
    Config, Error, GetContentByRemoteIdOptions, GetContentOptions, Guest, ListChildrenOptions, Order,
    ResolvePathOptions, SearchOptions, Sort,
};
use exponentialcms_client_wasm::client::RawAnswer;
use exponentialcms_client_wasm::transport::testing;
use exponentialcms_client_wasm::Component;

fn config() -> Config {
    Config {
        base_url: "https://www.example.com/api/content/v1/".to_string(),
        language: Some("eng-GB".to_string()),
        image_aliases: None,
        token: Some("expk_test".to_string()),
        user_agent: None,
        timeout_ms: None,
    }
}

fn ok(body: &str) -> RawAnswer {
    RawAnswer {
        status: 200,
        headers: vec![
            ("etag".to_string(), "\"e1\"".to_string()),
            ("x-exponential-schema".to_string(), "da5fb4df49c5".to_string()),
        ],
        body: body.as_bytes().to_vec(),
    }
}

fn header<'a>(headers: &'a [(String, String)], name: &str) -> Option<&'a str> {
    headers.iter().find(|(set, _)| set == name).map(|(_, value)| value.as_str())
}

#[test]
fn the_component_follows_the_contract_of_the_rust_client() {
    assert_eq!(exponentialcms_client_wasm::SCHEMA_HASH, exponentialcms_client::SCHEMA_HASH);
}

#[test]
fn get_version_reads_the_version() {
    testing::answer(ok(include_str!("fixtures/version.json")));
    let answer = Component::get_version(config()).unwrap();
    assert_eq!(answer.status, 200);
    assert_eq!(answer.etag.as_deref(), Some("\"e1\""));
    assert_eq!(answer.schema_hash.as_deref(), Some("da5fb4df49c5"));
    let sent = testing::sent();
    assert_eq!(sent[0].0.as_str(), "https://www.example.com/api/content/v1/version");
    assert_eq!(header(&sent[0].1, "authorization"), Some("Bearer expk_test"));
    assert!(header(&sent[0].1, "user-agent").unwrap().starts_with("exponentialcms-client-wasm/"));
}

#[test]
fn list_children_sends_its_parameters_and_the_language() {
    testing::answer(ok(include_str!("fixtures/page.json")));
    let options = ListChildrenOptions {
        lang: None,
        image_aliases: None,
        limit: Some(2),
        offset: None,
        cursor: None,
        sort: Some(Sort::ClassIdentifier),
        order: Some(Order::Desc),
        class: Some("article,folder".to_string()),
        depth: None,
    };
    let answer = Component::list_children(config(), 2, options).unwrap();
    assert!(answer.body.contains("\"items\""));
    let sent = testing::sent();
    assert_eq!(
        sent[0].0.as_str(),
        "https://www.example.com/api/content/v1/locations/2/children?limit=2&sort=CLASS_IDENTIFIER&order=DESC&class=article%2Cfolder&lang=eng-GB"
    );
}

#[test]
fn a_path_segment_and_a_query_value_are_encoded() {
    testing::answer(ok(include_str!("fixtures/content.json")));
    let options = ResolvePathOptions {
        lang: Some("ger-DE".to_string()),
        image_aliases: None,
        if_none_match: Some("\"e0\"".to_string()),
    };
    Component::resolve_path(config(), "/about us/company".to_string(), options).unwrap();
    let sent = testing::sent();
    assert_eq!(
        sent[0].0.as_str(),
        "https://www.example.com/api/content/v1/resolve?path=%2Fabout+us%2Fcompany&lang=ger-DE"
    );
    assert_eq!(header(&sent[0].1, "if-none-match"), Some("\"e0\""));

    testing::answer(ok(include_str!("fixtures/content.json")));
    let options = GetContentByRemoteIdOptions { lang: None, image_aliases: None, if_none_match: None };
    let _ = Component::get_content_by_remote_id(config(), "a/b c".to_string(), options);
    assert_eq!(testing::sent()[0].0.path(), "/api/content/v1/content/remote/a%2Fb%20c");
}

#[test]
fn an_answer_that_is_not_the_contract_is_a_decode_error() {
    testing::answer(ok("{\"api\": \"one\"}"));
    match Component::get_version(config()) {
        Err(Error::Decode(message)) => assert!(message.starts_with("getVersion")),
        other => panic!("{other:?}"),
    }
}

#[test]
fn problem_details_are_an_api_error() {
    testing::answer(RawAnswer {
        status: 429,
        headers: vec![("retry-after".to_string(), "7".to_string())],
        body:
            br#"{"type":"about:blank","title":"Too many requests","status":429,"code":"rate_limited","requestId":"r1"}"#
                .to_vec(),
    });
    let options = SearchOptions {
        class: None,
        parent_location_id: Some(2),
        lang: None,
        image_aliases: None,
        limit: None,
        offset: None,
        cursor: None,
    };
    match Component::search(config(), "hello".to_string(), options) {
        Err(Error::Api(problem)) => {
            assert_eq!(problem.status, 429);
            assert_eq!(problem.code, "rate_limited");
            assert_eq!(problem.retry_after, Some(7));
            assert_eq!(problem.request_id.as_deref(), Some("r1"));
        }
        other => panic!("{other:?}"),
    }
    assert_eq!(
        testing::sent()[0].0.as_str(),
        "https://www.example.com/api/content/v1/search?q=hello&parentLocationId=2&lang=eng-GB"
    );
}

#[test]
fn not_modified_and_plain_errors() {
    testing::answer(RawAnswer {
        status: 304,
        headers: vec![("etag".to_string(), "\"e1\"".to_string())],
        body: Vec::new(),
    });
    assert!(matches!(
        Component::get_content(
            config(),
            57,
            GetContentOptions { lang: None, image_aliases: None, if_none_match: None }
        ),
        Err(Error::NotModified(Some(_)))
    ));
    testing::answer(RawAnswer { status: 502, headers: Vec::new(), body: b"bad gateway".to_vec() });
    match Component::list_classes(config()) {
        Err(Error::Status(status)) => assert_eq!((status.status, status.body.as_str()), (502, "bad gateway")),
        other => panic!("{other:?}"),
    }
}

#[test]
fn a_base_url_that_is_not_http_is_refused() {
    let mut config = config();
    config.base_url = "ftp://www.example.com/api".to_string();
    assert!(matches!(Component::get_version(config), Err(Error::InvalidConfig(_))));
    assert!(testing::sent().is_empty());
}
