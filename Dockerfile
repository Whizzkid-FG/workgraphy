FROM python:3.11-slim
WORKDIR /app
COPY indexer/requirements.txt indexer/requirements.txt
RUN pip install --no-cache-dir -r indexer/requirements.txt
COPY . .
EXPOSE 3333
CMD ["uvicorn", "api.server:app", "--host", "0.0.0.0", "--port", "3333"]
