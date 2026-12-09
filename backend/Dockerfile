FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

# PyTorch'un yalnızca CPU sürümü (GPU sürümü birkaç GB daha büyük ve burada gereksiz).
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch

COPY pyproject.toml ./
COPY app ./app
RUN pip install --no-cache-dir ".[dev,embeddings]"

COPY alembic.ini ./
COPY migrations ./migrations
COPY tests ./tests
COPY scripts ./scripts
COPY knowledge_base ./knowledge_base
COPY eval ./eval

EXPOSE 8000
# Başlarken bekleyen migration'ları uygular, sonra API'yi açar.
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
