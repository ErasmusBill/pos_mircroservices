from fastapi import APIRouter, Depends, HTTPException, Request, status
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import settings
from app.dependencies import get_auth_service, get_current_user
from app.models.user import User
from app.schemas.auth import (
    AccessToken,
    PasswordChange,
    RefreshRequest,
    TokenPair,
    UserLogin,
    UserOut,
    UserRegister,
    UserUpdate,
)
from app.schemas.common import MessageResponse
from app.services.auth import AuthService

router = APIRouter(prefix="/auth", tags=["Authentication"])
limiter = Limiter(key_func=get_remote_address)


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
@limiter.limit(settings.RATE_LIMIT_AUTH)
async def register(
    request: Request,
    data: UserRegister,
    service: AuthService = Depends(get_auth_service),
) -> UserOut:
    """Register a new staff account."""
    try:
        user = await service.register(data)
        return UserOut.model_validate(user)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))


@router.post("/login", response_model=TokenPair)
@limiter.limit(settings.RATE_LIMIT_AUTH)
async def login(
    request: Request,
    data: UserLogin,
    service: AuthService = Depends(get_auth_service),
) -> TokenPair:
    """Obtain access + refresh token pair."""
    try:
        user = await service.authenticate(data.username, data.password)
        tokens = await service.create_token_pair(user)
        return TokenPair(**tokens)
    except (ValueError, PermissionError) as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(e),
            headers={"WWW-Authenticate": "Bearer"},
        )


@router.post("/refresh", response_model=TokenPair)
@limiter.limit("30/minute")
async def refresh_token(
    request: Request,
    data: RefreshRequest,
    service: AuthService = Depends(get_auth_service),
) -> TokenPair:
    """Rotate refresh token and issue new access token."""
    try:
        tokens = await service.refresh(data.refresh_token)
        return TokenPair(**tokens)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(e))


@router.post("/logout", response_model=MessageResponse)
async def logout(
    data: RefreshRequest,
    current_user: User = Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
) -> MessageResponse:
    """Revoke refresh token (logout)."""
    await service.revoke_token(data.refresh_token)
    return MessageResponse(message="Logged out successfully")


@router.get("/me", response_model=UserOut)
async def get_me(current_user: User = Depends(get_current_user)) -> UserOut:
    """Get currently authenticated user profile."""
    return UserOut.model_validate(current_user)


@router.patch("/me", response_model=UserOut)
async def update_me(
    data: UserUpdate,
    current_user: User = Depends(get_current_user),
) -> UserOut:
    """Update own profile details."""
    updates = data.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(current_user, field, value)
    return UserOut.model_validate(current_user)


@router.post("/me/change-password", response_model=MessageResponse)
async def change_password(
    data: PasswordChange,
    current_user: User = Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
) -> MessageResponse:
    """Change own password."""
    try:
        await service.change_password(current_user, data.current_password, data.new_password)
        return MessageResponse(message="Password updated successfully")
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
