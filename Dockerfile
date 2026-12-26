FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
RUN useradd -m app && mkdir /data && chown app /data
USER app
ENV DB_PATH=/data/ndr.db PORT=8000
EXPOSE 8000
# One process on purpose: the TMS rate limit and conversation locks live in memory.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers"]
