FROM python:3.12-slim
WORKDIR /app
ENV SRS_HOST=0.0.0.0 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
COPY pyproject.toml ./
COPY src ./src
RUN pip install . && useradd --create-home --uid 10001 srs && chown -R srs:srs /app
USER srs
EXPOSE 8787
CMD ["python", "-m", "srs.server"]
