FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /service
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . tpu_gateway/
USER 65532:65532
CMD ["python", "-m", "uvicorn", "tpu_gateway.app:app", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]
