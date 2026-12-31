FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# 安装依赖
COPY requirements.txt requirements-speech.txt .
RUN pip install --no-cache-dir -r requirements.txt -i https://pypi.org/simple

ARG INSTALL_LOCAL_WHISPER=1
RUN if [ "$INSTALL_LOCAL_WHISPER" = "1" ]; then pip install --no-cache-dir -r requirements-speech.txt; fi

# 复制源码
COPY . .

# 创建上传目录
RUN mkdir -p uploads/lab uploads/voice

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
