FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY ops/micro_value_clock/clock.py ops/micro_value_clock/test_clock.py /app/
RUN python -m unittest -v test_clock && rm /app/test_clock.py
USER 65534:65534
CMD ["python", "-u", "/app/clock.py"]
