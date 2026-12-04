FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY ops/micro_value_clock/clock.py /app/clock.py
USER 65534:65534
CMD ["python", "-u", "/app/clock.py"]
