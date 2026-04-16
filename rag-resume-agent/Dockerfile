FROM python:3.11

WORKDIR /app

COPY . .

# Fix SSL + timeout + retries
RUN pip install --upgrade pip \
    && pip config set global.trusted-host "pypi.org files.pythonhosted.org" \
    && pip config set global.timeout 100 \
    && pip install --retries 10 --timeout 100 \
       --trusted-host pypi.org \
       --trusted-host files.pythonhosted.org \
       --no-cache-dir -r requirements.txt

ENV GOOGLE_APPLICATION_CREDENTIALS=/app/service-account.json

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]