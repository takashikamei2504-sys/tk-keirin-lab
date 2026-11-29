FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY mrt/__init__.py mrt/odds.py mrt/type_g.py mrt/allocation_audit.py ./mrt/
COPY two_t/kdreams_results.py two_t/source.py ./two_t/
COPY mrt/micro_score.py mrt/result_parse.py mrt/entry.py ./mrt/
COPY ops/micro_odds/runtime.py ./runtime.py
COPY ops/micro_odds/evaluation.py ./ops/micro_odds/
CMD ["python", "runtime.py"]
