FROM python:3.15-slim

# rar: the official RARLAB command-line compressor (Debian non-free). It creates the .rar archives.
RUN sed -i 's/^Components: main$/Components: main non-free/' /etc/apt/sources.list.d/debian.sources \
 && apt-get update \
 && apt-get upgrade -y \
 && apt-get install -y --no-install-recommends rar tzdata \
 && rm -rf /var/lib/apt/lists/* \
 && command -v rar && rar | head -2

WORKDIR /app
COPY requirements.txt .
# Install the app's packages, then remove pip itself (and the copy bundled with ensurepip):
# nothing installs packages at runtime, and a pip left in the image only adds scanner findings.
RUN pip install --no-cache-dir -r requirements.txt \
 && pip uninstall -y pip \
 && rm -rf /usr/local/lib/python3*/ensurepip /root/.cache \
 && python3 --version && ! python3 -m pip --version 2>/dev/null

COPY app/ /app/
# the changelog, for "What's new" without internet
COPY CHANGELOG.md /app/CHANGELOG.md

# Set by the publish workflow (GitHub Actions run number, commit, time); shown in the web UI
ARG BUILD_NUMBER=dev
ARG BUILD_SHA=
ARG BUILD_DATE=
ENV BUILD_NUMBER=$BUILD_NUMBER BUILD_SHA=$BUILD_SHA BUILD_DATE=$BUILD_DATE

ENV DATA_DIR=/data \
    PORT=8080 \
    PYTHONUNBUFFERED=1

VOLUME /data
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD python3 -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT', '8080'), timeout=4)" || exit 1

# Start through a script: the command must survive being joined into one string and run again with eval,
# which Unraid's "Use Tailscale" option does (a quoted `sh -c "..."` then becomes `sh -c exec` and exits at once).
CMD ["/bin/sh", "/app/start.sh"]
