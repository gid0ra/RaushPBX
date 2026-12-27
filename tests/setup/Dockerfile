# The browser for tests/setup/run.sh. Same Playwright version as tests/e2e.
FROM python:3.12-slim
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends libatomic1 >/dev/null \
    && pip install -q --no-cache-dir --root-user-action=ignore playwright==1.66.1 \
    && playwright install --with-deps --only-shell chromium \
    && rm -rf /var/lib/apt/lists/*
ENV PYTHONDONTWRITEBYTECODE=1
