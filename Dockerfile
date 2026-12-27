# One image: build the frontend, then let FastAPI serve it with the API on one address.
# No secret is copied or baked in; the host sets them as environment variables.

FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.12.12 /uv /bin/uv
WORKDIR /srv/backend
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PYTHONUNBUFFERED=1
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/app ./app
# The same layout as the repository, so the code finds both folders.
COPY samples /srv/samples
COPY --from=web /web/dist /srv/frontend/dist
RUN useradd --system resolute
USER resolute
# The server reads PORT, which Render sets.
ENV PATH="/srv/backend/.venv/bin:$PATH" HOST=0.0.0.0
CMD ["python", "-m", "app.server"]
