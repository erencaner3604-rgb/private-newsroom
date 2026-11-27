#!/usr/bin/env python3
"""
Otonom 9:16 Reels üretim hattı.

Kullanım:
    python3 uret.py "Konu başlığı"
    python3 uret.py "Konu başlığı" --script hazir_senaryo.json   # LLM'i atla

Adımlar:
  1. Sabit varlıklar (karakterler + stüdyo) yoksa Leonardo REST API ile üretilir,
     karakterlerin arka planı rembg ile temizlenir. Varsa dokunulmaz.
  2. Konu için ~45 sn'lik iki kişilik Türkçe diyalog -> script.json
     (GROQ_API_KEY veya GEMINI_API_KEY ile; ya da --script ile hazır dosya).
  3. edge-tts ile her replik ayrı sesle .mp3 + kelime zamanlamaları (ms).
  4. Leonardo ile konuya özel 1 B-roll -> assets/temp_broll.png
  5. Remotion ile 1080x1920 render -> output/son_video.mp4

Ortam değişkenleri:
  LEONARDO_API_KEY   Leonardo REST API anahtarı (varlık + B-roll üretimi için)
  LEONARDO_MODEL_ID  REST model UUID'si (varsayılan: Lucid Origin)
  GROQ_API_KEY / GEMINI_API_KEY  Diyalog üretimi için LLM
"""
import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
CHAR_DIR = ASSETS / "characters"
BG_DIR = ASSETS / "backgrounds"
AUDIO_DIR = ASSETS / "audio"
OUTPUT_DIR = ROOT / "output"
REMOTION_DIR = ROOT / "remotion"
PUBLIC_DIR = REMOTION_DIR / "public"

FPS = 30
GAP_MS = 180  # replikler arası nefes payı
VOICES = {"A": "tr-TR-AhmetNeural", "B": "tr-TR-EmelNeural"}
SPEAKER_NAMES = {"A": "Kaan · Kurucu", "B": "Elif · Yatırımcı"}
CHROMIUM = "/opt/pw-browsers/chromium"

CHARACTER_PROMPTS = {
    "char_a": (
        "3D stylized Pixar-like character render, upper body from waist up, energetic young "
        "Turkish male startup founder in his late 20s, messy dark hair, short beard, big confident "
        "smile, casual navy hoodie over a white t-shirt, expressive hands gesturing, facing slightly "
        "to the right, soft studio lighting, isolated on a plain solid light grey background, no text"
    ),
    "char_b": (
        "3D stylized Pixar-like character render, upper body from waist up, analytical Turkish "
        "female angel investor in her mid 30s, sleek brown hair, thin-framed glasses, calm skeptical "
        "half-smile, tailored beige blazer over a black top, arms loosely crossed, facing slightly to "
        "the left, soft studio lighting, isolated on a plain solid light grey background, no text"
    ),
}
STUDIO_PROMPT = (
    "3D stylized render of a modern startup podcast studio interior, vertical composition, warm "
    "wooden acoustic wall panels, soft purple and teal neon accent lights, a small round table with "
    "two microphones on boom arms, blurred bookshelf and plants, cinematic depth of field, empty "
    "room with no people, no text, no logos"
)


def log(msg):
    print(f"[uret] {msg}", flush=True)


# ---------------------------------------------------------------------------
# Leonardo REST API
# ---------------------------------------------------------------------------
def leonardo_generate(prompt, width, height, out_path):
    import requests

    key = os.environ.get("LEONARDO_API_KEY", "").strip()
    if not key:
        raise RuntimeError("LEONARDO_API_KEY tanımlı değil; görsel üretilemiyor.")
    model_id = os.environ.get("LEONARDO_MODEL_ID", "7b592283-e8a7-4c5a-9ba6-d18c31f258b9")
    headers = {"Authorization": f"Bearer {key}", "accept": "application/json",
               "content-type": "application/json"}
    base = "https://cloud.leonardo.ai/api/rest/v1"
    r = requests.post(f"{base}/generations", headers=headers, timeout=60, json={
        "prompt": prompt, "modelId": model_id, "width": width, "height": height, "num_images": 1,
    })
    r.raise_for_status()
    gen_id = r.json()["sdGenerationJob"]["generationId"]
    log(f"Leonardo üretimi başladı: {gen_id}")
    for _ in range(90):
        time.sleep(4)
        g = requests.get(f"{base}/generations/{gen_id}", headers=headers, timeout=60).json()
        job = g.get("generations_by_pk") or {}
        if job.get("status") == "COMPLETE" and job.get("generated_images"):
            url = job["generated_images"][0]["url"]
            img = requests.get(url, timeout=120)
            img.raise_for_status()
            Path(out_path).write_bytes(img.content)
            return out_path
        if job.get("status") == "FAILED":
            raise RuntimeError(f"Leonardo üretimi başarısız: {gen_id}")
    raise TimeoutError(f"Leonardo üretimi zaman aşımına uğradı: {gen_id}")


