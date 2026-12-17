from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy.orm import Session

from app.auth import check_login_budget, create_token, verify_login
from app.deps import get_db

auth_router = APIRouter()

MAX_PASSWORD_BYTES = 16384


class LoginRequest(BaseModel):
    """The credentials of an account."""
    model_config = ConfigDict(json_schema_extra={"examples": [{"username": "alice", "password": "YOUR_PASSWORD"}]})

    username: str = Field(min_length=1, max_length=50, description="The account name.")
    password: str = Field(json_schema_extra={"format": "password", "writeOnly": True}, min_length=1,
                          description=f"The account password (at most {MAX_PASSWORD_BYTES} bytes). Never stored or logged.")

    @field_validator("password")
    @classmethod
    def _password_size(cls, value: str) -> str:
        if len(value.encode("utf-8")) > MAX_PASSWORD_BYTES:
            raise ValueError("password too long")
        return value


class TokenResponse(BaseModel):
    """A login token."""
    # token_type always comes back, so the response schema lists it as required.
    model_config = ConfigDict(json_schema_serialization_defaults_required=True,
                              json_schema_extra={"examples": [{"access_token": "eyJhbGciOi...", "token_type": "bearer"}]})

    access_token: str = Field(description="The token. Send it with every call as `Authorization: Bearer <access_token>`. "
                                          "It is valid for one hour and stops working when the account's password or role changes.")
    token_type: Literal["bearer"] = Field("bearer", description="Always `bearer`.")


LOGIN_RESPONSES = {
    401: {"description": "Bad credentials: wrong username or password, or the account is switched off. The answer never says which."},
    422: {"description": "The request body is not valid (missing field, wrong type, username over 50 characters, password over 16384 bytes)."},
    429: {"description": "Too many attempts for this account or from this address. `Retry-After` says how many seconds to wait."},
}


def issue_token(db: Session, request: Request, username: str, password: str) -> TokenResponse:
    """One login path for the JSON body and the Authorize form, so both share the attempt budget."""
    check_login_budget(db.get_bind(), username, request)
    user = verify_login(db, username, password)
    return TokenResponse(access_token=create_token(user))


# Login for accounts. Unversioned: POST /auth/login. In /v1 it is POST /v1/auth/tokens (see app/routes/v1.py).
@auth_router.post("/auth/login", tags=["auth"], response_model=TokenResponse, responses=LOGIN_RESPONSES,
                  summary="Log in and get a token")
def login(body: LoginRequest, request: Request, db: Session = Depends(get_db)):
    """Send the username and password as JSON; the answer holds the Bearer token for every other call."""
    return issue_token(db, request, body.username, body.password)


def login_form(request: Request, form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    """The same login as a form (OAuth2 password flow, RFC 6749 section 4.3). This is what the Authorize button in
    Swagger UI calls: enter the username and password there and the token is fetched and applied to every request.
    `client_id` and `client_secret` are not used and can stay empty."""
    try:
        body = LoginRequest(username=form.username, password=form.password)
    except ValidationError:
        raise HTTPException(422, "Invalid login data") from None
    return issue_token(db, request, body.username, body.password)
