"""FastAPI uygulamasının giriş noktası."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.chat.router import router as chat_router
from app.core.config import get_settings
from app.knowledge.router import router as kb_router
from app.usage.router import router as usage_router
from app.users.router import auth_router, me_router


def create_app() -> FastAPI:
    """Uygulamayı oluşturur. Testler de bu fonksiyonu kullanır."""
    settings = get_settings()
    settings.validate_for_production()
    app = FastAPI(title=settings.app_name, version="0.1.0")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", tags=["sistem"])
    def health() -> dict[str, str]:
        """Servisin ayakta olduğunu bildirir."""
        return {"status": "ok"}

    app.include_router(auth_router)
    app.include_router(me_router)
    app.include_router(usage_router)
    app.include_router(chat_router)
    app.include_router(kb_router)
    return app


app = create_app()
