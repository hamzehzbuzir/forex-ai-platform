from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Request,
    Response,
    status,
)
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.exc import IntegrityError

from app.api.deps import DatabaseSession
from app.core.config import settings
from app.core.enums import SubscriptionPlan
from app.core.security import hash_password
from app.database.base import utc_now
from app.models.user import User
from app.schemas.auth import (
    AuthResponse,
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    RegisterRequest,
    TokenPair,
)
from app.schemas.common import MessageResponse
from app.schemas.user import UserResponse
from app.services.auth_service import (
    authenticate_user,
    get_user_by_email,
    issue_token_pair,
    normalize_email,
    revoke_refresh_token,
    rotate_refresh_token,
    validate_password_strength,
)

router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
)


def _set_refresh_cookie(response: Response, refresh_token: str) -> None:
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=refresh_token,
        max_age=settings.refresh_token_expire_days * 24 * 60 * 60,
        path=f"{settings.api_v1_prefix}/auth",
        secure=settings.refresh_cookie_secure,
        httponly=True,
        samesite=settings.refresh_cookie_samesite,
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        key=settings.refresh_cookie_name,
        path=f"{settings.api_v1_prefix}/auth",
        secure=settings.refresh_cookie_secure,
        httponly=True,
        samesite=settings.refresh_cookie_samesite,
    )


def _browser_tokens(tokens: TokenPair) -> TokenPair:
    if settings.expose_refresh_token:
        return tokens
    return tokens.model_copy(update={"refresh_token": None})


def _swagger_token_login_enabled() -> bool:
    # POST /auth/token exists only for the Swagger "Authorize" form, and it
    # returns the raw refresh token in its JSON body. Production turns the
    # docs off and must keep refresh tokens out of JavaScript, and the app
    # never calls this route, so it answers 404 there: no second password
    # endpoint with its own rate-limit budget.
    return not settings.is_production and settings.expose_refresh_token


async def _require_swagger_token_login() -> None:
    # Runs before the form is parsed, so a disabled route is a plain 404
    # whatever the request body holds.
    if not _swagger_token_login_enabled():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Not Found",
        )


def _resolve_refresh_token(
    payload_token: str | None,
    request: Request,
) -> str:
    token = payload_token or request.cookies.get(settings.refresh_cookie_name)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token is required.",
        )
    return token


@router.post(
    "/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register(
    payload: RegisterRequest,
    db: DatabaseSession,
    response: Response,
) -> AuthResponse:
    validate_password_strength(payload.password)

    email = normalize_email(str(payload.email))

    if await get_user_by_email(db, email):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account already exists with this email.",
        )

    user = User(
        full_name=payload.full_name.strip(),
        email=email,
        password_hash=hash_password(
            payload.password
        ),
        # Public registration can never grant a paid entitlement. Upgrades are
        # applied only by an authenticated billing webhook or an administrator.
        plan=SubscriptionPlan.STARTER,
    )

    db.add(user)

    try:
        await db.flush()
        tokens = await issue_token_pair(db, user)
        await db.commit()
        await db.refresh(user)
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account already exists with this email.",
        ) from exc

    if tokens.refresh_token is not None:
        _set_refresh_cookie(response, tokens.refresh_token)

    return AuthResponse(
        user=UserResponse.model_validate(user),
        tokens=_browser_tokens(tokens),
    )


@router.post(
    "/login",
    response_model=AuthResponse,
)
async def login(
    payload: LoginRequest,
    db: DatabaseSession,
    response: Response,
) -> AuthResponse:
    user = await authenticate_user(
        db,
        email=str(payload.email),
        password=payload.password,
    )

    user.last_login_at = utc_now()
    tokens = await issue_token_pair(db, user)

    await db.commit()
    await db.refresh(user)

    if tokens.refresh_token is not None:
        _set_refresh_cookie(response, tokens.refresh_token)

    return AuthResponse(
        user=UserResponse.model_validate(user),
        tokens=_browser_tokens(tokens),
    )


@router.post(
    "/token",
    response_model=TokenPair,
    summary="OAuth2 login for Swagger (development only)",
    dependencies=[Depends(_require_swagger_token_login)],
)
async def oauth2_token(
    db: DatabaseSession,
    form_data: Annotated[
        OAuth2PasswordRequestForm,
        Depends(),
    ],
) -> TokenPair:
    user = await authenticate_user(
        db,
        email=form_data.username,
        password=form_data.password,
    )

    user.last_login_at = utc_now()
    tokens = await issue_token_pair(db, user)

    await db.commit()
    return tokens


@router.post(
    "/refresh",
    response_model=AuthResponse,
)
async def refresh_tokens(
    payload: RefreshRequest,
    db: DatabaseSession,
    request: Request,
    response: Response,
) -> AuthResponse:
    refresh_token = _resolve_refresh_token(payload.refresh_token, request)
    user, tokens = await rotate_refresh_token(
        db,
        refresh_token,
    )

    await db.commit()
    await db.refresh(user)

    if tokens.refresh_token is not None:
        _set_refresh_cookie(response, tokens.refresh_token)

    return AuthResponse(
        user=UserResponse.model_validate(user),
        tokens=_browser_tokens(tokens),
    )


@router.post(
    "/logout",
    response_model=MessageResponse,
)
async def logout(
    payload: LogoutRequest,
    db: DatabaseSession,
    request: Request,
    response: Response,
) -> MessageResponse:
    refresh_token = _resolve_refresh_token(payload.refresh_token, request)
    await revoke_refresh_token(
        db,
        refresh_token,
    )
    await db.commit()
    _clear_refresh_cookie(response)

    return MessageResponse(
        message="Logged out successfully."
    )
