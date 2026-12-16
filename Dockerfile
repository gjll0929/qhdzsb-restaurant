FROM python:3.11-slim

WORKDIR /app

# 使用国内清华源加速安装，若网络不通可删除 -i 参数
COPY requirements.txt .
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt \
    || pip install --no-cache-dir -r requirements.txt

COPY . .

ENV PORT=5000
ENV PYTHONUNBUFFERED=1
EXPOSE 5000

VOLUME ["/app/data"]

CMD ["python", "app.py"]
