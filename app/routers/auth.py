# routers/auth.py - POST /api/auth/register, POST /api/auth/login, GET /api/me
from fastapi import APIRouter, Depends

from ..database import connection
from ..deps import current_user
from ..schemas import LoginIn, RegisterIn
from ..services import auth_service, portfolio_service

router = APIRouter(tags=["auth"])


@router.post("/api/auth/register")
def register(data: RegisterIn):
    with connection() as conn:
        return auth_service.register_student(conn, data.full_name, data.email, data.password, data.group_name)


@router.post("/api/auth/login")
def login(data: LoginIn):
    with connection() as conn:
        return auth_service.login(conn, data.email, data.password)


@router.get("/api/me")
def me(user: dict = Depends(current_user)):
    data = {"user": auth_service.public_user(user)}
    if user["role"] == "student":
        with connection() as conn:
            data.update(portfolio_service.summary_for(conn, user["id"]))
    return data
