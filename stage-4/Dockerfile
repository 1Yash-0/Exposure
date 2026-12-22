FROM python:3.12-alpine
WORKDIR /app
COPY server.py /app/server.py
COPY domain.py /app/domain.py
COPY state_validation.py /app/state_validation.py
COPY operations.py /app/operations.py
COPY query_operations.py /app/query_operations.py
COPY versioning.py /app/versioning.py
COPY planner.py /app/planner.py
COPY plan_bundles.py /app/plan_bundles.py
COPY views.py /app/views.py
COPY static /app/static
ENV PORT=8000
EXPOSE 8000
CMD ["python", "/app/server.py"]
