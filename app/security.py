from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, OAuth2PasswordBearer
from sqlalchemy.orm import Session
from app.deps import get_db
from app.auth import decode_token, credential_version
import hmac
from app.models import User

# The token URL is what the Authorize button in Swagger UI calls: it shows a username/password form (OAuth2 password
# flow), fetches the token and sends it as a Bearer header on every request. Calls with a plain Bearer header work as before.
TOKEN_URL = "/v1/auth/oauth2/tokens"


class LoginScheme(OAuth2PasswordBearer):
    async def __call__(self, request: Request) -> HTTPAuthorizationCredentials:
        token = await super().__call__(request)          # raises 401 + WWW-Authenticate: Bearer when missing
        return HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)


bearer = LoginScheme(tokenUrl=TOKEN_URL, scheme_name="Login",
                     description="Log in with your username and password; the token is applied for you. "
                                 "You can also paste a token you got from `POST /v1/auth/tokens`.")

def get_current_user(
    creds: HTTPAuthorizationCredentials = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    payload = decode_token(creds.credentials)
    user_id = int(payload["sub"])

    user = db.query(User).filter(User.id == user_id).first()
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="User not found or inactive")
    if not hmac.compare_digest(payload['cv'], credential_version(db, user)):
        raise HTTPException(status_code=401, detail='Token revoked')
    return user

def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role not in ("admin", "superAdmin", "Root"):
        raise HTTPException(status_code=403, detail="Admin only")
    return user

def require_super_admin(user: User = Depends(get_current_user)) -> User:
    if user.role not in ("superAdmin", "Root"):
        raise HTTPException(status_code=403, detail="Super Admin only")
    return user

def require_root(user: User = Depends(get_current_user)) -> User:
    if user.role !="Root":
        raise HTTPException(status_code=403, detail="Root only")
    return user