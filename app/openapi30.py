"""OpenAPI 3.1 -> 3.0.3.

FastAPI writes OpenAPI 3.1. Some tools (Cloudflare API Shield schema validation, for one) are built for 3.0, which
spells a few things differently: no `type: null` (use `nullable`), no `const`, boolean `exclusiveMinimum`, no siblings
next to a `$ref`, and Cloudflare also rejects `anyOf` in parameter schemas. This converts the document without changing
the original.
"""
import copy
from typing import Optional

METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
REMOVED = ("contentMediaType", "contentEncoding", "$defs", "$schema")


def _is_null(schema) -> bool:
    return isinstance(schema, dict) and schema.get("type") == "null"


def convert_schema(schema, in_parameter: bool = False):
    if not isinstance(schema, dict):
        return schema
    if "$ref" in schema:
        return {"$ref": schema["$ref"]}                 # 3.0 ignores whatever stands next to a $ref

    s = dict(schema)
    kind = s.get("type")
    if isinstance(kind, list):                          # type: [string, null]
        rest = [k for k in kind if k != "null"]
        if len(rest) != len(kind):
            s["nullable"] = True
        if len(rest) == 1:
            s["type"] = rest[0]
        else:
            del s["type"]
            if rest:
                s["anyOf"] = [{"type": k} for k in rest]
    if s.get("type") == "null":
        del s["type"]
        s["nullable"] = True
    if "const" in s:
        s["enum"] = [s.pop("const")]
    if "examples" in s:
        examples = s.pop("examples")
        if isinstance(examples, list) and examples and "example" not in s:
            s["example"] = examples[0]
    for keyword, bound in (("exclusiveMinimum", "minimum"), ("exclusiveMaximum", "maximum")):
        value = s.get(keyword)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            s[bound], s[keyword] = value, True
    if "prefixItems" in s:
        del s["prefixItems"]
        s.setdefault("items", {})
    for keyword in REMOVED:
        s.pop(keyword, None)

    if "anyOf" in s:
        members = s.pop("anyOf")
        if any(_is_null(m) for m in members):
            s["nullable"] = True
        rest = [convert_schema(m, in_parameter) for m in members if not _is_null(m)]
        if len(rest) == 1 or (in_parameter and rest):   # a parameter takes a single type, never a union
            only = rest[0]
            if "$ref" in only:
                s["allOf"] = s.get("allOf", []) + [only]
            else:
                s = {**only, **s}
        elif rest:
            s["anyOf"] = rest
    for keyword in ("allOf", "oneOf"):
        if keyword in s:
            s[keyword] = [convert_schema(m, in_parameter) for m in s[keyword]]
    if isinstance(s.get("properties"), dict):
        s["properties"] = {name: convert_schema(value) for name, value in s["properties"].items()}
    if isinstance(s.get("items"), dict):
        s["items"] = convert_schema(s["items"])
    if isinstance(s.get("additionalProperties"), dict):
        s["additionalProperties"] = convert_schema(s["additionalProperties"])
    if isinstance(s.get("not"), dict):
        s["not"] = convert_schema(s["not"])
    if in_parameter:
        s.pop("nullable", None)                         # the parameter is simply optional
    elif s.get("nullable") and isinstance(s.get("enum"), list) and None not in s["enum"]:
        s["enum"] = s["enum"] + [None]                  # 3.0.3: a nullable enum has to list null itself
    return s


def _convert_content(holder: dict) -> None:
    for media in (holder.get("content") or {}).values():
        if "schema" in media:
            media["schema"] = convert_schema(media["schema"])


def _convert_parameters(owner: dict) -> None:
    for parameter in owner.get("parameters", []):
        if "schema" in parameter:
            parameter["schema"] = convert_schema(parameter["schema"], in_parameter=True)


def _convert_operation(operation: dict) -> None:
    _convert_parameters(operation)
    if isinstance(operation.get("requestBody"), dict):
        _convert_content(operation["requestBody"])
    for response in (operation.get("responses") or {}).values():
        _convert_content(response)
        for header in (response.get("headers") or {}).values():
            if "schema" in header:
                header["schema"] = convert_schema(header["schema"])


def _refs(node, found: set) -> None:
    if isinstance(node, dict):
        reference = node.get("$ref")
        if isinstance(reference, str) and reference.startswith("#/components/schemas/"):
            found.add(reference.rsplit("/", 1)[1])
        for value in node.values():
            _refs(value, found)
    elif isinstance(node, list):
        for value in node:
            _refs(value, found)


def _prune_schemas(document: dict) -> None:
    schemas = document.get("components", {}).get("schemas", {})
    needed: set = set()
    _refs(document["paths"], needed)
    queue = list(needed)
    while queue:
        name = queue.pop()
        more: set = set()
        _refs(schemas.get(name, {}), more)
        for other in more - needed:
            needed.add(other)
            queue.append(other)
    document["components"]["schemas"] = {name: value for name, value in schemas.items() if name in needed}


def to_openapi_30(spec: dict, only_v1: bool = False, server: Optional[str] = None) -> dict:
    document = copy.deepcopy(spec)
    document["openapi"] = "3.0.3"
    document.pop("jsonSchemaDialect", None)
    document.pop("webhooks", None)
    if only_v1:
        document["paths"] = {path: item for path, item in document["paths"].items() if path.startswith("/v1/")}
    for item in document["paths"].values():
        _convert_parameters(item)
        for method in METHODS:
            if isinstance(item.get(method), dict):
                _convert_operation(item[method])
    components = document.setdefault("components", {})
    components["schemas"] = {name: convert_schema(value) for name, value in components.get("schemas", {}).items()}
    if only_v1:
        _prune_schemas(document)
    if server:
        document["servers"] = [{"url": server}]
    return document
