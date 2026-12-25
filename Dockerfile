FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY planner planner
COPY manage.py .
EXPOSE 8000
CMD ["sh","-c","python -m planner.catalog && exec gunicorn planner.wsgi:application --bind 0.0.0.0:8000 --workers 1 --threads 4"]
