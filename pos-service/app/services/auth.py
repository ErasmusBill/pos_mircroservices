import uuid
from datetime import datetime, timedelta, timezone

from jose import JWTError, jwt
from passlib.context import CryptContext
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.user import RefreshToken, User, UserRole
from app.schemas.auth import UserRegister

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


def create_access_token(data: dict) -> tuple[str, int]:
    """Returns (token, expires_in_seconds)."""
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {**data, "exp": expire, "type": "access"}
    token = jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    return token, settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60


def create_refresh_token() -> tuple[str, datetime]:
    """Returns (raw_token, expires_at)."""
    raw = str(uuid.uuid4())
    expires_at = datetime.now(timezone.utc) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    return raw, expires_at


def decode_access_token(token: str) -> dict:
    return jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])


class AuthService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def register(self, data: UserRegister) -> User:
        # Verify uniqueness
        existing = await self.db.execute(
            select(User).where((User.username == data.username) | (User.email == data.email))
        )
        if existing.scalar_one_or_none():
            raise ValueError("Username or email already in use")

        user = User(
            username=data.username,
            email=data.email,
            hashed_password=hash_password(data.password),
            full_name=data.full_name,
            role=data.role,
        )
        self.db.add(user)
        await self.db.flush()
        return user

    async def authenticate(self, username: str, password: str) -> User:
        result = await self.db.execute(select(User).where(User.username == username))
        user = result.scalar_one_or_none()
        if not user or not verify_password(password, user.hashed_password):
            raise ValueError("Invalid credentials")
        if not user.is_active:
            raise PermissionError("Account is deactivated")
        return user

    async def create_token_pair(self, user: User) -> dict:
        access_token, expires_in = create_access_token(
            {"sub": str(user.id), "username": user.username, "role": user.role.value}
        )
        raw_refresh, expires_at = create_refresh_token()

        token_row = RefreshToken(
            user_id=user.id,
            token=raw_refresh,
            expires_at=expires_at,
        )
        self.db.add(token_row)
        await self.db.flush()

        return {
            "access_token": access_token,
            "refresh_token": raw_refresh,
            "token_type": "bearer",
            "expires_in": expires_in,
        }

    async def refresh(self, raw_token: str) -> dict:
        result = await self.db.execute(
            select(RefreshToken).where(RefreshToken.token == raw_token)
        )
        token_row = result.scalar_one_or_none()

        if not token_row:
            raise ValueError("Refresh token not found")
        if token_row.is_revoked:
            raise ValueError("Refresh token has been revoked")
        if token_row.expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc):
            raise ValueError("Refresh token has expired")

        # Rotate: revoke old, issue new
        token_row.is_revoked = True
        await self.db.flush()

        result = await self.db.execute(select(User).where(User.id == token_row.user_id))
        user = result.scalar_one()
        return await self.create_token_pair(user)

    async def revoke_token(self, raw_token: str) -> None:
        result = await self.db.execute(
            select(RefreshToken).where(RefreshToken.token == raw_token)
        )
        token_row = result.scalar_one_or_none()
        if token_row:
            token_row.is_revoked = True

    async def get_user_by_id(self, user_id: uuid.UUID) -> User | None:
        result = await self.db.execute(select(User).where(User.id == user_id))
        return result.scalar_one_or_none()

    async def change_password(self, user: User, current: str, new: str) -> None:
        if not verify_password(current, user.hashed_password):
            raise ValueError("Current password is incorrect")
        user.hashed_password = hash_password(new)
