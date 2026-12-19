import os
import re
import sys
import json
import subprocess
import requests

GROQ_API_KEY = os.environ["GROQ_API_KEY"]
PIXABAY_API_KEY = os.environ["PIXABAY_API_KEY"]
TOPIC = os.environ.get("VIDEO_TOPIC") or "Удивительные факты о психологии человека"
LANG = os.environ.get("VIDEO_LANG") or "ru"

GROQ_BASE = "".join(["ht", "tps:/", "/api.", "groq", ".com", "/openai/v1"])
PIXABAY_ENDPOINT = "".join(["ht", "tps:/", "/pixabay", ".com", "/api/videos/"])

def ensure_ffmpeg():
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "static-ffmpeg"], check=True)
    import static_ffmpeg
    static_ffmpeg.add_paths()

def get_working_models():
    preferred = ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"]
    try:
        r = requests.get(
            f"{GROQ_BASE}/models",
            headers={"Authorization": f"Bearer {GROQ_API_KEY}"},
            timeout=15,
        )
        if r.status_code == 200:
            available = [
                m["id"] for m in r.json().get("data", [])
                if "whisper" not in m["id"] and "guard" not in m["id"] and "orpheus" not in m["id"]
            ]
            ordered = [m for m in preferred if m in available]
            for m in available:
                if m not in ordered:
                    ordered.append(m)
            if ordered:
                return ordered
    except Exception:
        pass
    return preferred

def generate_script(topic, lang):
    lang_instruction = (
        "Write the voiceover script and title in Russian."
        if lang == "ru"
        else "Write the voiceover script and title in English."
    )
    prompt = f"""You are a viral YouTube Shorts & Instagram Reels creator.
Topic: {topic}
{lang_instruction}
Return ONLY a valid JSON object (no extra text) with keys:
- "title": catchy short title with 3 hashtags
- "script": engaging 35-45 second narration text (plain spoken text only, no stage directions, no emojis, no markdown)
- "keywords": list of 4 short English search queries (1-2 words each) for finding background stock videos on Pixabay."""

    last_err = None
    for model_id in get_working_models():
        resp = requests.post(
            f"{GROQ_BASE}/chat/completions",
            headers={
                "Authorization": f"Bearer {GROQ_API_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "model": model_id,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.7,
            },
            timeout=30,
        )
        if resp.status_code == 200:
            content = resp.json()["choices"][0]["message"]["content"]
            match = re.search(r"\{.*\}", content, re.DOTALL)
            if match:
                return json.loads(match.group(0))
        last_err = f"{model_id}: {resp.status_code} {resp.text}"
    raise RuntimeError(f"Groq failed: {last_err}")

def format_vtt_time(sec):
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h:02d}:{m:02d}:{s:06.3f}"

def create_tts_and_subs(script, lang):
    voice = "ru-RU-DmitryNeural" if lang == "ru" else "en-US-ChristopherNeural"
    res = subprocess.run(
        [
            "edge-tts",
            "--voice", voice,
            "--text", script,
            "--write-media", "voice.mp3",
            "--write-subtitles", "subs.vtt",
        ],
        check=False,
    )
    if not (
        res.returncode == 0
        and os.path.exists("voice.mp3")
        and os.path.getsize("voice.mp3") > 1000
        and os.path.exists("subs.vtt")
    ):
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "gTTS"], check=True)
        from gtts import gTTS
        tts = gTTS(text=script, lang="ru" if lang == "ru" else "en", slow=False)
        tts.save("voice.mp3")

    dur_out = subprocess.check_output(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            "voice.mp3",
        ]
    ).decode().strip()
    total_dur = float(dur_out)

    if not os.path.exists("subs.vtt") or os.path.getsize("subs.vtt") < 20:
        words = script.split()
        chunks, cur = [], []
        for w in words:
            cur.append(w)
            if len(" ".join(cur)) >= 36 or w.endswith((".", "!", "?", "—", ":")):
                chunks.append(" ".join(cur))
                cur = []
        if cur:
            chunks.append(" ".join(cur))
        total_chars = sum(len(c) for c in chunks) or 1
        t = 0.0
        with open("subs.vtt", "w", encoding="utf-8") as f:
            f.write("WEBVTT\n\n")
            for idx, ch in enumerate(chunks, 1):
                dt = total_dur * (len(ch) / total_chars)
                f.write(f"{idx}\n{format_vtt_time(t)} --> {format_vtt_time(t + dt)}\n{ch}\n\n")
                t += dt

    return total_dur

def download_videos(keywords):
    os.makedirs("clips", exist_ok=True)
    paths = []
    if isinstance(keywords, str):
        keywords = [keywords]
    search_list = list(keywords) + ["nature", "abstract background", "city night"]
    for kw in search_list:
        if len(paths) >= 4:
            break
        r = requests.get(
            PIXABAY_ENDPOINT,
            params={"key": PIXABAY_API_KEY, "q": kw, "per_page": 5},
            timeout=20,
        )
        if r.status_code != 200:
            continue
        hits = r.json().get("hits", [])
        for hit in hits:
            videos = hit.get("videos", {})
            vid_url = (
                videos.get("medium", {}).get("url")
                or videos.get("large", {}).get("url")
                or videos.get("small", {}).get("url")
            )
            if not vid_url:
                continue
            out = f"clips/clip_{len(paths)}.mp4"
            v_data = requests.get(vid_url, timeout=40).content
            if len(v_data) > 50000:
                with open(out, "wb") as f:
                    f.write(v_data)
                paths.append(out)
                break
    if not paths:
        raise RuntimeError("No videos downloaded from Pixabay")
    return paths

def build_video():
    ensure_ffmpeg()
    data = generate_script(TOPIC, LANG)
    script = re.sub(r"\s+", " ", data["script"]).strip()
    title = data.get("title", TOPIC)
    keywords = data.get("keywords") or ["space", "ocean", "city", "technology"]

    with open("metadata.txt", "w", encoding="utf-8") as f:
        f.write(f"TITLE:\n{title}\n\nSCRIPT:\n{script}\n")

    total_dur = create_tts_and_subs(script, LANG) + 0.5
    clips = download_videos(keywords)
    part_dur = total_dur / len(clips)

    parts = []
    for idx, clip in enumerate(clips):
        part_name = f"clips/part_{idx}.mp4"
        subprocess.run(
            [
                "ffmpeg", "-y", "-stream_loop", "-1", "-i", clip,
                "-t", f"{part_dur:.2f}",
                "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30",
                "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p",
                "-an", part_name,
            ],
            check=True,
        )
        parts.append(part_name)

    with open("clips/list.txt", "w", encoding="utf-8") as f:
        for p in parts:
            f.write(f"file '{os.path.abspath(p)}'\n")

    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "clips/list.txt", "-c", "copy", "bg.mp4"],
        check=True,
    )

    style = "FontSize=15,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=2,Alignment=2,MarginV=65"
    sub_res = subprocess.run(
        [
            "ffmpeg", "-y", "-i", "bg.mp4", "-i", "voice.mp3",
            "-vf", f"subtitles=subs.vtt:force_style='{style}'",
            "-c:v", "libx264", "-preset", "fast",
            "-c:a", "aac", "-b:a", "192k",
            "-shortest", "final_short.mp4",
        ],
        check=False,
    )
    if sub_res.returncode != 0:
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", "bg.mp4", "-i", "voice.mp3",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                "-shortest", "final_short.mp4",
            ],
            check=True,
        )
    print("DONE! Video created: final_short.mp4")

if __name__ == "__main__":
    build_video()
