FROM python:3.11-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    REMOTION_GL_BACKEND=swangle

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    git \
    curl \
    ca-certificates \
    xz-utils \
    unzip \
    libegl1 \
    libgles2 \
    libgl1 \
    libglib2.0-0 \
    fonts-liberation \
    fonts-dejavu-core \
    tesseract-ocr \
    tesseract-ocr-spa \
    libnss3 \
    libdbus-1-3 \
    libatk1.0-0 \
    libxrandr2 \
    libxkbcommon0 \
    libxfixes3 \
    libxcomposite1 \
    libxdamage1 \
    libgbm1 \
    libcups2 \
    libcairo2 \
    libpango-1.0-0 \
    libatk-bridge2.0-0 \
    libasound2 \
    && rm -rf /var/lib/apt/lists/*

# Node.js 20 oficial directo (sin repos apt externos)
RUN curl -fsSL https://nodejs.org/dist/v20.18.1/node-v20.18.1-linux-x64.tar.xz \
    | tar -xJ -C /usr/local --strip-components=1

# Actionlint preinstalado para validación YAML
RUN cd /tmp \
    && curl -fsSL https://raw.githubusercontent.com/rhysd/actionlint/main/scripts/download-actionlint.bash -o dl.sh \
    && bash dl.sh \
    && mv /tmp/actionlint /usr/local/bin/actionlint \
    && rm -f /tmp/dl.sh || true

# Dependencias Python unificadas en requirements.txt (incluye fastembed + sqlite-vec)
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r /tmp/requirements.txt \
    && rm -f /tmp/requirements.txt

# Caché local de modelos ONNX, MediaPipe y FastEmbed (evita descargarlos en cada ejecución)
ENV FASTEMBED_CACHE_PATH=/opt/models_cache/fastembed
RUN mkdir -p /opt/models_cache /opt/models_cache/fastembed \
    && (curl -fsSL --connect-timeout 10 --retry 2 -o /opt/models_cache/dav2_small_fp16.onnx "https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model_fp16.onnx" || rm -f /opt/models_cache/dav2_small_fp16.onnx) \
    && (curl -fsSL --connect-timeout 10 --retry 2 -o /opt/models_cache/hand_landmarker.task "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task" || rm -f /opt/models_cache/hand_landmarker.task) \
    && (curl -fsSL --connect-timeout 10 --retry 2 -o /opt/models_cache/real_esrgan_x2.onnx "https://huggingface.co/SceneWorks/real-esrgan-onnx/resolve/main/real_esrgan_x2.onnx" || rm -f /opt/models_cache/real_esrgan_x2.onnx) \
    && (python -c "from fastembed import TextEmbedding; TextEmbedding(model_name='sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2', cache_dir='/opt/models_cache/fastembed')" || echo "[AVISO] fastembed model cache omitido")

# Remotion + @remotion/effects + @remotion/motion-blur + Chrome Headless Shell precompilados
COPY remotion_tv/package.json /opt/remotion_tv/package.json
RUN cd /opt/remotion_tv \
    && npm install --no-audit --no-fund \
    && npx remotion browser ensure \
    && (npx remotion gpu --gl=swangle || echo "[AVISO] Comprobación GPU swangle omitida en build")
