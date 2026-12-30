"""Kullanıcı, profil ve rıza uç noktaları."""

from fastapi import APIRouter, HTTPException, status

from app.core.security import create_access_token
from app.users import service
from app.users.deps import CurrentUser, DbSession
from app.users.schemas import (
    ConsentRequest,
    ConsentResponse,
    LoginRequest,
    MemoryData,
    ProfileData,
    ProfileSection,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)

auth_router = APIRouter(prefix="/auth", tags=["kimlik"])
me_router = APIRouter(prefix="/me", tags=["hesabım"])


@auth_router.post("/register", status_code=status.HTTP_201_CREATED)
def register(body: RegisterRequest, db: DbSession) -> TokenResponse:
    """Takma adla kayıt olur. E-posta veya gerçek ad istenmez."""
    try:
        user = service.register_user(db, body.nickname, body.password, body.accepted_consents)
    except service.NicknameTakenError:
        raise HTTPException(status.HTTP_409_CONFLICT, "Bu takma ad kullanılıyor.") from None
    return TokenResponse(access_token=create_access_token(user.id))


@auth_router.post("/login")
def login(body: LoginRequest, db: DbSession) -> TokenResponse:
    user = service.authenticate(db, body.nickname.strip(), body.password)
    if user is None:
        # Hangi bilginin yanlış olduğunu söylemeyiz.
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Takma ad veya parola hatalı.")
    return TokenResponse(access_token=create_access_token(user.id))


@me_router.get("")
def read_me(user: CurrentUser) -> UserResponse:
    return UserResponse.model_validate(user)


@me_router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def delete_me(user: CurrentUser, db: DbSession) -> None:
    """Hesabı ve bağlı tüm verileri kalıcı olarak siler."""
    service.delete_user(db, user.id)


@me_router.get("/profile")
def read_profile(user: CurrentUser, db: DbSession) -> ProfileData:
    return service.get_profile(db, user.id)


@me_router.get("/profile/text")
def read_profile_text(user: CurrentUser, db: DbSession) -> list[ProfileSection]:
    """Yanıtlardan kurulan okunur profil. Yanıtsız bölümler listede yer almaz."""
    return service.get_profile_text(db, user.id)


@me_router.put("/profile")
def replace_profile(body: ProfileData, user: CurrentUser, db: DbSession) -> ProfileData:
    """Profili tamamen değiştirir; gönderilmeyen veya boş alanlar silinir."""
    return service.update_profile(db, user.id, body)


@me_router.get("/memory")
def read_memory(user: CurrentUser, db: DbSession) -> MemoryData:
    return service.get_memory(db, user.id)


@me_router.put("/memory")
def replace_memory(body: MemoryData, user: CurrentUser, db: DbSession) -> MemoryData:
    """Onayı ve özeti değiştirir. Onay kapatılırsa özet silinir."""
    return service.update_memory(db, user.id, body)


@me_router.get("/consents")
def read_consents(user: CurrentUser, db: DbSession) -> list[ConsentResponse]:
    return [ConsentResponse.model_validate(c) for c in service.list_consents(db, user.id)]


@me_router.post("/consents", status_code=status.HTTP_201_CREATED)
def accept_consent(body: ConsentRequest, user: CurrentUser, db: DbSession) -> ConsentResponse:
    """Bir metnin (güncel sürümünün) kabulünü kaydeder."""
    return ConsentResponse.model_validate(service.add_consent(db, user.id, body.consent_type))
