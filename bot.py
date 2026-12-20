import asyncio
import json
import os
import re
import subprocess
import time
import urllib.parse
import edge_tts
import requests

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
GROQ_BASE = "https://api.groq.com" + "/openai/v1"
GROQ_MODELS_URL = f"{GROQ_BASE}/models"
GROQ_CHAT_URL = f"{GROQ_BASE}/chat/completions"

PREFERRED_MODELS = [
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "qwen/qwen3.8-27b",
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
]

PROMPT = """
Придумай сценарий для вертикального YouTube Shorts (45-60 секунд) в стиле интерактивного мультяшного сериала от 2-го лица («Ты...»).
Структура:
1. Шокирующее начало («Ты только что...»).
2. Две абсурдные проблемы с деньгами или ситуацией.
3. Внезапное сообщение или звонок, который всё усложняет.
4. Жёсткий лимит времени и выбор в конце: «Пиши в комментариях: [Вариант 1] или [Вариант 2]. Как решит большинство — так и будет во второй части».

Верни ответ СТРОГО в формате JSON без markdown-обёрток и пояснений:
{
  "scenes": [
    {
      "text": "Текст озвучки для сцены (2-3 коротких предложения на русском).",
      "image_prompt": "2D flat vector cartoon animation style, clean lines, expressive character, описание сцены на английском"
    }
  ]
}
Сделай ровно 5 сцен. Поле text пиши на русском языке, поле image_prompt — на английском.
"""


def get_ordered_models(headers):
    resp = requests.get(GROQ_MODELS_URL, headers=headers, timeout=30)
    if not resp.ok:
        raise RuntimeError(f"Не удалось получить список моделей Groq ({resp.status_code}): {resp.text}")

    all_ids = [m["id"] for m in resp.json().get("data", []) if "id" in m]
    skip_words = ("whisper", "guard", "orpheus", "embed", "tts", "vision")
    chat_models = [m for m in all_ids if not any(w in m.lower() for w in skip_words)]

    print(f"Доступные текстовые модели Groq: {chat_models}")
    if not chat_models:
        raise RuntimeError(f"Нет доступных текстовых моделей для этого ключа. Полный список: {all_ids}")

    ordered = [m for m in PREFERRED_MODELS if m in chat_models]
    for m in chat_models:
        if m not in ordered:
            ordered.append(m)
    return ordered


def generate_script():
    if not GROQ_API_KEY:
        raise RuntimeError("Не задан секрет GROQ_API_KEY в настройках репозитория.")

    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json",
    }
    models = get_ordered_models(headers)
    last_error = None

    for model_id in models:
        print(f"Пробуем модель: {model_id}")
        payload = {
            "model": model_id,
            "messages": [{"role": "user", "content": PROMPT}],
            "response_format": {"type": "json_object"},
            "temperature": 0.85,
        }
        resp = requests.post(GROQ_CHAT_URL, headers=headers, json=payload, timeout=60)

        if resp.status_code == 400 and "response_format" in resp.text:
            payload.pop("response_format", None)
            resp = requests.post(GROQ_CHAT_URL, headers=headers, json=payload, timeout=60)

        if not resp.ok:
            last_error = f"Модель {model_id} вернула {resp.status_code}: {resp.text}"
            print(last_error)
            continue

        content = resp.json()["choices"][0]["message"]["content"]
        clean_content = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip()
        match = re.search(r"\{.*\}", clean_content, re.DOTALL)
        if not match:
            last_error = f"Модель {model_id} вернула ответ не в формате JSON: {clean_content[:200]}"
            print(last_error)
            continue

        try:
            scenes = json.loads(match.group(0)).get("scenes", [])
        except json.JSONDecodeError as exc:
            last_error = f"Ошибка разбора JSON от {model_id}: {exc}"
            print(last_error)
            continue

        valid_scenes = [
            s for s in scenes
            if isinstance(s, dict) and s.get("text") and s.get("image_prompt")
        ]
        if valid_scenes:
            return valid_scenes[:5]

    raise RuntimeError(f"Ни одна модель Groq не смогла сгенерировать сценарий. Последняя ошибка: {last_error}")


