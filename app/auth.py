import os
import jwt

from uuid import UUID
from datetime import datetime, timedelta, timezone
from app.models import Role

from fastapi import Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from app.database import SessionLocal
from app.models import User


JWT_SECRET = os.environ["JWT_SECRET"]
JWT_ALGORITHM = "HS256"
TOKEN_EXPIRY_MINUTES = 60

#Generates a signed JWT
def create_access_token(user_id: UUID, role: Role) -> str:

    now = datetime.now(timezone.utc)

    payload = {
        "sub": str(user_id),
        "role": role.value,
        "iat": now,
        "exp": now + timedelta(minutes=TOKEN_EXPIRY_MINUTES)
    }

    return jwt.encode(
        payload,
        JWT_SECRET,
        algorithm=JWT_ALGORITHM
    )

security = HTTPBearer(auto_error=False)

#Verifies JWT and identifies the user
async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security)
):
    unauthorized = HTTPException(
        status_code=401,
        detail="Invalid or expired token",
        headers={"WWW-Authenticate": "Bearer"}
    )

    if credentials is None:
        raise unauthorized

    try:
        payload = jwt.decode(
            credentials.credentials,
            JWT_SECRET,
            algorithms=[JWT_ALGORITHM],
            options={
                "require": ["sub", "role", "iat", "exp"]
            }
        )

        user_id = UUID(payload["sub"])
        role = Role(payload["role"])

    except (jwt.InvalidTokenError, ValueError, TypeError):
        raise unauthorized

    async with SessionLocal() as session:
        user = await session.get(User, user_id)

        if user is None or user.role != role:
            raise unauthorized

        return user

def require_roles(*allowed_roles: Role):

    async def check_role(
        user: User = Depends(get_current_user)
    ) -> User:

        if user.role not in allowed_roles:
            raise HTTPException(
                status_code=403,
                detail="Insufficient permissions"
            )

        return user

    return check_role