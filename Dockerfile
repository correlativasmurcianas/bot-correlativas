FROM python:3.11-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1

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

# Dependencias Python completas del ecosistema
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r /tmp/requirements.txt faster-whisper onnxruntime mediapipe gradio_client \
    && rm -f /tmp/requirements.txt

# Remotion + Chrome Headless Shell precompilados en /opt/remotion_tv
COPY remotion_tv/package.json /opt/remotion_tv/package.json
RUN cd /opt/remotion_tv \
    && npm install --no-audit --no-fund \
    && npx remotion browser ensure
