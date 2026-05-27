FROM mcr.microsoft.com/playwright/python:v1.47.0-noble

WORKDIR /app

# L'image de base inclut déjà Python, le package playwright et les binaires Chromium
COPY guso_downloader.py .
