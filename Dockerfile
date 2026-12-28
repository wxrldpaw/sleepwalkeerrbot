FROM python:3.13.17-slim-trixie
WORKDIR /bot
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY . .
CMD [ "python", "bot.py" ]
