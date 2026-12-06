FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10001 --create-home dashboard && mkdir data && chown dashboard data
COPY *.py ./
COPY static ./static
RUN chmod 0444 *.py && chmod -R a+rX static
USER dashboard
EXPOSE 8786
CMD ["uvicorn", "app:app", "--host", "127.0.0.1", "--port", "8786", "--workers", "1"]
