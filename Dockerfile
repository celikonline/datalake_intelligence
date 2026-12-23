FROM python:3.12-slim AS deps
WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN useradd --uid 10001 --create-home lake && mkdir /data && chown lake /data

FROM deps AS base
COPY config config
COPY app app

FROM base AS test
RUN pip install --no-cache-dir "pytest>=8,<9"
COPY tests tests
USER lake
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"]

# Tam yığın: HDFS erişimi (pyarrow → libhdfs) için JRE ve Hadoop istemcisi.
FROM deps AS hadoop-base
RUN apt-get update && apt-get install -y --no-install-recommends default-jre-headless \
    && rm -rf /var/lib/apt/lists/* && ln -s "$(dirname "$(dirname "$(readlink -f /usr/bin/java)")")" /opt/java
COPY --from=apache/hadoop:3.4.1 /opt/hadoop/lib/native/libhdfs.so /opt/hadoop/lib/native/libhdfs.so
COPY --from=apache/hadoop:3.4.1 /opt/hadoop/share/hadoop/common /opt/hadoop/share/hadoop/common
COPY --from=apache/hadoop:3.4.1 /opt/hadoop/share/hadoop/hdfs /opt/hadoop/share/hadoop/hdfs
COPY stack/hadoop/core-site.xml stack/hadoop/hdfs-site.xml /opt/hadoop/conf/
ENV JAVA_HOME=/opt/java HADOOP_HOME=/opt/hadoop HADOOP_USER_NAME=lake LIBHDFS_OPTS="-Xmx192m"

FROM hadoop-base AS hadoop
COPY config config
COPY app app
USER lake
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s \
  CMD python -c "import urllib.request as u; u.urlopen(u.Request('http://127.0.0.1:8000/healthz', headers={'Host':'localhost'}), timeout=4)"
# JNI joker karakteri açmaz; jar listesi başlangıçta yazılır.
CMD ["sh", "-c", "export CLASSPATH=/opt/hadoop/conf:$(find /opt/hadoop/share -name '*.jar' ! -name '*tests*' | tr '\\n' ':'); exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1"]

FROM base AS runtime
USER lake
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request as u; u.urlopen(u.Request('http://127.0.0.1:8000/healthz', headers={'Host':'localhost'}), timeout=4)"
# Zamanlayıcı ve yazıcı kilidi süreç içidir; tek worker ile çalışır.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
