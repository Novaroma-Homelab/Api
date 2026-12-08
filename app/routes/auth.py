from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.auth import check_login_budget, create_token, verify_login
from app.deps import get_db

auth_router = APIRouter()


# Login for accounts. Unversioned: POST /auth/login. In /v1 it is POST /v1/auth/tokens (see app/routes/v1.py).
@auth_router.post("/auth/login", tags=["auth"])
def login(body: dict, request: Request, db: Session = Depends(get_db)):
    username = body.get("username", "")
    password = body.get("password", "")
    if (not isinstance(username, str) or not isinstance(password, str)
            or len(username) > 50 or len(password.encode('utf-8')) > 16384):
        raise HTTPException(400, 'Invalid login data')
    check_login_budget(db.get_bind(), username, request)
    user = verify_login(db, username, password)
    return {"access_token": create_token(user), "token_type": "bearer"}
