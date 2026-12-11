FROM python:3.13-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py .

ENV PYTHONUNBUFFERED=1
USER 1000
CMD ["python", "bot.py"]
