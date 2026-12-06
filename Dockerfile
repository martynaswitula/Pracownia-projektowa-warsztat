FROM python:3.10-slim

# Instalacja pełnego zestawu bibliotek graficznych wymaganych przez MediaPipe i OpenCV
RUN apt-get update && apt-get install -y \
    libgl1 \
    libglib2.0-0 \
    libegl1 \
    libopengl0 \
    libgles2 \
    && rm -rf /var/lib/apt/lists/*

# Ustawienie katalogu roboczego w kontenerze
WORKDIR /app

# Kopiowanie i instalacja zależności Pythona
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Kopiowanie reszty projektu
COPY . .

# Wystawienie portu
EXPOSE 8000

# Komenda startowa uruchamiająca Uvicorn
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]