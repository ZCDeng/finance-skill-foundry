FROM python:3.13-slim-bookworm AS backend
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 FOUNDRY_VAR=/data/var FOUNDRY_LOCAL=0
WORKDIR /app
COPY pyproject.toml README.md ./
RUN mkdir -p foundry && touch foundry/__init__.py \
 && pip install --no-cache-dir '.[web,agent]' \
 && useradd -m -u 1000 foundry \
 && install -d -o 1000 -g 1000 -m 0770 /data /run/foundry
COPY foundry/ foundry/
COPY tools/migrate_var_to_pg.py tools/
COPY excel-addin/ excel-addin/
COPY app/src/assets/fonts/ app/src/assets/fonts/

FROM backend AS worker-tests
RUN pip install --no-cache-dir 'pytest>=8,<10'
COPY tests/test_script_worker.py tests/test_sandbox_leases.py tests/test_web_blobstore.py tests/test_web_oidc.py tests/test_analysis_jobs.py tests/web_helpers.py tests/
USER 1000:1000
CMD ["python", "-m", "pytest", "-q", "-s", "-rs", "-p", "no:cacheprovider", "tests/test_script_worker.py", "tests/test_sandbox_leases.py", "tests/test_web_blobstore.py", "tests/test_web_oidc.py"]

FROM backend AS api
USER 1000:1000
HEALTHCHECK --interval=5s --timeout=5s --start-period=30s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"
CMD ["python","-m","uvicorn","foundry.web.app:app","--host","0.0.0.0","--port","8000","--no-access-log"]
