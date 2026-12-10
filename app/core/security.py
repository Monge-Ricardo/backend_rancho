from datetime import datetime, timedelta, timezone
import hashlib
import hmac
from typing import Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt

from app.core.config import settings
from app.models.api_schemas import UserInfo

bearer_scheme = HTTPBearer(auto_error=False)
_SALT = b"rancho-gualaquiza-pbkdf2-salt-v1"


def _get_jwt_signing_key() -> str:
    raw = settings.JWT_SECRET_KEY.encode("utf-8")
    if len(raw) >= 32:
        return settings.JWT_SECRET_KEY
    return hashlib.sha256(raw).hexdigest()


def _hash_password(password: str) -> str:
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), _SALT, 120_000)
    return dk.hex()


def _verify_password(plain_password: str, hashed_password: str) -> bool:
    candidate = _hash_password(plain_password)
    return hmac.compare_digest(candidate, hashed_password)


def _get_users_db() -> dict[str, dict]:
    admin_user = settings.DEFAULT_ADMIN_USER.strip()
    aux_user = settings.DEFAULT_AUX_USER.strip()
    return {
        admin_user: {
            "username": admin_user,
            "password_hash": _hash_password(settings.DEFAULT_ADMIN_PASSWORD),
            "nombre": "Ecónomo Rancho Gualaquiza",
            "rol": "ADMIN",
        },
        aux_user: {
            "username": aux_user,
            "password_hash": _hash_password(settings.DEFAULT_AUX_PASSWORD),
            "nombre": "Administrador Batallón N.63",
            "rol": "SUPERVISOR",
        },
    }


def authenticate_user(username: str, password: str) -> Optional[UserInfo]:
    users = _get_users_db()
    record = users.get(username.strip())
    if not record:
        return None
    if not _verify_password(password, record["password_hash"]):
        return None
    return UserInfo(
        username=record["username"],
        nombre=record["nombre"],
        rol=record["rol"],
    )


def create_access_token(user: UserInfo) -> str:
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=settings.JWT_EXPIRE_MINUTES)
    payload = {
        "sub": user.username,
        "nombre": user.nombre,
        "rol": user.rol,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    return jwt.encode(payload, _get_jwt_signing_key(), algorithm=settings.JWT_ALGORITHM)


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> UserInfo:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No autenticado. Envíe el header Authorization: Bearer <token>.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = credentials.credentials
    try:
        payload = jwt.decode(
            token,
            _get_jwt_signing_key(),
            algorithms=[settings.JWT_ALGORITHM],
        )
        username = payload.get("sub")
        if not username:
            raise ValueError("Token sin subject")
        return UserInfo(
            username=str(username),
            nombre=str(payload.get("nombre") or username),
            rol=str(payload.get("rol") or "USER"),
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="La sesión ha expirado. Inicie sesión nuevamente.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token de autenticación inválido.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
