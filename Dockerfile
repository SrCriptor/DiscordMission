FROM python:3.11-slim

RUN apt-get update && apt-get install -y ffmpeg && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY . .

RUN pip install --no-cache-dir -r requirements.txt

CMD sh -c "cp /etc/secrets/session.json /app/session.json 2>/dev/null || true; python3 -u panel.py"
