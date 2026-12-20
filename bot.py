import os
import re
import sys
import json
import wave
import urllib.parse
import subprocess
import requests

GROQ_API_KEY = os.environ["GROQ_API_KEY"]
PIXABAY_API_KEY = os.environ["PIXABAY_API_KEY"]
TOPIC = os.environ.get("VIDEO_TOPIC") or "Как выжить ночью в зимнем лесу и не замёрзнуть"
LANG = os.environ.get("VIDEO_LANG") or "ru"

GROQ_BASE = "".join(["ht", "tps:/", "/api.", "groq", ".com", "/openai/v1"])
PIXABAY_ENDPOINT = "".join(["ht", "tps:/", "/pixabay", ".com", "/api/videos/"])
POLLINATIONS_BASE = "".join(["ht", "tps:/", "/image.", "pollinations", ".ai/prompt/"])
TORCH_CPU_URL = "".join(["ht", "tps:/", "/download.", "pytorch", ".org/whl/cpu"])

def ensure_tools():
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-U", "edge-tts", "static-ffmpeg"], check=True)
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
        "Write in Russian in the exact fast-paced storytelling style of the YouTube Shorts channel 'Записки Серёги'."
        if lang == "ru"
        else "Write in English in a fast-paced 3D animated survival/science Shorts style."
    )
    prompt = f"""You are a viral YouTube Shorts creator making 3D animated survival & science stories about a recurring character named Серёга (Serega).
Topic: {topic}
{lang_instruction}

Follow this exact narrative structure:
1. HOOK (first 2 sentences): Address the viewer directly ("Если ты..."), state the danger and a tight time limit, then introduce Серёга.
2. STEP-BY-STEP SURVIVAL / SCIENCE LOOP: Describe 4-5 concrete actions Серёга takes. For EVERY action, explain the simple physics, biology, or engineering reason why it works or why a common mistake is dangerous.
3. TWIST & PUNCHLINE: Resolve the crisis at dawn/end and finish with one witty, ironic closing sentence about Серёга.

Return ONLY a valid JSON object with keys:
- "title": catchy short title with 3 hashtags
- "script": energetic 45-55 second narration text (110-140 words, plain spoken words only, no emojis, no markdown, write all numbers as words so TTS reads them naturally)
- "scenes": list of 8 detailed English image prompts for 3D stylized cartoon animation scenes matching each stage of the story. Every prompt MUST feature the exact same character design: "3D stylized cartoon young man wearing a brown knit beanie hat, yellow puffer jacket, black sweatpants with white side stripes, brown boots, and a dark backpack", vertical 9:16 framing, dramatic cinematic lighting.
- "keywords": list of 4 short English backup video search queries."""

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
                "temperature": 0.75,
            },
            timeout=35,
        )
        if resp.status_code == 200:
            content = resp.json()["choices"][0]["message"]["content"]
            match = re.search(r"\{.*\}", content, re.DOTALL)
            if match:
                return json.loads(match.group(0))
        last_err = f"{model_id}: {resp.status_code} {resp.text}"
    raise RuntimeError(f"Groq failed: {last_err}")

def create_voice(script, lang):
    voice = "ru-RU-DmitryNeural" if lang == "ru" else "en-US-ChristopherNeural"
    res = subprocess.run(
        [
            "edge-tts",
            "--voice", voice,
            "--rate=+12%",
            "--text", script,
            "--write-media", "voice.mp3",
        ],
        check=False,
    )
    if res.returncode == 0 and os.path.exists("voice.mp3") and os.path.getsize("voice.mp3") > 2000:
        print("Voice generated via Edge-TTS DmitryNeural!")
        return

    print("Using Silero TTS v5 neural voice...")
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "-q", "omegaconf", "numpy", "torch", "--extra-index-url", TORCH_CPU_URL],
        check=True,
    )
    import torch
    import numpy as np

    lang_code = "ru" if lang == "ru" else "en"
    speaker_model = "v5_ru" if lang == "ru" else "v3_en"
    speaker_name = "aidar" if lang == "ru" else "en_0"

    model, _ = torch.hub.load(
        repo_or_dir="snakers4/silero-models",
        model="silero_tts",
        language=lang_code,
        speaker=speaker_model,
        trust_repo=True,
    )
    model.to(torch.device("cpu"))

    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", script) if s.strip()]
    chunks, buf = [], ""
    for s in sentences:
        if len(buf) + len(s) < 550:
            buf = (buf + " " + s).strip()
        else:
            if buf:
                chunks.append(buf)
            buf = s
    if buf:
        chunks.append(buf)

    audio_parts = []
    for ch in chunks:
        if lang == "ru":
            wav_tensor = model.apply_tts(
                text=ch, speaker=speaker_name, sample_rate=48000,
                put_accent=True, put_yo=True, put_stress_homo=True, put_yo_homo=True
            )
        else:
            wav_tensor = model.apply_tts(text=ch, speaker=speaker_name, sample_rate=48000)
        audio_parts.append(wav_tensor.numpy())

    full_audio = np.concatenate(audio_parts)
    pcm = np.int16(np.clip(full_audio, -1.0, 1.0) * 32767)
    with wave.open("raw_voice.wav", "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(48000)
        wf.writeframes(pcm.tobytes())

    subprocess.run(
        ["ffmpeg", "-y", "-i", "raw_voice.wav", "-filter:a", "atempo=1.10", "-b:a", "192k", "voice.mp3"],
        check=True,
    )

def format_vtt_time(sec):
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h:02d}:{m:02d}:{s:06.3f}"

