# Hosted demo (Hugging Face Docker Space). Every visitor gets a private temporary workspace,
# drawings are read by the free DimBench-RFQ Space, nothing is kept after a few hours.
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libxrender1 \
    && rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 1000 user
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=user cadglance/ cadglance/
COPY --chown=user api/ api/
COPY --chown=user samples/ samples/
COPY --from=web --chown=user /web/dist web/dist
USER user
ENV CADGLANCE_HOSTED=1 CADGLANCE_READER=space CADGLANCE_DATA=/tmp/cadglance
EXPOSE 7860
CMD ["uvicorn", "api.app:app", "--host", "0.0.0.0", "--port", "7860"]
