FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY tcl_hh516.py app.py ./
COPY static ./static
ENV DATA_DIR=/data PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8480
CMD ["gunicorn", "-b", "0.0.0.0:8480", "-w", "1", "--threads", "4", "--timeout", "60", "app:app"]
