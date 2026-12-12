FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py shop.py jazzcash.py ./
COPY templates templates
RUN useradd -r -u 10001 merchant && mkdir /data && chown merchant /data /app
USER merchant
ENV PAISA_DATABASE=/data/register.sqlite3
EXPOSE 8000
CMD ["gunicorn","--bind","0.0.0.0:8000","--workers","1","--threads","4","app:create_app()"]
