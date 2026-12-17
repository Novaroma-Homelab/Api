"""Every JSON request body has a realistic example, so Swagger UI's "Try it out" starts with sensible values instead of
"string". The examples must be valid for their models and must never hold anything that looks like a real secret."""
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

# Never send startup email.
import app.notifications
app.notifications.notify_startup_success = lambda: None
app.notifications.notify_startup_error = lambda error: None
from app.main import app

client = TestClient(app, raise_server_exceptions=False)
PLACEHOLDERS = {'string', 'stringstring', 'str', 'text', 'test', 'foo', 'bar'}
SECRET_FIELDS = {'password', 'access_token', 'token', 'secret', 'apikey', 'api_key'}


def spec():
    app.openapi_schema = None
    return client.get('/openapi.json').json()


def models():
    found, todo = {}, list(BaseModel.__subclasses__())
    while todo:
        cls = todo.pop()
        found.setdefault(cls.__name__, cls)
        todo.extend(cls.__subclasses__())
    return found


def bodies():
    """(method, path, schema name or None, resolved schema) for every JSON request body."""
    document = spec()
    for path, operations in document['paths'].items():
        for method, operation in operations.items():
            content = (operation.get('requestBody') or {}).get('content', {}).get('application/json')
            if not content:
                continue
            schema = content['schema']
            name = None
            if '$ref' in schema:
                name = schema['$ref'].rsplit('/', 1)[1]
                schema = document['components']['schemas'][name]
            yield method, path, name, schema


def walk(value, key=''):
    if isinstance(value, dict):
        for k, v in value.items():
            yield from walk(v, k)
    elif isinstance(value, list):
        for item in value:
            yield from walk(item, key)
    else:
        yield key, value


def test_there_are_request_bodies_to_check():
    assert len(list(bodies())) > 20


def test_every_request_body_has_an_example():
    missing = [f'{m.upper()} {p}' for m, p, name, schema in bodies() if not schema.get('examples')]
    assert not missing, missing


def test_examples_are_realistic_not_placeholders():
    for method, path, name, schema in bodies():
        for example in schema.get('examples', []):
            for key, value in walk(example):
                assert not (isinstance(value, str) and value.lower() in PLACEHOLDERS), f'{method} {path}: {key}={value!r}'


def test_examples_are_valid_for_their_models():
    known = models()
    for method, path, name, schema in bodies():
        if name:
            for example in schema['examples']:
                known[name].model_validate(example)       # raises when the example would be rejected


def test_examples_never_hold_a_real_looking_secret():
    for method, path, name, schema in bodies():
        for example in schema.get('examples', []):
            for key, value in walk(example):
                if key.lower() in SECRET_FIELDS and isinstance(value, str):
                    assert value.startswith('YOUR_') or value.endswith('...'), f'{method} {path}: {key}={value!r}'


def test_the_documented_examples_match_what_the_docs_promise():
    schemas = spec()['components']['schemas']
    assert schemas['CommandCreate']['examples'][0] == {'action': 'start'}
    assert schemas['UserUpdate']['examples'][0] == {'role': 'user'}        # a safe default for "Try it out"
    assert schemas['GrantBody']['examples'][0] == {'level': 'control'}
