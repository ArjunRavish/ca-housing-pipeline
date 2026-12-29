FROM python:3.12-slim

WORKDIR /app
RUN useradd --create-home app

# Dependencies change less often than code, so they get their own cached layer.
COPY pyproject.toml ./
COPY housing/__init__.py housing/
RUN pip install --no-cache-dir -e '.[dashboard]'

COPY . .
# dbt writes its build files inside the project, and the pipeline writes to data/.
RUN mkdir -p data && chown -R app data dbt
USER app

CMD ["housing", "run"]
