"""What the OpenAPI document says beyond the routes themselves: examples for path and query parameters, the answers of
pass-through endpoints, and the error answers of every /v1 operation. Documentation only: nothing here changes what
the API does. Applied once, when the document is built (see custom_openapi in app/main.py)."""
from dataclasses import dataclass
from typing import Optional

from pydantic.json_schema import models_json_schema

from app import schemas as s

PROBLEM = "application/problem+json"
REF = "#/components/schemas/"

# ---- parameter examples -------------------------------------------------------------------------------------------
# By name. Values are realistic and harmless; a parameter that already has a default or choices keeps those.
PARAM_EXAMPLES = {
    # paths
    "api_name": "openweather", "author_id": "OL34184A", "bucket": "example-bucket", "collection": "natural", "command_id": 1,
    "file_path": "docs/readme.txt", "identifier": "9780140328721", "notificationName": "Door opened", "role_name": "user",
    "slug": "discobox", "subject": "love", "subscriptionId": "sub-1", "type": "b", "user_id": 2, "work_id": "OL45883W",
    # weather and places
    "city": "Zurich", "lat": 47.3769, "lon": 8.5417, "text": "Bahnhofstrasse 1, Zurich", "ip": "8.8.8.8",
    # telephone
    "was": "Meier", "wo": "Zurich",
    # library
    "q": "fantastic mr fox", "title": "Fantastic Mr Fox", "author": "Roald Dahl", "isbn": "9780140328721", "bibkeys": "ISBN:9780140328721",
    # devices
    "action": "start", "before_id": 120,
    # telephone and library paging
    "pos": 1, "maxnum": 10, "sort": "new", "lang": "en",
    # pushcut
    "image": "https://example.com/image.png", "input": "yes", "devices": "iPhone", "isUpdate": False, "deviceId": "iPhone",
    "webhook": "https://example.com/hooks/door", "isLocalUrl": False, "shortcut": "Good Night", "homekit": "Living room off",
    "timeout": 60, "delay": 0, "identifier_": "night-1", "serverId": "my-server",
    # grade
    "X-Grade-Token": "YOUR_GRADE_TOKEN", "name": "Mathematics", "weight": "1", "grade": "5.5", "points": 40.0, "average": 5.25,
    "num_exams": 3, "exam_id": "1", "subject_id": "1", "details": "Algebra", "date": "2026-12-01", "username": "alice",
    "password": "YOUR_PASSWORD", "new_username": "alice2", "new_password": "YOUR_NEW_PASSWORD",
    # header of the device protocol
    "authorization": "Bearer dvc_YOUR_DEVICE_TOKEN",
}
# Where the same name means different things in different areas: (area, name) wins over the plain name.
AREA_EXAMPLES = {
    ("pushcut", "identifier"): "night-1", ("library", "identifier"): "9780140328721", ("library", "bucket"): "example-bucket",
    ("devices", "type"): "discobox", ("library", "type"): "b", ("nasa", "date"): "2026-12-09", ("grade", "date"): "2026-12-01",
    ("devices", "limit"): 50, ("library", "subject"): "love", ("library", "title"): "Fantastic Mr Fox", ("pushcut", "title"): "Backup finished",
    ("pushcut", "text"): "All 12 volumes were saved.", ("grade", "name"): "Mathematics",
}


def area(path: str) -> str:
    parts = [p for p in path.split("/") if p]
    if parts and parts[0].startswith("v") and parts[0][1:].isdigit():
        parts = parts[1:]
    return parts[0] if parts else ""


def add_parameter_examples(path: str, operation: dict) -> None:
    for parameter in operation.get("parameters", []):
        if "example" in parameter or "examples" in parameter:
            continue
        schema = parameter.get("schema", {})
        options = schema.get("anyOf") or [schema]
        if "default" in schema or any("enum" in o or "default" in o for o in options):
            continue
        key = (area(path), parameter["name"])
        if key in AREA_EXAMPLES:
            parameter["example"] = AREA_EXAMPLES[key]
        elif parameter["name"] in PARAM_EXAMPLES:
            parameter["example"] = PARAM_EXAMPLES[parameter["name"]]


# ---- answers of the pass-through endpoints --------------------------------------------------------------------------

@dataclass
class Doc:
    model: Optional[type] = None
    array: bool = False
    media: str = "application/json"
    example: Optional[str] = None
    description: Optional[str] = None


