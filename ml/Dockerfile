FROM python:3.11-slim AS common
WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OMP_NUM_THREADS=2 MLFLOW_ENABLE_ASYNC_LOGGING=false GIT_PYTHON_REFRESH=quiet
RUN pip install --no-cache-dir torch==2.6.0 --index-url https://download.pytorch.org/whl/cpu
RUN pip install --no-cache-dir "numpy==1.26.4" "pandas==2.2.3" "scikit-learn==1.5.2" \
    "mlflow-skinny==3.6.0" "fastapi>=0.115,<1" "uvicorn>=0.32,<1" "httpx>=0.27,<1"
RUN useradd --uid 10001 --create-home app

FROM common AS serve
COPY ml/serve.py ml/net.py ./
USER app
CMD ["uvicorn", "serve:app", "--host", "0.0.0.0", "--port", "8000"]

FROM common AS worker
RUN pip install --no-cache-dir "pyspark[connect]==3.5.7" "pyarrow>=17,<21" "psycopg[binary]>=3.2,<4" \
    "kubernetes>=31,<35" "confluent-kafka>=2.6,<3" \
    && rm -rf /usr/local/lib/python3.11/site-packages/pyspark/jars
COPY ml/*.py ./
COPY app/contracts.py app/demo.py ./
COPY config/infina.yaml ./
USER app
CMD ["uvicorn", "worker:app", "--host", "0.0.0.0", "--port", "8000"]
