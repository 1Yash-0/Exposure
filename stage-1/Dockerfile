FROM python:3.12-alpine
WORKDIR /app
COPY server.py /app/server.py
COPY domain.py /app/domain.py
COPY operations.py /app/operations.py
ENV PORT=8000
EXPOSE 8000
CMD ["python", "/app/server.py"]