XML = Doc(media="application/xml", example=s.XML_EXAMPLE, description="XML, passed through unchanged.")
FILE = Doc(media="application/octet-stream", description="The file's bytes, with the type the Internet Archive reports.")
JPEG = Doc(media="image/jpeg", description="The picture.")

# (method, /v1 path) -> what the endpoint answers. The unversioned paths get the same through their successor.
UPSTREAM = {
    ("get", "/v1/weather/current"): Doc(s.WeatherCurrent, description="Current weather, as OpenWeather answers it."),
    ("get", "/v1/weather/forecasts/hourly"): Doc(s.WeatherHourly, description="Hourly forecast, as OpenWeather answers it."),
    ("get", "/v1/weather/forecasts/daily"): Doc(s.WeatherDaily, description="Daily forecast, as OpenWeather answers it."),
    ("get", "/v1/locations"): Doc(s.Geocoding, description="Address search, as Geoapify answers it."),
    ("get", "/v1/locations/by-ip"): Doc(s.IpLocation, description="Where the IP address is, as ipregistry answers it."),
    ("get", "/v1/telephone/entries"): XML,
    ("get", "/v1/nasa/apod"): Doc(s.Apod, description="Astronomy Picture of the Day."),
    ("get", "/v1/nasa/epic/{collection}/images"): Doc(s.EpicImage, array=True, description="The images of the latest day."),
    ("get", "/v1/nasa/epic/{collection}/dates"): Doc(s.EpicDates, description="The days that have images."),
    ("get", "/v1/library/search"): Doc(s.BookSearch),
    ("get", "/v1/library/books"): Doc(s.BookDetails),
    ("get", "/v1/library/covers/{type}/{identifier}"): JPEG,
    ("get", "/v1/library/works/{work_id}"): Doc(s.Work),
    ("get", "/v1/library/authors/{author_id}"): Doc(s.Author),
    ("get", "/v1/library/subjects/{subject}"): Doc(s.SubjectWorks),
    ("get", "/v1/library/archive/capacity"): XML,
    ("get", "/v1/library/archive/{bucket}/{file_path}"): FILE,
    ("head", "/v1/library/archive/{bucket}/{file_path}"): Doc(s.ArchiveFileInfo, description="The file's metadata, as JSON."),
    ("delete", "/v1/library/archive/{bucket}/{file_path}"): Doc(s.ArchiveDeleted),
    ("post", "/v1/emails"): Doc(s.EmailSent, description="The mail was handed to the mail provider."),
    ("post", "/v1/emails/to-users"): Doc(s.EmailSent, description="The mail was handed to the mail provider."),
    ("get", "/v1/pushcut/devices"): Doc(s.PushcutDevice, array=True),
    ("get", "/v1/pushcut/notifications"): Doc(s.PushcutNotification, array=True),
    ("post", "/v1/pushcut/notifications/{notificationName}/deliveries"): Doc(s.UpstreamObject, description="Pushcut's answer."),
    ("post", "/v1/pushcut/executions"): Doc(s.UpstreamObject, description="Pushcut's answer: the execution was scheduled."),
    ("get", "/v1/pushcut/subscriptions"): Doc(s.PushcutSubscription, array=True),
    ("post", "/v1/pushcut/subscriptions"): Doc(s.UpstreamObject, description="Pushcut's answer: the subscription."),
    ("delete", "/v1/pushcut/subscriptions/{subscriptionId}"): Doc(s.SuccessFlag),
}
for _method, _path in [("post", "/v1/grade/user/auth"), ("get", "/v1/grade/user"), ("patch", "/v1/grade/user"), ("delete", "/v1/grade/user"),
                       ("post", "/v1/grade/user"), ("get", "/v1/grade/subjects"), ("post", "/v1/grade/subjects"), ("put", "/v1/grade/subjects"),
                       ("delete", "/v1/grade/subjects"), ("get", "/v1/grade/exam"), ("post", "/v1/grade/exams"), ("put", "/v1/grade/exams"),
                       ("delete", "/v1/grade/exams"), ("get", "/v1/grade/subjects/exams")]:
    UPSTREAM[(_method, _path)] = Doc(s.UpstreamObject, description="The grade service's answer, passed through unchanged.")

MODELS = [s.Problem, s.ValidationProblem, s.UpstreamObject, s.SuccessFlag, s.WeatherCurrent, s.WeatherHourly, s.WeatherDaily, s.Geocoding,
          s.IpLocation, s.Apod, s.EpicImage, s.EpicDates, s.BookSearch, s.BookDetails, s.Work, s.Author, s.SubjectWorks, s.ArchiveFileInfo,
          s.ArchiveDeleted, s.EmailSent, s.PushcutDevice, s.PushcutNotification, s.PushcutSubscription]


