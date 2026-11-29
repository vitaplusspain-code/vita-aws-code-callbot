FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/home/demo

WORKDIR /app
COPY requirements.txt ./
RUN pip install -r requirements.txt \
    && useradd --create-home --uid 1000 demo
COPY acciones.py personas.py protocolos.py vista_nova.py app.py ./
# Tema claro: Streamlit lee `.streamlit/config.toml` del directorio de trabajo.
COPY .streamlit ./.streamlit

USER demo
EXPOSE 8501
CMD ["streamlit", "run", "app.py", "--server.address=0.0.0.0", "--server.port=8501", "--browser.gatherUsageStats=false"]
