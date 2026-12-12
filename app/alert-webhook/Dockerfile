FROM python:3.14.10-slim-trixie
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY webhook.py .
RUN useradd --create-home appuser
USER appuser
EXPOSE 9000
CMD ["python", "webhook.py"]
