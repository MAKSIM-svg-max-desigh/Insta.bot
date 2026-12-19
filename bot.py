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
ELEVENLABS_API_KEY = os.environ.get("ELEVENLABS_API_KEY", "").strip()
TOPIC = os.environ.get("VIDEO_TOPIC") or "Как выжить ночью в зимнем лесу без спичек"
LANG = os.environ.get("VIDEO_LANG") or "ru"

GROQ_BASE = "".join(["ht", "tps:/", "/api.", "groq", ".com", "/openai/v1"])
PIXABAY_ENDPOINT = "".join(["ht", "tps:/", "/pixabay", ".com", "/api/videos/"])
POLLINATIONS_BASE = "".join(["ht", "tps:/", "/image.", "pollinations", ".ai/prompt/"])
ELEVEN_URL = "".join(["ht", "tps:/", "/api.", "elevenlabs", ".io/v1/text-to-speech/pNInz6obpgDQGcFmaJgB"])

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
        "Write the voiceover script and title in Russian using engaging, dynamic storytelling like a popular survival/facts YouTube Shorts narrator."
        if lang == "ru"
        else "Write the voiceover script and title in English using dynamic Shorts storytelling."
    )
    prompt = f"""You are a viral YouTube Shorts & Instagram Reels creator (like Zack D. Films).
Topic: {topic}
{lang_instruction}
Return ONLY a valid JSON object (no extra text) with keys:
- "title": catchy short title with 3 hashtags
- "script": punchy, fast-paced 30-40 second narration text (plain spoken words only, no emojis, no markdown, write numbers as words so TTS reads them naturally)
- "scenes": list of 5 detailed English image prompts describing 3D stylized cartoon animation scenes matching the story (e.g. "3D stylized cartoon character in a snowy pine forest at twilight, dramatic lighting, vertical 9:16")
- "keywords": list of 4 short English search queries (1-2 words) as backup stock video queries."""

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
            timeout=30,
        )
        if resp.status_code == 200:
            content = resp.json()["choices"][0]["message"]["content"]
            match = re.search(r"\{.*\}", content, re.DOTALL)
            if match:
                return json.loads(match.group(0))
        last_err = f"{model_id}: {resp.status_code} {resp.text}"
    raise RuntimeError(f"Groq failed: {last_err}")

def create_voice(script, lang):
    if ELEVENLABS_API_KEY:
        try:
            r = requests.post(
                ELEVEN_URL,
                headers={
                    "xi-api-key": ELEVENLABS_API_KEY,
                    "Content-Type": "application/json",
                },
                json={
                    "text": script,
                    "model_id": "eleven_multilingual_v2",
                    "voice_settings": {"stability": 0.45, "similarity_boost": 0.8, "style": 0.35},
                },
                timeout=45,
            )
            if r.status_code == 200 and len(r.content) > 2000:
                with open("voice.mp3", "wb") as f:
                    f.write(r.content)
                print("Voice generated via ElevenLabs!")
                return
        except Exception as e:
            print("ElevenLabs fallback:", e)

    print("Generating expressive neural voice via Silero TTS...")
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "-q", "torch", "--index-url",
         "".join(["ht", "tps:/", "/download.", "pytorch", ".org/whl/cpu"])],
        check=True,
    )
    import torch
    import numpy as np

    lang_code = "ru" if lang == "ru" else "en"
    speaker_model = "v4_ru" if lang == "ru" else "v3_en"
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
        if len(buf) + len(s) < 600:
            buf = (buf + " " + s).strip()
        else:
            if buf:
                chunks.append(buf)
            buf = s
    if buf:
        chunks.append(buf)

    audio_parts = []
    for ch in chunks:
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
        ["ffmpeg", "-y", "-i", "raw_voice.wav", "-filter:a", "atempo=1.08", "-b:a", "192k", "voice.mp3"],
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
    for idx, prompt in enumerate(scenes[:5]):
        encoded = urllib.parse.quote(prompt)
        url = f"{POLLINATIONS_BASE}{encoded}?width=768&height=1344&model=flux&nologo=true&seed={100 + idx}"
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
    search_list = list(keywords) + ["winter forest", "night nature", "abstract"]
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
    ensure_ffmpeg()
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
    total_dur = voice_dur + 0.4

    create_center_subs(script, voice_dur)

    ai_imgs = download_ai_scenes(scenes)
    parts = []
    if len(ai_imgs) >= 3:
        part_dur = total_dur / len(ai_imgs)
        frames = int(part_dur * 30) + 5
        for idx, img in enumerate(ai_imgs):
            part_name = f"clips/part_{idx}.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-i", img,
                    "-vf",
                    f"scale=1280:2276:force_original_aspect_ratio=increase,crop=1280:2276,zoompan=z='min(zoom+0.0008,1.12)':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=30,setsar=1",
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
