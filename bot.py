name: Generate Short Video

on:
  workflow_dispatch:
    inputs:
      topic:
        description: 'Тема ролика'
        required: true
        default: 'Удивительные факты о психологии человека'
      language:
        description: 'Язык (ru или en)'
        required: true
        default: 'ru'

jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.11'

      - name: Install dependencies
        run: pip install edge-tts requests

      - name: Generate Video
        env:
          GROQ_API_KEY: ${{ secrets.GROQ_API_KEY }}
          PIXABAY_API_KEY: ${{ secrets.PIXABAY_API_KEY }}
          VIDEO_TOPIC: ${{ github.event.inputs.topic }}
          VIDEO_LANG: ${{ github.event.inputs.language }}
        run: python bot.py

      - name: Upload Video
        uses: actions/upload-artifact@v4
        with:
          name: ready-short-video
          path: |
            final_short.mp4
            metadata.txt
