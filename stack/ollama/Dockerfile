# Resmî Ollama ikilisi, yalnız CPU: CUDA/Vulkan kitaplıkları (yaklaşık 4 GB) alınmaz.
FROM debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL https://github.com/ollama/ollama/releases/download/v0.13.5/ollama-linux-amd64.tgz \
    | tar -xz -C /usr --exclude='*cuda*' --exclude='*vulkan*' --exclude='*rocm*'
ENV OLLAMA_HOST=0.0.0.0:11434
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s CMD curl -fs http://localhost:11434/ || exit 1
CMD ["ollama", "serve"]