def download_image(prompt, filename):
    encoded = urllib.parse.quote(prompt)
    img_base = "https://image.pollinations.ai" + "/prompt/"
    url = f"{img_base}{encoded}?width=576&height=1024&nologo=true&seed={int(time.time())}"
    headers = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}

    for attempt in range(1, 4):
        try:
            resp = requests.get(url, headers=headers, timeout=90)
            content_type = resp.headers.get("Content-Type", "")
            if resp.status_code == 200 and content_type.startswith("image/") and len(resp.content) > 5000:
                with open(filename, "wb") as f:
                    f.write(resp.content)
                return
            print(f"Попытка {attempt}: сервер картинок вернул статус {resp.status_code}, ждём 50 сек...")
        except requests.RequestException as exc:
            print(f"Попытка {attempt}: ошибка сети ({exc}), ждём 50 сек...")
        time.sleep(50)

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=0x1e293b:s=576x1024:d=1",
            "-frames:v",
            "1",
            filename,
        ],
        check=True,
    )


async def synthesize_scene_audio(text, audio_file):
    communicate = edge_tts.Communicate(text, "ru-RU-DmitryNeural", rate="+10%")
    await communicate.save(audio_file)


def get_duration(media_file):
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        media_file,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return float(res.stdout.strip())


def format_srt_time(seconds):
    ms = int(round(seconds * 1000))
    hours = ms // 3600000
    ms %= 3600000
    minutes = ms // 60000
    ms %= 60000
    secs = ms // 1000
    ms %= 1000
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def write_srt(scenes_with_timings, srt_file):
    entries = []
    idx = 1
    for text, start, end in scenes_with_timings:
        words = text.split()
        if not words:
            continue
        chunks = [" ".join(words[i : i + 4]) for i in range(0, len(words), 4)]
        step = (end - start) / len(chunks)
        for j, chunk in enumerate(chunks):
            c_start = start + j * step
            c_end = end if j == len(chunks) - 1 else start + (j + 1) * step
            entries.append(
                f"{idx}\n{format_srt_time(c_start)} --> {format_srt_time(c_end)}\n{chunk}\n"
            )
            idx += 1

    with open(srt_file, "w", encoding="utf-8") as f:
        f.write("\n".join(entries))


def build_video(scenes, output_file):
    clip_files = []
    audio_files = []
    timings = []
    current_time = 0.0

    for i, scene in enumerate(scenes):
        img_file = f"scene_{i}.jpg"
        aud_file = f"voice_{i}.mp3"
        clip_file = f"clip_{i}.mp4"

        asyncio.run(synthesize_scene_audio(scene["text"], aud_file))
        dur = get_duration(aud_file)
        timings.append((scene["text"], current_time, current_time + dur))
        current_time += dur
        audio_files.append(aud_file)

        frames = max(1, int(round(dur * 30)))
        vf = (
            f"scale=1080:1920:force_original_aspect_ratio=increase,"
            f"crop=1080:1920,"
            f"zoompan=z='min(zoom+0.001,1.12)':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=30"
        )
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                img_file,
                "-vf",
                vf,
                "-c:v",
                "libx264",
                "-t",
                f"{dur:.3f}",
                "-pix_fmt",
                "yuv420p",
                clip_file,
            ],
            check=True,
        )
        clip_files.append(clip_file)

    with open("clips.txt", "w", encoding="utf-8") as f:
        for c in clip_files:
            f.write(f"file '{c}'\n")

    with open("audios.txt", "w", encoding="utf-8") as f:
        for a in audio_files:
            f.write(f"file '{a}'\n")

    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "clips.txt", "-c", "copy", "raw_video.mp4"],
        check=True,
    )
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "audios.txt", "-c", "copy", "full_voice.mp3"],
        check=True,
    )

    write_srt(timings, "subs.srt")

    subtitle_style = (
        "FontName=DejaVu Sans,Alignment=2,MarginV=85,Fontsize=15,"
        "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=2,Bold=1"
    )
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            "raw_video.mp4",
            "-i",
            "full_voice.mp3",
            "-vf",
            f"subtitles=subs.srt:force_style='{subtitle_style}'",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            output_file,
        ],
        check=True,
    )


def main():
    scenes = generate_script()
    for i, scene in enumerate(scenes):
        print(f"Генерация кадра {i + 1}/{len(scenes)}...")
        download_image(scene["image_prompt"], f"scene_{i}.jpg")
        if i < len(scenes) - 1:
            time.sleep(47)

    build_video(scenes, "final_short.mp4")
    print("Готово! Видео сохранено в final_short.mp4")


if __name__ == "__main__":
    main()
