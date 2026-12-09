"""/openapi-3.0.json: the API description converted from the OpenAPI 3.1 that FastAPI writes to 3.0.3, for tools that
only read 3.0 (Cloudflare API Shield schema validation)."""
import copy

import pytest
from fastapi.testclient import TestClient
from openapi_spec_validator import validate

# Never send startup email.
import app.notifications
app.notifications.notify_startup_success = lambda: None
app.notifications.notify_startup_error = lambda error: None
from app.main import app
from app.openapi30 import to_openapi_30

client = TestClient(app, raise_server_exceptions=False)


def spec(paths=None, schemas=None):
    return {'openapi': '3.1.0', 'info': {'title': 't', 'version': '1'}, 'paths': paths or {},
            'components': {'schemas': schemas or {}}}


def operation(**extra):
    return {'responses': {'200': {'description': 'ok'}}, **extra}


# ---- the converter ----------------------------------------------------------------------------------------------

def test_the_version_becomes_3_0_3():
    assert to_openapi_30(spec())['openapi'] == '3.0.3'


def test_optional_values_become_nullable():
    schemas = {'A': {'type': 'object', 'properties': {
        'x': {'anyOf': [{'type': 'string'}, {'type': 'null'}], 'title': 'X'},
        'y': {'anyOf': [{'$ref': '#/components/schemas/B'}, {'type': 'null'}]},
        'z': {'anyOf': [{'type': 'string'}, {'type': 'integer'}, {'type': 'null'}]}}},
        'B': {'type': 'object'}}
    props = to_openapi_30(spec(schemas=schemas))['components']['schemas']['A']['properties']
    assert props['x'] == {'type': 'string', 'nullable': True, 'title': 'X'}
    assert props['y'] == {'allOf': [{'$ref': '#/components/schemas/B'}], 'nullable': True}
    assert props['z'] == {'anyOf': [{'type': 'string'}, {'type': 'integer'}], 'nullable': True}


def test_a_nullable_list_of_values_lists_null_too():
    schemas = {'A': {'type': 'object', 'properties': {
        'health': {'anyOf': [{'type': 'string', 'enum': ['ok', 'warning']}, {'type': 'null'}]},
        'kind': {'type': 'string', 'enum': ['a', 'b']}}}}
    props = to_openapi_30(spec(schemas=schemas))['components']['schemas']['A']['properties']
    assert props['health'] == {'type': 'string', 'enum': ['ok', 'warning', None], 'nullable': True}
    assert props['kind'] == {'type': 'string', 'enum': ['a', 'b']}


def test_parameter_schemas_never_contain_anyOf():
    paths = {'/p': {'get': operation(parameters=[
        {'name': 'q', 'in': 'query', 'required': False, 'schema': {'anyOf': [{'type': 'string'}, {'type': 'null'}], 'title': 'Q'}},
        {'name': 'n', 'in': 'query', 'required': False, 'schema': {'anyOf': [{'type': 'integer'}, {'type': 'string'}]}}])}}
    parameters = to_openapi_30(spec(paths))['paths']['/p']['get']['parameters']
    assert parameters[0]['schema'] == {'type': 'string', 'title': 'Q'}
    assert parameters[1]['schema'] == {'type': 'integer'}


def test_other_31_keywords_are_rewritten_for_30():
    schemas = {'A': {'type': 'object', 'properties': {
        'kind': {'const': 'device'},
        'age': {'type': 'integer', 'exclusiveMinimum': 0, 'exclusiveMaximum': 10},
        'maybe': {'type': ['string', 'null']},
        'named': {'$ref': '#/components/schemas/B', 'description': 'ignored next to a $ref in 3.0'},
        'blob': {'type': 'string', 'contentMediaType': 'image/png', 'examples': ['a', 'b']},
        'nothing': {'type': 'null'}}},
        'B': {'type': 'object'}}
    props = to_openapi_30(spec(schemas=schemas))['components']['schemas']['A']['properties']
    assert props['kind'] == {'enum': ['device']}
    assert props['age'] == {'type': 'integer', 'minimum': 0, 'exclusiveMinimum': True, 'maximum': 10, 'exclusiveMaximum': True}
    assert props['maybe'] == {'type': 'string', 'nullable': True}
    assert props['named'] == {'$ref': '#/components/schemas/B'}
    assert props['blob'] == {'type': 'string', 'example': 'a'}
    assert props['nothing'] == {'nullable': True}


