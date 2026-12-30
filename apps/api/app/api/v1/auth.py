from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import Principal, get_db, require_principal
from app.core.config import settings
from app.core.rate_limit import (
    RateLimitExceededError,
    auth_rate_limiter,
)
from app.models import UserRecord
from app.schemas.auth import AuthResponse, AuthUser, CsrfResponse, LoginRequest, RegisterRequest
from app.services.auth import (
    AuthenticationError,
    AuthSession,
    DuplicateEmailError,
    login,
    logout,
    logout_all,
    register,
    rotate_refresh_token,
)

router = APIRouter(prefix="/auth", tags=["authentication"])
_REFRESH_COOKIE = "rag_refresh"
_CSRF_COOKIE = "rag_csrf"
_COOKIE_PATH = f"{settings.api_v1_str}/auth"
_RATE_LIMITS: dict[str, int] = {
    "login": 10,
    "register": 5,
    "refresh": 20,
    "logout": 20,
}


def _set_auth_cookies(response: Response, auth_session: AuthSession) -> None:
    response.set_cookie(
        _REFRESH_COOKIE,
        auth_session.refresh_token,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="none" if settings.secure_cookies else "lax",
        max_age=settings.refresh_token_days * 24 * 60 * 60,
        path=_COOKIE_PATH,
    )
    response.set_cookie(
        _CSRF_COOKIE,
        auth_session.csrf_token,
        httponly=False,
        secure=settings.secure_cookies,
        samesite="none" if settings.secure_cookies else "lax",
        max_age=settings.refresh_token_days * 24 * 60 * 60,
        path=_COOKIE_PATH,
    )


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(
        _REFRESH_COOKIE,
        path=_COOKIE_PATH,
        secure=settings.secure_cookies,
        httponly=True,
        samesite="none" if settings.secure_cookies else "lax",
    )
    response.delete_cookie(
        _CSRF_COOKIE,
        path=_COOKIE_PATH,
        secure=settings.secure_cookies,
        samesite="none" if settings.secure_cookies else "lax",
    )


def _auth_response(response: Response, auth_session: AuthSession) -> AuthResponse:
    _set_auth_cookies(response, auth_session)
    return AuthResponse(
        access_token=auth_session.access_token,
        expires_in=settings.access_token_minutes * 60,
        csrf_token=auth_session.csrf_token,
        user=AuthUser(
            id=auth_session.user.id,
            email=auth_session.user.email,
            tenant_id=auth_session.tenant_id,
        ),
    )


def _check_origin(request: Request, *, required: bool) -> None:
    origin = request.headers.get("origin")
    if origin is None and not required:
        return
    if origin not in settings.cors_origins:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Request origin is not allowed",
        )


def _check_csrf(request: Request) -> None:
    import hmac

    cookie = request.cookies.get(_CSRF_COOKIE)
    header = request.headers.get("X-CSRF-Token")
    if not cookie or not header or not hmac.compare_digest(cookie, header):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="CSRF validation failed",
        )
    _check_origin(request, required=True)


async def _limit_auth_request(request: Request, bucket: str) -> None:
    identity = request.client.host if request.client is not None else "unknown"
    try:
        await auth_rate_limiter.check(
            bucket=bucket,
            identity=identity,
            limit=_RATE_LIMITS[bucket],
        )
    except RateLimitExceededError as error:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many authentication attempts",
            headers={"Retry-After": "60"},
        ) from error
    except RedisError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication rate limiter is unavailable",
        ) from error


def _auth_error() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired authentication credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def register_account(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db),
) -> AuthResponse:
    _check_origin(request, required=False)
    await _limit_auth_request(request, "register")
    try:
        auth_session = await register(
            session,
            email=str(payload.email),
            password=payload.password,
        )
    except DuplicateEmailError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        ) from error
    return _auth_response(response, auth_session)


@router.post("/login", response_model=AuthResponse)
async def login_account(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db),
) -> AuthResponse:
    _check_origin(request, required=False)
    await _limit_auth_request(request, "login")
    try:
        auth_session = await login(
            session,
            email=str(payload.email),
            password=payload.password,
        )
    except AuthenticationError as error:
        raise _auth_error() from error
    return _auth_response(response, auth_session)


@router.get("/csrf", response_model=CsrfResponse)
async def get_csrf_token(request: Request, response: Response) -> CsrfResponse:
    import secrets

    _check_origin(request, required=False)
    csrf_token = request.cookies.get(_CSRF_COOKIE)
    if not csrf_token:
        csrf_token = secrets.token_urlsafe(32)
        response.set_cookie(
            _CSRF_COOKIE,
            csrf_token,
            httponly=False,
            secure=settings.secure_cookies,
            samesite="none" if settings.secure_cookies else "lax",
            max_age=settings.refresh_token_days * 24 * 60 * 60,
            path=_COOKIE_PATH,
        )
    return CsrfResponse(csrf_token=csrf_token)


@router.post("/refresh", response_model=AuthResponse)
async def refresh_access_token(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db),
) -> AuthResponse:
    _check_csrf(request)
    await _limit_auth_request(request, "refresh")
    refresh_token = request.cookies.get(_REFRESH_COOKIE)
    if not refresh_token:
        _clear_auth_cookies(response)
        raise _auth_error()
    try:
        auth_session = await rotate_refresh_token(session, refresh_token)
    except AuthenticationError as error:
        _clear_auth_cookies(response)
        raise _auth_error() from error
    return _auth_response(response, auth_session)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout_account(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db),
) -> Response:
    _check_csrf(request)
    await _limit_auth_request(request, "logout")
    await logout(session, request.cookies.get(_REFRESH_COOKIE))
    _clear_auth_cookies(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
async def logout_all_sessions(
    response: Response,
    principal: Principal = Depends(require_principal),
    session: AsyncSession = Depends(get_db),
) -> Response:
    user = await session.get(UserRecord, principal.user_id)
    if user is not None:
        await logout_all(session, user)
    _clear_auth_cookies(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/me", response_model=AuthUser)
async def current_user(
    principal: Principal = Depends(require_principal),
) -> AuthUser:
    return AuthUser(
        id=principal.user_id,
        email=principal.email,
        tenant_id=principal.tenant_id,
    )