def register_components(schema: dict) -> None:
    _, definitions = models_json_schema([(m, "serialization") for m in MODELS], ref_template=REF + "{model}")
    components = schema.setdefault("components", {}).setdefault("schemas", {})
    for name, definition in definitions.get("$defs", {}).items():
        components.setdefault(name, definition)


def success_code(operation: dict) -> Optional[str]:
    codes = sorted(code for code in operation.get("responses", {}) if code.startswith("2"))
    return codes[0] if codes else None


def document_success(operation: dict, doc: Doc) -> None:
    code = success_code(operation)
    if code is None or code == "204":
        return
    response = operation["responses"][code]
    if doc.description:
        response["description"] = doc.description
    if doc.model is None:
        content = {"schema": {"type": "string", "format": "binary"}} if not doc.media.endswith("xml") else {"schema": {"type": "string"}}
    else:
        content = {"schema": {"$ref": REF + doc.model.__name__}}
        if doc.array:
            content = {"schema": {"type": "array", "items": content["schema"]}}
    if doc.example:
        content["example"] = doc.example
    response["content"] = {doc.media: content}


# ---- errors ----------------------------------------------------------------------------------------------------------

ERROR_TEXT = {
    "401": "Not logged in, or the token is invalid, expired or revoked.",
    "403": "Your role is too low for this operation.",
    "404": "There is nothing with that id.",
    "422": "The request is not valid. The answer names the fields, never their values.",
    "429": "Too many requests: your hourly limit, or too many queued commands. `Retry-After` says how many seconds to wait.",
    "502": "The service behind this endpoint failed.",
    "503": "The service behind this endpoint is switched off or temporarily unavailable. `Retry-After` says when to try again.",
}
UPSTREAM_TAGS = {"weather", "geo", "telephone", "nasa", "library", "email", "pushcut", "grade"}
WITH_IDS = {"devices", "users", "apis", "roles"}


ERROR_DETAIL = {"401": "Not authenticated", "403": "Admin only", "404": "Not found", "429": "Too many requests",
                "502": "Upstream service unavailable", "503": "Upstream service temporarily unavailable"}


def problem_example(code: str) -> dict:
    """Each status shows its own example, not the one on the shared Problem schema."""
    from http import HTTPStatus
    return {"type": "about:blank", "title": HTTPStatus(int(code)).phrase, "status": int(code), "detail": ERROR_DETAIL[code]}


def problem(code: str, model: str = "Problem") -> dict:
    entry = {"schema": {"$ref": REF + model}}
    if model == "Problem":
        entry["example"] = problem_example(code)
    return {"description": ERROR_TEXT[code], "content": {PROBLEM: entry}}


def add_errors(path: str, operation: dict) -> None:
    role = operation.get("x-required-role", "public")
    first_tag = (operation.get("tags") or [""])[0]
    wanted = []
    if role not in ("public",):
        wanted.append("401")
    if role in ("admin", "superAdmin", "Root", "device"):
        wanted.append("403")
    if "{" in path and first_tag in WITH_IDS:
        wanted.append("404")
    if first_tag in UPSTREAM_TAGS and role != "public":
        wanted += ["429", "502", "503"]
    if first_tag == "devices" and path.endswith("/commands") and operation.get("requestBody"):
        wanted.append("429")
    responses = operation["responses"]
    for code in wanted:
        responses.setdefault(code, problem(code))
    for code, response in responses.items():                   # described by the route (login) but without a body: add it
        if code in ERROR_TEXT and code != "422" and "content" not in response:     # 422 is set below
            response["content"] = problem(code)["content"]
    takes_input = operation.get("requestBody") or any(p["in"] != "header" for p in operation.get("parameters", []))
    if takes_input:
        responses["422"] = problem("422", "ValidationProblem")


def apply(schema: dict, successor) -> None:
    """Add examples, pass-through answers and error answers to a finished OpenAPI document."""
    register_components(schema)
    for path, operations in schema["paths"].items():
        for method, operation in operations.items():
            if method not in ("get", "put", "post", "delete", "options", "head", "patch", "trace"):
                continue
            add_parameter_examples(path, operation)
            current = path if path.startswith("/v1/") else successor(path, method)
            doc = UPSTREAM.get((method, current))
            if doc:
                document_success(operation, doc)
            if path.startswith("/v1/"):
                add_errors(path, operation)
