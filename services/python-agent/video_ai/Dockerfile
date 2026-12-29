FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 HF_HOME=/models HF_HUB_DISABLE_XET=1 OMP_NUM_THREADS=2
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg tesseract-ocr tesseract-ocr-chi-sim libgomp1 \
    && rm -rf /var/lib/apt/lists/* && useradd -m -u 10001 worker && install -d -o worker /models
WORKDIR /worker
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py video_ai/
USER 10001
CMD ["uvicorn", "video_ai.server:app", "--host", "0.0.0.0", "--port", "8012", "--no-access-log"]