def remove_background(src, dst):
    from PIL import Image
    from rembg import remove

    im = remove(Image.open(src).convert("RGB"))
    im = im.crop(im.getbbox())
    im.save(dst)


def ensure_fixed_assets():
    """Karakter ve stüdyo görselleri yoksa üret; varsa dokunma."""
    for d in (CHAR_DIR, BG_DIR, AUDIO_DIR, OUTPUT_DIR):
        d.mkdir(parents=True, exist_ok=True)
    for name, prompt in CHARACTER_PROMPTS.items():
        dst = CHAR_DIR / f"{name}.png"
        if dst.exists():
            log(f"{dst.name} mevcut, tekrar üretilmiyor.")
            continue
        raw = CHAR_DIR / f"{name}_raw.jpg"
        leonardo_generate(prompt, 832, 1216, raw)
        remove_background(raw, dst)
        raw.unlink(missing_ok=True)
        log(f"{dst.name} üretildi.")
    studio = BG_DIR / "studio.png"
    if studio.exists():
        log("studio.png mevcut, tekrar üretilmiyor.")
    else:
        leonardo_generate(STUDIO_PROMPT, 864, 1536, studio)


# ---------------------------------------------------------------------------
# Senaryo (LLM)
# ---------------------------------------------------------------------------
SCRIPT_PROMPT = """Sen viral Instagram Reels senaristisin. Konu: "{topic}"

İki karakter arasında, sesli okunduğunda TOPLAM 45 saniye sürecek (yaklaşık 85-95 kelime; Türkçe TTS ~2.1 kelime/sn okur)
akıcı, merak uyandırıcı, doğal konuşma Türkçesiyle bir diyalog yaz.
- A = Kaan: enerjik, meraklı girişimci kurucu. Soruları sorar, itiraz eder.
- B = Elif: analitik, deneyimli yatırımcı. Net, somut cevaplar verir.
- İlk replik güçlü bir kanca (hook) olsun; son replik izleyiciyi kaydetmeye/paylaşmaya çağırsın.
- 9-12 replik, her biri en fazla 2 kısa cümle. Emoji, sahne yönergesi, tırnak içi açıklama yok.
- "broll_prompt": senaryonun EN VURUCU anını anlatan, İngilizce, 3D stilize, dikey, yazısız
  tek bir sinematik konsept görsel promptu.
- "broll_line": B-roll'un gösterileceği replik indeksi (0'dan başlar, diyalogun ortasına yakın).

SADECE şu JSON'u döndür:
{{"title": "...", "broll_prompt": "...", "broll_line": 4,
  "lines": [{{"speaker": "A", "text": "..."}}, {{"speaker": "B", "text": "..."}}]}}"""


def _extract_json(text):
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("LLM yanıtında JSON bulunamadı.")
    return json.loads(m.group(0))


def generate_script(topic):
    prompt = SCRIPT_PROMPT.format(topic=topic)
    groq_key = os.environ.get("GROQ_API_KEY", "").strip()
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if groq_key:
        from groq import Groq

        resp = Groq(api_key=groq_key).chat.completions.create(
            model=os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile"),
            messages=[{"role": "user", "content": prompt}],
            temperature=0.8,
            response_format={"type": "json_object"},
        )
        return _extract_json(resp.choices[0].message.content)
    if gemini_key:
        import google.generativeai as genai

        genai.configure(api_key=gemini_key)
        model = genai.GenerativeModel(os.environ.get("GEMINI_MODEL", "gemini-1.5-flash"))
        return _extract_json(model.generate_content(prompt).text)
    raise RuntimeError(
        "Diyalog üretmek için GROQ_API_KEY veya GEMINI_API_KEY gerekli "
        "(ya da --script ile hazır bir senaryo dosyası verin)."
    )


