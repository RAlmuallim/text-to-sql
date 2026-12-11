FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml ./
COPY apps ./apps
COPY database ./database
RUN pip install --no-cache-dir -e .
ENV WEB_HOST=0.0.0.0
EXPOSE 8000
CMD ["python", "-m", "text_to_sql.web"]
