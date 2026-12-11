FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
RUN sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get -o Acquire::Retries=3 update \
    && apt-get -o Acquire::Retries=3 install -y --no-install-recommends tesseract-ocr tesseract-ocr-chi-tra \
    && apt-get clean
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY policy_rag policy_rag
RUN mkdir -p /app/data && chown 10001:10001 /app/data
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "policy_rag.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
