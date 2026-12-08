"""FastAPI uygulamasının giriş noktası."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings


def create_app() -> FastAPI:
    """Uygulamayı oluşturur. Testler de bu fonksiyonu kullanır."""
    settings = get_settings()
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

    return app


app = create_app()