def test_request_and_response_bodies_are_converted_too():
    body = {'content': {'application/json': {'schema': {'anyOf': [{'type': 'string'}, {'type': 'null'}]}}}}
    paths = {'/b': {'post': operation(requestBody=body, responses={'200': {'description': 'ok', 'content': {'application/json': {'schema': {'type': ['integer', 'null']}}}}})}}
    out = to_openapi_30(spec(paths))['paths']['/b']['post']
    assert out['requestBody']['content']['application/json']['schema'] == {'type': 'string', 'nullable': True}
    assert out['responses']['200']['content']['application/json']['schema'] == {'type': 'integer', 'nullable': True}


def test_the_input_is_not_changed():
    original = spec({'/p': {'get': operation(parameters=[{'name': 'q', 'in': 'query', 'schema': {'anyOf': [{'type': 'string'}, {'type': 'null'}]}}])}},
                    {'A': {'const': 1}})
    snapshot = copy.deepcopy(original)
    to_openapi_30(original)
    assert original == snapshot


def test_the_v1_scope_keeps_only_v1_paths_and_the_schemas_they_need():
    schemas = {'A': {'type': 'object', 'properties': {'c': {'$ref': '#/components/schemas/C'}}}, 'B': {'type': 'object'}, 'C': {'type': 'object'}}
    ref = lambda name: {'content': {'application/json': {'schema': {'$ref': f'#/components/schemas/{name}'}}}}
    paths = {'/v1/a': {'post': operation(requestBody=ref('A'))}, '/old': {'post': operation(requestBody=ref('B'))}}
    out = to_openapi_30(spec(paths, schemas), only_v1=True)
    assert list(out['paths']) == ['/v1/a']
    assert sorted(out['components']['schemas']) == ['A', 'C']


def test_the_server_address_is_added_when_given():
    assert to_openapi_30(spec(), server='https://api.example')['servers'] == [{'url': 'https://api.example'}]
    assert 'servers' not in to_openapi_30(spec())


# ---- the real document -------------------------------------------------------------------------------------------

def export(scope=None):
    app.openapi_schema = None
    return client.get('/openapi-3.0.json', params={'scope': scope} if scope else None)


def walk(node):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk(value)


def operations(document):
    return {(method, path, op.get('operationId')) for path, item in document['paths'].items()
            for method, op in item.items() if method in ('get', 'post', 'put', 'patch', 'delete', 'head')}


def test_the_export_is_public_json_and_a_valid_openapi_30_document():
    response = export()
    assert response.status_code == 200 and response.headers['content-type'].startswith('application/json')
    document = response.json()
    assert document['openapi'].startswith('3.0.')
    validate(document)


def test_the_v1_export_is_valid_and_has_only_v1_paths():
    document = export('v1').json()
    validate(document)
    assert document['paths'] and all(path.startswith('/v1/') for path in document['paths'])


def test_nothing_from_31_is_left_in_the_export():
    for node in walk(export().json()):
        assert node.get('type') != 'null' and not isinstance(node.get('type'), list)
        assert 'const' not in node and 'prefixItems' not in node and 'contentMediaType' not in node
    for item in export().json()['paths'].values():
        for op in item.values():
            for parameter in op.get('parameters', []):
                assert 'anyOf' not in parameter['schema'] and 'oneOf' not in parameter['schema']


def test_the_export_describes_the_same_operations_as_the_original():
    app.openapi_schema = None
    original = client.get('/openapi.json').json()
    assert operations(export().json()) == operations(original)


def test_the_export_itself_is_not_part_of_the_documented_api():
    app.openapi_schema = None
    assert '/openapi-3.0.json' not in client.get('/openapi.json').json()['paths']
    assert '/openapi-3.0.json' not in export().json()['paths']


def test_an_unknown_scope_is_refused():
    assert export('bogus').status_code == 422
