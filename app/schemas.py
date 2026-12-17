"""Schemas that only describe answers, for the OpenAPI document and Swagger UI.

- Problem / ValidationProblem: what /v1 sends for every error (RFC 9457 problem details).
- The upstream models document the JSON of the providers this gateway passes through unchanged (OpenWeather, Geoapify,
  ipregistry, NASA, Open Library, Pushcut). They are documentation only: nothing is validated or filtered at runtime, so
  every field is optional and extra fields are kept. The gateway never rewrites a provider's answer.
The endpoints this API owns (users, devices, health ...) declare their own response_model next to their routes.
"""
from typing import Any, List, Optional

from pydantic import BaseModel, ConfigDict, Field, RootModel


def example(*values: dict) -> ConfigDict:
    return ConfigDict(json_schema_extra={"examples": list(values)})


class Open(BaseModel):
    """A provider's answer: known fields are listed, anything else is passed through unchanged."""
    model_config = ConfigDict(extra="allow")


# ---- errors -----------------------------------------------------------------------------------------------------

class Problem(BaseModel):
    """An error, as RFC 9457 problem details (`application/problem+json`). Only /v1 sends these."""
    model_config = example({"type": "about:blank", "title": "Unauthorized", "status": 401, "detail": "Not authenticated"})

    type: str = Field(description="Always `about:blank`: the title and status say everything.")
    title: str = Field(description="The HTTP status phrase.")
    status: int = Field(description="The HTTP status code.")
    detail: str = Field(description="What went wrong. Never echoes anything you sent.")


class ProblemError(BaseModel):
    loc: list[Any] = Field(description="Where the problem is: `body`, `query` or `path`, then the field.")
    type: str = Field(description="The kind of problem, for example `missing` or `string_too_long`.")
    msg: str = Field(description="Always `Invalid request value`: your input is never echoed back.")


class ValidationProblem(Problem):
    """The request was not valid: which fields, never their values."""
    model_config = example({"type": "about:blank", "title": "Unprocessable Entity", "status": 422,
                            "detail": "Request validation failed",
                            "errors": [{"loc": ["body", "username"], "type": "missing", "msg": "Invalid request value"}]})

    errors: list[ProblemError]


# ---- generic pass-through -----------------------------------------------------------------------------------------

class UpstreamObject(Open):
    """A JSON object passed through unchanged from the service behind this endpoint (its fields are not described here)."""
    model_config = ConfigDict(extra="allow", json_schema_extra={"examples": [{}]})


class SuccessFlag(Open):
    """Pushcut's answer when there is nothing more to say."""
    model_config = ConfigDict(extra="allow", json_schema_extra={"examples": [{"success": True}]})

    success: Optional[bool] = None


# ---- weather (OpenWeather) ---------------------------------------------------------------------------------------

class Coord(Open):
    lon: Optional[float] = None
    lat: Optional[float] = None


class WeatherCondition(Open):
    id: Optional[int] = None
    main: Optional[str] = Field(None, description="Group, for example `Clouds` or `Rain`.")
    description: Optional[str] = None
    icon: Optional[str] = None


class WeatherMain(Open):
    temp: Optional[float] = Field(None, description="Temperature, in the unit chosen with `units`.")
    feels_like: Optional[float] = None
    temp_min: Optional[float] = None
    temp_max: Optional[float] = None
    pressure: Optional[int] = Field(None, description="hPa")
    humidity: Optional[int] = Field(None, description="Percent")


class Wind(Open):
    speed: Optional[float] = None
    deg: Optional[int] = None
    gust: Optional[float] = None


