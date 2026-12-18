// The component transpiled by jco (npm run transpile), called from Node.js against tests/mock_server.py.
import assert from 'node:assert/strict';
import { test } from 'node:test';

import * as client from './out/exponentialcms-client.js';

const port = process.env.MOCK_PORT ?? '8765';
const config = {
  baseUrl: `http://127.0.0.1:${port}/api/content/v1`,
  language: 'eng-GB',
  token: 'expk_test',
};

test('getVersion gives the version and its headers', () => {
  const answer = client.getVersion(config, {});
  assert.equal(answer.status, 200);
  assert.equal(answer.schemaHash, 'da5fb4df49c5');
  assert.equal(JSON.parse(answer.body).kernel, '6.0.15stable');
});

test('listChildren sends its options', () => {
  const answer = client.listChildren(config, 2, { limit: 2, sort: 'published', order: 'desc' });
  const page = JSON.parse(answer.body);
  assert.ok(Array.isArray(page.items));
  assert.equal(page.items[0].id, 57);
});

test('getContent, resolvePath and search', () => {
  assert.equal(JSON.parse(client.getContent(config, 57, {}).body).id, 57);
  assert.equal(JSON.parse(client.resolve(config, '/news/hello').body).id, 57);
  assert.equal(JSON.parse(client.resolvePath(config, { urlAlias: '/news/hello', path: '/news/hello' }).body).id, 57);
  assert.equal(client.search(config, 'hello world', { parentLocationId: 2 }).status, 200);
  assert.equal(JSON.parse(client.listClasses(config, {}).body).items[0].identifier, 'article');
});

test('a write sends its JSON body', () => {
  const answer = client.editorialLocationMove(config, 59, JSON.stringify({ newParentNodeId: 2 }));
  assert.equal(JSON.parse(answer.body).nodeId, 59);
  assert.throws(() => client.editorialLocationMove(config, 59, JSON.stringify({ newParentNodeId: 3 })), (error) => {
    assert.equal(error.payload.tag, 'api');
    assert.equal(error.payload.val.code, 'forbidden');
    return true;
  });
});

test('an error answer is a ComponentError with the problem details', () => {
  assert.throws(() => client.getContent(config, 1, {}), (error) => {
    assert.equal(error.payload.tag, 'api');
    assert.equal(error.payload.val.status, 404);
    assert.equal(error.payload.val.code, 'not_found');
    return true;
  });
});

test('304 for a current ETag', () => {
  assert.throws(() => client.getContent(config, 57, { ifNoneMatch: '"content.json"' }), (error) => {
    assert.equal(error.payload.tag, 'not-modified');
    return true;
  });
});