def create_center_subs(script, total_dur):
    words = script.upper().split()
    chunks = []
    for i in range(0, len(words), 3):
        chunks.append(" ".join(words[i:i + 3]))

    total_chars = sum(len(c) for c in chunks) or 1
    t = 0.0
    with open("subs.vtt", "w", encoding="utf-8") as f:
        f.write("WEBVTT\n\n")
        for idx, ch in enumerate(chunks, 1):
            dt = total_dur * (len(ch) / total_chars)
            f.write(f"{idx}\n{format_vtt_time(t)} --> {format_vtt_time(t + dt)}\n{ch}\n\n")
            t += dt

def download_ai_scenes(scenes):
    os.makedirs("clips", exist_ok=True)
    imgs = []
    for idx, prompt in enumerate(scenes[:8]):
        encoded = urllib.parse.quote(prompt)
        url = f"{POLLINATIONS_BASE}{encoded}?width=768&height=1344&model=flux&nologo=true&seed={200 + idx}"
        try:
            r = requests.get(url, timeout=45)
            if r.status_code == 200 and len(r.content) > 15000 and "image" in r.headers.get("Content-Type", ""):
                path = f"clips/scene_{idx}.jpg"
                with open(path, "wb") as f:
                    f.write(r.content)
                imgs.append(path)
        except Exception:
            continue
    return imgs

def download_stock_videos(keywords):
    os.makedirs("clips", exist_ok=True)
    paths = []
    search_list = list(keywords) + ["winter forest", "campfire", "night snow"]
    for kw in search_list:
        if len(paths) >= 6:
            break
        r = requests.get(
            PIXABAY_ENDPOINT,
            params={"key": PIXABAY_API_KEY, "q": kw, "per_page": 5},
            timeout=20,
        )
        if r.status_code != 200:
            continue
        for hit in r.json().get("hits", []):
            videos = hit.get("videos", {})
            vid_url = videos.get("medium", {}).get("url") or videos.get("large", {}).get("url")
            if not vid_url:
                continue
            out = f"clips/clip_{len(paths)}.mp4"
            v_data = requests.get(vid_url, timeout=40).content
            if len(v_data) > 50000:
                with open(out, "wb") as f:
                    f.write(v_data)
                paths.append(out)
                break
    return paths

def build_video():
    ensure_tools()
    data = generate_script(TOPIC, LANG)
    script = re.sub(r"\s+", " ", data["script"]).strip()
    title = data.get("title", TOPIC)
    scenes = data.get("scenes") or []
    keywords = data.get("keywords") or ["winter forest", "campfire", "night sky", "snow"]

    with open("metadata.txt", "w", encoding="utf-8") as f:
        f.write(f"TITLE:\n{title}\n\nSCRIPT:\n{script}\n")

    create_voice(script, LANG)

    dur_out = subprocess.check_output(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            "voice.mp3",
        ]
    ).decode().strip()
    voice_dur = float(dur_out)
    total_dur = voice_dur + 0.3

    create_center_subs(script, voice_dur)

    ai_imgs = download_ai_scenes(scenes)
    parts = []
    if len(ai_imgs) >= 4:
        part_dur = total_dur / len(ai_imgs)
        frames = int(part_dur * 30) + 5
        for idx, img in enumerate(ai_imgs):
            part_name = f"clips/part_{idx}.mp4"
            zoom_expr = "min(zoom+0.0012,1.15)" if idx % 2 == 0 else "max(1.15-0.0012*on,1.0)"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-i", img,
                    "-vf",
                    f"scale=1280:2276:force_original_aspect_ratio=increase,crop=1280:2276,zoompan=z='{zoom_expr}':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=30,setsar=1",
                    "-t", f"{part_dur:.2f}",
                    "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p",
                    "-an", part_name,
                ],
                check=True,
            )
            parts.append(part_name)
    else:
        clips = download_stock_videos(keywords)
        if not clips:
            raise RuntimeError("No visuals downloaded")
        part_dur = total_dur / len(clips)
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

    style = "FontName=Arial,FontSize=21,Bold=1,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=3,Shadow=1,Alignment=5"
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
