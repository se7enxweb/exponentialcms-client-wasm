//! The functions of the world, natively: the request each one builds and the reading of the answer.

use exponentialcms_client_wasm::bindings::{
    Config, Error, GetContentByRemoteIdOptions, GetContentOptions, GetVersionOptions, Guest, ListChildrenOptions,
    ListClassesOptions, Order, ResolvePathOptions, SearchOptions, Sort,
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
    let answer = Component::get_version(config(), GetVersionOptions { if_none_match: None }).unwrap();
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
        if_none_match: None,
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
        url_alias: None,
        path: Some("/about us/company".to_string()),
        lang: Some("ger-DE".to_string()),
        image_aliases: None,
        if_none_match: Some("\"e0\"".to_string()),
    };
    Component::resolve_path(config(), options).unwrap();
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
    match Component::get_version(config(), GetVersionOptions { if_none_match: None }) {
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
        if_none_match: None,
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
    match Component::list_classes(config(), ListClassesOptions { if_none_match: None }) {
        Err(Error::Status(status)) => assert_eq!((status.status, status.body.as_str()), (502, "bad gateway")),
        other => panic!("{other:?}"),
    }
}

#[test]
fn a_base_url_that_is_not_http_is_refused() {
    let mut config = config();
    config.base_url = "ftp://www.example.com/api".to_string();
    assert!(matches!(
        Component::get_version(config, GetVersionOptions { if_none_match: None }),
        Err(Error::InvalidConfig(_))
    ));
    assert!(testing::sent().is_empty());
}

#[test]
fn resolve_sends_the_alias_as_url_alias_and_as_path() {
    testing::answer(ok(include_str!("fixtures/content.json")));
    Component::resolve(config(), "/about us".to_string()).unwrap();
    let sent = testing::sent();
    assert_eq!(
        sent[0].0.as_str(),
        "https://www.example.com/api/content/v1/resolve?urlAlias=%2Fabout+us&path=%2Fabout+us&lang=eng-GB"
    );
    assert_eq!(sent[0].2, "GET");
    assert_eq!(sent[0].3, None);
}

#[test]
fn a_write_sends_its_method_and_the_json_body() {
    testing::answer(ok(r#"{"status":"DONE","contentId":57,"nodeId":59,"version":null}"#));
    let answer = Component::editorial_location_move(config(), 59, r#"{"newParentNodeId":2}"#.to_string()).unwrap();
    assert!(answer.body.contains("\"nodeId\":59"));
    let sent = testing::sent();
    assert_eq!(sent[0].0.as_str(), "https://www.example.com/api/content/v1/editorial/locations/59/move");
    assert_eq!(sent[0].2, "POST");
    assert_eq!(sent[0].3.as_deref(), Some(r#"{"newParentNodeId":2}"#));
    assert_eq!(header(&sent[0].1, "content-type"), Some("application/json"));
}

#[test]
fn a_body_that_is_not_json_is_refused_before_sending() {
    assert!(matches!(
        Component::editorial_location_move(config(), 59, "not json".to_string()),
        Err(Error::InvalidArgument(_))
    ));
    assert!(testing::sent().is_empty());
}

#[test]
fn a_refused_write_gives_the_problem() {
    testing::answer(RawAnswer {
        status: 403,
        headers: Vec::new(),
        body: br#"{"type":"about:blank","title":"No","status":403,"code":"forbidden","requestId":"r2"}"#.to_vec(),
    });
    match Component::editorial_location_move(config(), 59, r#"{"newParentNodeId":2}"#.to_string()) {
        Err(Error::Api(problem)) => {
            assert_eq!(problem.status, 403);
            assert_eq!(problem.code, "forbidden");
            assert_eq!(problem.request_id.as_deref(), Some("r2"));
        }
        other => panic!("{other:?}"),
    }
}

#[test]
fn a_list_parameter_is_sent_comma_separated() {
    testing::answer(ok(r#"{"items":[]}"#));
    let options = exponentialcms_client_wasm::bindings::AccessCheckOptions { if_none_match: None };
    Component::access_check(config(), vec!["content/read".to_string(), "content/edit".to_string()], options).unwrap();
    assert_eq!(
        testing::sent()[0].0.as_str(),
        "https://www.example.com/api/content/v1/access/check?functions=content%2Fread%2Ccontent%2Fedit"
    );
}

#[test]
fn a_custom_tag_inside_a_custom_tag_is_read_as_the_contract_has_it() {
    testing::answer(ok(include_str!("fixtures/content.json")));
    let answer = Component::resolve(config(), "/about us".to_string()).unwrap();
    let content: serde_json::Value = serde_json::from_str(&answer.body).unwrap();
    let intro: exponentialcms_client::models::RichText =
        serde_json::from_value(content["fields"]["intro"].clone()).unwrap();
    let tag = &intro.custom_tags[0];
    assert_eq!(tag.name, "factbox");
    assert_eq!(tag.attributes[0].value.as_deref(), Some("Facts"));
    assert_eq!(tag.children[0].name, "note");
    assert_eq!(tag.children[0].tag, None);
    assert_eq!(tag.children[0].text.as_deref(), Some("Nested"));
}
