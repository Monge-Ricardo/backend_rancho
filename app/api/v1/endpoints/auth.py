from fastapi import APIRouter, Depends, HTTPException, status

from app.core.security import authenticate_user, create_access_token, get_current_user
from app.models.api_schemas import LoginRequest, LoginResponse, UserInfo

router = APIRouter()


@router.post("/login", response_model=LoginResponse, summary="Iniciar sesión (App Móvil)")
def login(request: LoginRequest) -> LoginResponse:
    user = authenticate_user(request.username, request.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenciales incorrectas",
        )
    token = create_access_token(user)
    return LoginResponse(
        access_token=token,
        token_type="bearer",
        user=user,
    )


@router.get("/me", response_model=UserInfo, summary="Obtener perfil del usuario autenticado")
def read_me(current_user: UserInfo = Depends(get_current_user)) -> UserInfo:
    return current_user