class WeatherCurrent(Open):
    """Current weather, as OpenWeather's `/data/2.5/weather` answers it."""
    model_config = example({
        "coord": {"lon": 8.5391, "lat": 47.3667},
        "weather": [{"id": 803, "main": "Clouds", "description": "broken clouds", "icon": "04d"}],
        "base": "stations",
        "main": {"temp": 7.4, "feels_like": 5.1, "temp_min": 6.2, "temp_max": 8.5, "pressure": 1018, "humidity": 81},
        "visibility": 10000, "wind": {"speed": 3.6, "deg": 240},
        "clouds": {"all": 75}, "dt": 1765360800,
        "sys": {"country": "CH", "sunrise": 1765350000, "sunset": 1765380000},
        "timezone": 3600, "id": 2657896, "name": "Zürich", "cod": 200})

    coord: Optional[Coord] = None
    weather: Optional[list[WeatherCondition]] = None
    main: Optional[WeatherMain] = None
    wind: Optional[Wind] = None
    visibility: Optional[int] = None
    dt: Optional[int] = Field(None, description="Time of the data, Unix seconds UTC.")
    timezone: Optional[int] = Field(None, description="Shift from UTC, seconds.")
    id: Optional[int] = Field(None, description="OpenWeather city id.")
    name: Optional[str] = Field(None, description="City name.")
    cod: Optional[int] = None


class City(Open):
    id: Optional[int] = None
    name: Optional[str] = None
    coord: Optional[Coord] = None
    country: Optional[str] = None
    timezone: Optional[int] = None


class HourlyEntry(Open):
    dt: Optional[int] = None
    main: Optional[WeatherMain] = None
    weather: Optional[list[WeatherCondition]] = None
    wind: Optional[Wind] = None
    pop: Optional[float] = Field(None, description="Probability of precipitation, 0 to 1.")
    dt_txt: Optional[str] = None


class WeatherHourly(Open):
    """Hourly forecast, as OpenWeather's `/data/2.5/forecast/hourly` answers it."""
    model_config = example({
        "cod": "200", "message": 0, "cnt": 1,
        "list": [{"dt": 1765364400, "main": {"temp": 7.1, "feels_like": 4.9, "pressure": 1018, "humidity": 80},
                  "weather": [{"id": 500, "main": "Rain", "description": "light rain", "icon": "10d"}],
                  "wind": {"speed": 3.9, "deg": 238}, "pop": 0.4, "dt_txt": "2026-12-10 11:00:00"}],
        "city": {"id": 2657896, "name": "Zürich", "coord": {"lat": 47.3667, "lon": 8.5391}, "country": "CH", "timezone": 3600}})

    cod: Optional[str] = None
    message: Optional[float] = None
    cnt: Optional[int] = None
    list: Optional[List[HourlyEntry]] = None
    city: Optional[City] = None


class DailyTemperature(Open):
    day: Optional[float] = None
    min: Optional[float] = None
    max: Optional[float] = None
    night: Optional[float] = None
    eve: Optional[float] = None
    morn: Optional[float] = None


class DailyEntry(Open):
    dt: Optional[int] = None
    sunrise: Optional[int] = None
    sunset: Optional[int] = None
    temp: Optional[DailyTemperature] = None
    pressure: Optional[int] = None
    humidity: Optional[int] = None
    weather: Optional[list[WeatherCondition]] = None
    speed: Optional[float] = None
    deg: Optional[int] = None
    clouds: Optional[int] = None
    pop: Optional[float] = None


class WeatherDaily(Open):
    """Daily forecast, as OpenWeather's `/data/2.5/forecast/daily` answers it. `cnt` days (query parameter)."""
    model_config = example({
        "city": {"id": 2657896, "name": "Zürich", "coord": {"lon": 8.5391, "lat": 47.3667}, "country": "CH", "timezone": 3600},
        "cod": "200", "message": 0.1, "cnt": 1,
        "list": [{"dt": 1765364400, "sunrise": 1765350000, "sunset": 1765380000,
                  "temp": {"day": 7.4, "min": 3.2, "max": 8.5, "night": 4.0, "eve": 6.1, "morn": 3.9},
                  "pressure": 1018, "humidity": 81, "weather": [{"id": 803, "main": "Clouds", "description": "broken clouds", "icon": "04d"}],
                  "speed": 3.6, "deg": 240, "clouds": 75, "pop": 0.2}]})

    city: Optional[City] = None
    cod: Optional[str] = None
    message: Optional[float] = None
    cnt: Optional[int] = None
    list: Optional[List[DailyEntry]] = None


# ---- locations (Geoapify, ipregistry) -----------------------------------------------------------------------------