def validate_script(script):
    lines = script.get("lines") or []
    if len(lines) < 2:
        raise ValueError("Senaryoda en az 2 replik olmalı.")
    for ln in lines:
        if ln.get("speaker") not in ("A", "B") or not ln.get("text", "").strip():
            raise ValueError(f"Geçersiz replik: {ln}")
    script.setdefault("broll_line", len(lines) // 2)
    return script


# ---------------------------------------------------------------------------
# Ses (edge-tts)
# ---------------------------------------------------------------------------
def probe_ms(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
         "default=nw=1:nk=1", str(path)], capture_output=True, text=True, check=True,
    ).stdout.strip()
    return int(round(float(out) * 1000))


async def tts_line(text, voice, out_path, rate):
    import ssl

    import edge_tts
    import edge_tts.communicate as _ec

    # edge-tts kendi certifi bağlamını kullanır ve sistem proxy'sini okumaz.
    # Kurumsal/sandbox proxy arkasında çalışabilmek için ikisini de ortamdan al.
    ca = os.environ.get("SSL_CERT_FILE")
    if ca and Path(ca).exists():
        _ec._SSL_CTX = ssl.create_default_context(cafile=ca)
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")

    comm = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary", proxy=proxy)
    words = []
    with open(out_path, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                # offset/duration 100 ns biriminde
                words.append({
                    "text": chunk["text"],
                    "start": round(chunk["offset"] / 10_000),
                    "end": round((chunk["offset"] + chunk["duration"]) / 10_000),
                })
    return words


def fallback_word_timing(text, duration_ms):
    """WordBoundary gelmezse süreyi harf sayısına göre dağıt."""
    tokens = text.split()
    total = sum(len(t) for t in tokens) or 1
    t, out = 0.0, []
    for tok in tokens:
        d = duration_ms * len(tok) / total
        out.append({"text": tok, "start": round(t), "end": round(t + d)})
        t += d
    return out


def attach_punctuation(text, words):
    """edge-tts noktalama döndürmez; altyazıda orijinal yazımı göstermek için eşle."""
    tokens = text.split()
    if len(tokens) != len(words):
        return words
    for w, tok in zip(words, tokens):
        w["text"] = tok
    return words


def synthesize(script, rate):
    for old in AUDIO_DIR.glob("line_*.mp3"):
        old.unlink()
    cursor = 0
    timeline = []
    for i, ln in enumerate(script["lines"]):
        path = AUDIO_DIR / f"line_{i:02d}.mp3"
        words = []
        for attempt in range(3):
            try:
                words = asyncio.run(tts_line(ln["text"], VOICES[ln["speaker"]], path, rate))
                break
            except Exception as e:  # ağ hataları için tekrar dene
                if attempt == 2:
                    raise
                log(f"TTS hatası ({e}); tekrar deneniyor...")
                time.sleep(2 * (attempt + 1))
        file_ms = probe_ms(path)
        if words:
            words = attach_punctuation(ln["text"], words)
            # edge-tts mp3'lerinin başında/sonunda sessizlik var: ilk ve son kelimeye göre kırp
            lead = max(0, words[0]["start"] - 60)
            dur = min(file_ms, words[-1]["end"] + 220) - lead
            for w in words:
                w["start"] -= lead
                w["end"] -= lead
        else:
            lead, dur = 0, file_ms
            words = fallback_word_timing(ln["text"], dur)
        timeline.append({
            "speaker": ln["speaker"], "text": ln["text"], "audio": f"audio/{path.name}",
            "startMs": cursor, "durationMs": dur, "trimStartMs": lead, "words": words,
        })
        log(f"Replik {i:02d} [{ln['speaker']}] {dur} ms (dosya {file_ms} ms)")
        cursor += dur + GAP_MS
    return timeline, cursor - GAP_MS


# ---------------------------------------------------------------------------
# B-roll
# ---------------------------------------------------------------------------
def ensure_broll(script, reuse):
    dst = ASSETS / "temp_broll.png"
    if reuse and dst.exists():
        log("--reuse-broll: mevcut temp_broll.png kullanılıyor.")
        return True
    if not os.environ.get("LEONARDO_API_KEY"):
        if dst.exists():
            log("UYARI: LEONARDO_API_KEY yok; mevcut temp_broll.png kullanılıyor (konuyla eşleşmeyebilir).")
            return True
        log("UYARI: LEONARDO_API_KEY yok ve temp_broll.png bulunamadı; B-roll atlanıyor.")
        return False
    leonardo_generate(script["broll_prompt"], 864, 1536, dst)
    log("B-roll üretildi: assets/temp_broll.png")
    return True


def broll_window(timeline, total_ms, line_idx):
    """B-roll'u kuraldaki 15-25 sn penceresine, video kısaysa ortaya yerleştir."""
    if total_ms >= 27_000:
        return 15_000, 25_000
    mid = total_ms / 2
    span = min(10_000, total_ms * 0.3)
    return int(mid - span / 2), int(mid + span / 2)


# ---------------------------------------------------------------------------
# Render
# ---------------------------------------------------------------------------
def prepare_public():
    PUBLIC_DIR.mkdir(parents=True, exist_ok=True)
    pub_audio = PUBLIC_DIR / "audio"
    if pub_audio.exists():
        shutil.rmtree(pub_audio)
    shutil.copytree(AUDIO_DIR, pub_audio)
    for src, name in [(CHAR_DIR / "char_a.png", "char_a.png"), (CHAR_DIR / "char_b.png", "char_b.png"),
                      (BG_DIR / "studio.png", "studio.png"), (ASSETS / "temp_broll.png", "broll.png")]:
        if src.exists():
            shutil.copy2(src, PUBLIC_DIR / name)


def render(props):
    props_path = REMOTION_DIR / "props.json"
    props_path.write_text(json.dumps(props, ensure_ascii=False, indent=2), encoding="utf-8")
    out = OUTPUT_DIR / "son_video.mp4"
    cmd = ["npx", "remotion", "render", "src/index.ts", "Reels", str(out),
           f"--props={props_path}", "--codec=h264", "--crf=20", "--log=warn",
           f"--concurrency={os.cpu_count() or 2}"]
    if Path(CHROMIUM).exists():
        cmd.append(f"--browser-executable={CHROMIUM}")
    log("Remotion render başlıyor...")
    subprocess.run(cmd, cwd=REMOTION_DIR, check=True)
    return out


def main():
    ap = argparse.ArgumentParser(description="Otonom 9:16 Reels üretim hattı")
    ap.add_argument("topic", help="Video konusu")
    ap.add_argument("--script", help="Hazır senaryo JSON'u (LLM adımını atlar)")
    ap.add_argument("--rate", default="+8%", help="edge-tts konuşma hızı (ör. +6%%)")
    ap.add_argument("--reuse-broll", action="store_true", help="Mevcut temp_broll.png'yi kullan")
    args = ap.parse_args()

    ensure_fixed_assets()

    if args.script:
        script = json.loads(Path(args.script).read_text(encoding="utf-8"))
    else:
        log("Diyalog üretiliyor...")
        script = generate_script(args.topic)
    script = validate_script(script)
    script["topic"] = args.topic
    (ROOT / "script.json").write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"script.json yazıldı ({len(script['lines'])} replik).")

    timeline, total_ms = synthesize(script, args.rate)
    log(f"Toplam ses süresi: {total_ms / 1000:.1f} sn")

    has_broll = ensure_broll(script, args.reuse_broll)
    b_start, b_end = broll_window(timeline, total_ms, script["broll_line"])

    prepare_public()
    props = {
        "title": script.get("title", args.topic),
        "fps": FPS,
        "totalMs": total_ms + 700,
        "lines": timeline,
        "speakerNames": SPEAKER_NAMES,
        "broll": {"enabled": has_broll, "startMs": b_start, "endMs": b_end},
    }
    out = render(props)
    log(f"Bitti: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    sys.exit(main())
