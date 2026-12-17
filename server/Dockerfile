FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    REFGROVE_DATA=/data REFGROVE_STORE_DIR=/storage NUMBA_CACHE_DIR=/tmp/numba
WORKDIR /src
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng && rm -rf /var/lib/apt/lists/*
COPY refgrove_server/engine/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir "fastapi>=0.115" "uvicorn[standard]>=0.30" "pydantic>=2.7" "httpx>=0.27" \
      "python-multipart>=0.0.9" "mcp<2" "pytest>=8" -r requirements.txt
COPY pyproject.toml README.md LICENSE CONTRACT.md ./
COPY refgrove_server ./refgrove_server
COPY tests ./tests
RUN pip install --no-cache-dir --no-deps . \
 && useradd --uid 1000 --create-home refgrove \
 && mkdir -p /data /storage && chown refgrove /data /storage
USER refgrove
EXPOSE 8960
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/api/v1/health' % os.environ.get('REFGROVE_PORT','8960'))"
CMD ["refgrove", "serve"]