class Geocoding(Open):
    """Address search, as Geoapify's `/v1/geocode/search` answers it (a GeoJSON FeatureCollection)."""
    model_config = example({
        "type": "FeatureCollection",
        "features": [{"type": "Feature",
                      "properties": {"formatted": "Bahnhofstrasse 1, 8001 Zürich, Switzerland", "city": "Zürich", "country": "Switzerland",
                                     "country_code": "ch", "lat": 47.3769, "lon": 8.5417},
                      "geometry": {"type": "Point", "coordinates": [8.5417, 47.3769]}}],
        "query": {"text": "Bahnhofstrasse 1, Zürich", "parsed": {"housenumber": "1", "street": "Bahnhofstrasse", "city": "Zürich"}}})

    type: Optional[str] = None
    features: Optional[list[dict]] = Field(None, description="GeoJSON features; `properties` holds the address, `geometry` the point.")
    query: Optional[dict] = None


class IpLocation(Open):
    """Where an IP address is, as ipregistry answers it."""
    model_config = example({
        "ip": "8.8.8.8", "type": "IPv4",
        "location": {"city": "Mountain View", "country": {"code": "US", "name": "United States"}, "latitude": 37.386, "longitude": -122.0838,
                     "region": {"code": "US-CA", "name": "California"}},
        "time_zone": {"id": "America/Los_Angeles"}})

    ip: Optional[str] = None
    type: Optional[str] = None
    hostname: Optional[str] = None
    location: Optional[dict] = None
    time_zone: Optional[dict] = None


class EpicDates(RootModel[list[str]]):
    """The days that have EPIC images."""
    model_config = ConfigDict(json_schema_extra={"examples": [["2026-12-08", "2026-12-09"]]})


# ---- telephone (search.ch) and Open Library files ------------------------------------------------------------------

XML_EXAMPLE = '<?xml version="1.0" encoding="UTF-8"?><feed xmlns="http://www.w3.org/2005/Atom"><title>tel.search.ch</title></feed>'


# ---- NASA ------------------------------------------------------------------------------------------------------------

class Apod(Open):
    """Astronomy Picture of the Day, as NASA answers it."""
    model_config = example({
        "date": "2026-12-10", "title": "The Horsehead Nebula", "media_type": "image", "service_version": "v1",
        "explanation": "A dark cloud of gas and dust in the constellation Orion.",
        "url": "https://apod.nasa.gov/apod/image/2612/horsehead.jpg", "hdurl": "https://apod.nasa.gov/apod/image/2612/horsehead_big.jpg"})

    date: Optional[str] = None
    title: Optional[str] = None
    explanation: Optional[str] = None
    media_type: Optional[str] = Field(None, description="`image` or `video`.")
    url: Optional[str] = None
    hdurl: Optional[str] = None
    copyright: Optional[str] = None
    service_version: Optional[str] = None


class EpicImage(Open):
    """One Earth image from the DSCOVR satellite's EPIC camera."""
    model_config = example({
        "identifier": "20261209003633", "caption": "This image was taken by NASA's EPIC camera onboard the DSCOVR spacecraft",
        "image": "epic_1b_20261209003633", "version": "03", "date": "2026-12-09 00:31:45",
        "centroid_coordinates": {"lat": 11.0, "lon": -141.4}})

    identifier: Optional[str] = None
    caption: Optional[str] = None
    image: Optional[str] = Field(None, description="Image name; the picture itself lives at NASA.")
    version: Optional[str] = None
    date: Optional[str] = None
    centroid_coordinates: Optional[dict] = None


# ---- Open Library --------------------------------------------------------------------------------------------------

class BookSearch(Open):
    """Search results, as Open Library's `/search.json` answers it."""
    model_config = example({
        "numFound": 1, "start": 0, "numFoundExact": True,
        "docs": [{"key": "/works/OL45883W", "title": "Fantastic Mr Fox", "author_name": ["Roald Dahl"], "first_publish_year": 1970,
                  "isbn": ["9780140328721"], "language": ["eng"]}]})

    numFound: Optional[int] = None
    start: Optional[int] = None
    numFoundExact: Optional[bool] = None
    docs: Optional[list[dict]] = Field(None, description="One entry per match: `key`, `title`, `author_name`, `first_publish_year`, `isbn` ...")


