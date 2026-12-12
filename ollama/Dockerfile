# Lumi AI's model server on Render: Ollama as a private service (no public address), reached only by the backend
# over Render's private network. Models are kept on the service's disk (/data), so a restart does not download
# them again. MODEL picks which model to download and serve (default qwen2.5:7b, about 4.7 GB).
FROM ollama/ollama:latest
ENV OLLAMA_HOST=0.0.0.0:11434 \
    OLLAMA_MODELS=/data/models \
    OLLAMA_KEEP_ALIVE=24h
COPY start.sh /start.sh
RUN chmod +x /start.sh
EXPOSE 11434
ENTRYPOINT ["/start.sh"]
