FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    CMS_RUNTIME_ROOT=/opt/cms_runtime \
    PUPPETEER_SKIP_DOWNLOAD=true \
    PUPPETEER_EXECUTABLE_PATH=/usr/bin/chromium

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    make \
    curl \
    git \
    libpq-dev \
    libxml2 \
    libxml2-dev \
    libxslt-dev \
    zlib1g-dev \
    libreoffice-writer \
    libreoffice-java-common \
    fonts-liberation \
    default-jre \
    perl \
    cpanminus \
    ghostscript \
    imagemagick \
    libtiff-dev \
    nodejs \
    npm \
    chromium \
    xvfb \
    xauth \
    && rm -rf /var/lib/apt/lists/*

# Install @daisy/ace and epubchecker globally
RUN npm install -g @daisy/ace epubchecker && npm cache clean --force
# RUN npm config set strict-ssl false && \
#     NODE_TLS_REJECT_UNAUTHORIZED=0 npm install -g @daisy/ace epubchecker && \
#     npm cache clean --force

# ImageMagick's default policy blocks PS/EPS/PDF as a security default. We need
# EPS decoding for the Image Review & Editor's preview + convert pipeline, so
# relax those specific formats. Pillow shells out to Ghostscript directly, but
# Wand/convert respect this policy.
RUN sed -i \
    -e 's|<policy domain="coder" rights="none" pattern="PS" />|<policy domain="coder" rights="read\|write" pattern="PS" />|' \
    -e 's|<policy domain="coder" rights="none" pattern="EPS" />|<policy domain="coder" rights="read\|write" pattern="EPS" />|' \
    -e 's|<policy domain="coder" rights="none" pattern="PDF" />|<policy domain="coder" rights="read\|write" pattern="PDF" />|' \
    /etc/ImageMagick-6/policy.xml || true

RUN cpanm --notest \
    Archive::Zip \
    File::Copy::Recursive \
    File::HomeDir \
    HTTP::Tiny \
    List::MoreUtils \
    String::Substitution \
    Try::Tiny \
    XML::LibXML \
    && rm -rf ~/.cpanm

COPY requirements.txt ./
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY alembic.ini ./
COPY app ./app
RUN pip install --no-build-isolation -e /app/app/processing/manuscript_core/
COPY alembic ./alembic
COPY seed.py ./
COPY entrypoint.sh ./
RUN sed -i 's/\r$//' entrypoint.sh && chmod +x entrypoint.sh

RUN mkdir -p \
    /opt/cms_runtime/data/uploads \
    /app/outputs \
    /app/temp_reports \
    && touch /opt/cms_runtime/ref_cache.json \
    && ln -sf /opt/cms_runtime/ref_cache.json /app/ref_cache.json

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=5 \
    CMD curl -fsS http://localhost:8000/ > /dev/null || exit 1

ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["gunicorn", \
    "--workers", "4", \
    "--worker-class", "uvicorn.workers.UvicornWorker", \
    "--bind", "0.0.0.0:8000", \
    "--timeout", "300", \
    "--access-logfile", "-", \
    "--error-logfile", "-", \
    "app.main:app"]
