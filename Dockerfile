FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY pyproject.toml README.md ./
COPY fd_recruitment_mcp ./fd_recruitment_mcp

RUN pip install ".[mcp]"

RUN useradd --create-home --uid 1000 appuser
USER appuser

VOLUME ["/data"]
ENV FD_RECRUITMENT_DB=/data/recruitment.db

EXPOSE 8000
CMD ["fd-recruitment-mcp-serve", "--transport", "http", "--host", "0.0.0.0", "--port", "8000"]