class BookDetails(Open):
    """Book details keyed by the bibkey you asked for (`ISBN:...`, `OCLC:...`, `LCCN:...`, `OLID:...`)."""
    model_config = ConfigDict(extra="allow", json_schema_extra={"examples": [{
        "ISBN:9780140328721": {"title": "Fantastic Mr Fox", "authors": [{"name": "Roald Dahl"}], "number_of_pages": 96,
                               "publish_date": "1988", "url": "https://openlibrary.org/books/OL7353617M/Fantastic_Mr_Fox"}}]})


class Work(Open):
    """A work, as Open Library answers `/works/{id}.json`."""
    model_config = example({"key": "/works/OL45883W", "title": "Fantastic Mr Fox", "subjects": ["Foxes", "Children's stories"],
                            "authors": [{"author": {"key": "/authors/OL34184A"}, "type": {"key": "/type/author_role"}}],
                            "covers": [6498519]})

    key: Optional[str] = None
    title: Optional[str] = None
    description: Optional[Any] = Field(None, description="Text, or an object with the text under `value`.")
    subjects: Optional[list[str]] = None
    authors: Optional[list[dict]] = None
    covers: Optional[list[int]] = None


class Author(Open):
    """An author, as Open Library answers `/authors/{id}.json`."""
    model_config = example({"key": "/authors/OL34184A", "name": "Roald Dahl", "birth_date": "13 September 1916",
                            "death_date": "23 November 1990", "personal_name": "Roald Dahl"})

    key: Optional[str] = None
    name: Optional[str] = None
    birth_date: Optional[str] = None
    death_date: Optional[str] = None
    bio: Optional[Any] = None


class SubjectWorks(Open):
    """Books of a subject, as Open Library answers `/subjects/{name}.json`."""
    model_config = example({"key": "/subjects/love", "name": "love", "work_count": 2500,
                            "works": [{"key": "/works/OL45883W", "title": "Fantastic Mr Fox"}]})

    key: Optional[str] = None
    name: Optional[str] = None
    work_count: Optional[int] = None
    works: Optional[list[dict]] = None


class ArchiveFileInfo(BaseModel):
    """Metadata of a file at the Internet Archive."""
    model_config = example({"content_type": "application/pdf", "content_length": "1048576",
                            "last_modified": "Wed, 09 Dec 2026 10:00:00 GMT", "etag": '"abc123"'})

    content_type: Optional[str] = None
    content_length: Optional[str] = None
    last_modified: Optional[str] = None
    etag: Optional[str] = None


class ArchiveDeleted(BaseModel):
    model_config = example({"status": "deleted", "bucket": "example-bucket", "file": "docs/readme.txt"})

    status: str
    bucket: str
    file: str


# ---- email --------------------------------------------------------------------------------------------------------

class EmailSent(BaseModel):
    """The mail was handed to the mail provider."""
    model_config = ConfigDict(populate_by_name=True, extra="allow", json_schema_extra={"examples": [{
        "success": True, "email_id": "49a3999c-0ce1-4ea6-ab68-afcd6dc2e794", "to": ["user@example.com"], "user": "alice"}]})

    success: bool
    email_id: Optional[str] = Field(None, description="The provider's id of the mail.")
    to: list[str] = Field(description="The addresses it was sent to.")
    from_: Optional[str] = Field(None, alias="from", description="The sender (only for mails to gateway users).")
    user: str = Field(description="The account that sent it.")


# ---- Pushcut ------------------------------------------------------------------------------------------------------

class PushcutDevice(Open):
    model_config = example({"id": "iPhone"})

    id: Optional[str] = None


class PushcutNotification(Open):
    model_config = example({"id": "abc-123", "title": "Door opened"})

    id: Optional[str] = None
    title: Optional[str] = None


class PushcutSubscription(Open):
    model_config = example({"id": "sub-1", "url": "https://example.com/hooks/door", "isLocalUrl": False})

    id: Optional[str] = None
    url: Optional[str] = None
    isLocalUrl: Optional[bool] = None
