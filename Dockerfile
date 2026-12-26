# Ultra Downloader Web on Render (Docker runtime)
FROM node:22-bookworm-slim

ENV NODE_ENV=production \
    PIP_NO_CACHE_DIR=1 \
    PIP_BREAK_SYSTEM_PACKAGES=1 \
    DENO_INSTALL=/opt/deno \
    PATH=/opt/deno/bin:/usr/local/bin:/usr/bin:/bin

# ffmpeg/ffprobe for merging, MP3 conversion and clipping.
# python3 + pip so yt-dlp and curl_cffi (browser impersonation) are installed.
# deno is the JavaScript runtime yt-dlp uses for YouTube.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg python3 python3-pip ca-certificates curl unzip \
 && pip3 install --no-cache-dir -U "yt-dlp[default]" curl_cffi \
 && curl -fsSL https://deno.land/install.sh | sh -s -- -y \
 && chmod -R a+rX /opt/deno \
 && apt-get purge -y --auto-remove unzip \
 && rm -rf /var/lib/apt/lists/* \
 && yt-dlp --version && ffmpeg -version | head -1 && ffprobe -version | head -1 && deno --version

WORKDIR /app

COPY package.json package-lock.json ./
# Skip the postinstall hook (it tries to download tools / install deno); tools are installed above.
RUN npm ci --omit=dev --ignore-scripts && npm cache clean --force

COPY . .

# Render sets PORT; the server already listens on 0.0.0.0:$PORT.
ENV PORT=10000
EXPOSE 10000

USER node
CMD ["node", "server.js"]
