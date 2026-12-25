#!/usr/bin/env python3
"""
Otonom 9:16 Reels üretim hattı.

Kullanım:
    python3 uret.py "Konu başlığı"
    python3 uret.py "Konu başlığı" --script hazir_senaryo.json   # LLM'i atla

Adımlar:
  1. Referans sahne (assets/reference/can_ve_mert.webp) kontrol edilir; yoksa üretim durur.
     Karakterler ve mekân yalnızca bu görselden gelir (CLAUDE.md §0).
  2. Konu için 550-650 karakterlik, samimi podcast dilinde iki kişilik diyalog -> script.json
     (GROQ_API_KEY veya GEMINI_API_KEY ile; ya da --script ile hazır dosya).
  3. ElevenLabs (eleven_multilingual_v2) ile seslendirme + kelime zamanları;
     kredi/erişim sorunu olursa otomatik edge-tts yedeği (ses.py).
  4. Leonardo ile konuya özel 1 B-roll -> assets/temp_broll.png
  5. Remotion ile 1080x1920 render -> output/son_video.mp4

Ortam değişkenleri:
  LEONARDO_API_KEY   Leonardo REST API anahtarı (varlık + B-roll üretimi için)
  LEONARDO_MODEL_ID  REST model UUID'si (varsayılan: Lucid Origin)
  GROQ_API_KEY / GEMINI_API_KEY  Diyalog üretimi için LLM
  ELEVENLABS_API_KEY Seslendirme (yoksa edge-tts kullanılır)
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

import ses

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
AUDIO_DIR = ASSETS / "audio"
OUTPUT_DIR = ROOT / "output"
REMOTION_DIR = ROOT / "remotion"
PUBLIC_DIR = REMOTION_DIR / "public"

FPS = 30
PLAYBACK_RATE = 1.08          # Remotion'da ses hızlandırma (1.06-1.10 bandı)
SCRIPT_CHARS = (550, 650)     # kredi tasarrufu için toplam senaryo uzunluğu
CHROMIUM = "/opt/pw-browsers/chromium"

# --- Referans sahne kilidi (CLAUDE.md §0) ---
REFERENCE_DIR = ASSETS / "reference"
REFERENCE_IMAGE = REFERENCE_DIR / "can_ve_mert.webp"          # ana referans (değiştirilmez)
# Yakın planlar ~4x büyütme istediği için render, referansın detay koruyan 2x büyütülmüş
# kopyasından yapılır (Leonardo Aurora Upscaler Precise; tasarım birebir aynı). Yoksa orijinal kullanılır.
REFERENCE_RENDER = REFERENCE_DIR / "can_ve_mert_2x.webp"
SCENE_JSON = REFERENCE_DIR / "scene.json"
WIDE_INTRO_MS = 3000
SCENE_DEFAULTS = {
    # Karakter konumları görsele göre 0-1 normalize; scene.json ile kalibre edilir
    "A": {"cx": 0.27, "cy": 0.52, "h": 0.62},   # sol, gözlüklü
    "B": {"cx": 0.73, "cy": 0.52, "h": 0.62},   # sağ, gözlüksüz
    "closeFill": 0.65,     # yakın planda karakter kadrajın %65'i
    "closeFocusY": 0.42,
    "wideFocusY": 0.42,
    "subtitleY": 0.72,     # alt-orta, sehpanın hemen üstü
    "names": {"A": None, "B": None},
}
# B-roll'un referans sahneyle aynı render dilinde kalması için her prompta eklenir
BROLL_STYLE_LOCK = (
    ", rendered in the exact same 3D stylized Pixar-like animation style as the reference scene, "
    "warm golden hour sunset lighting streaming from the left, warm amber and tan palette, "
    "soft cinematic global illumination, vertical 9:16 composition, "
    "not a photograph, not photorealistic, no other illustration style, no text, no logos"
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


def ensure_reference():
    """Referans sahne olmadan üretim yapılmaz; eski karakter setine sessizce dönülmez."""
    for d in (AUDIO_DIR, OUTPUT_DIR, REFERENCE_DIR):
        d.mkdir(parents=True, exist_ok=True)
    if not REFERENCE_IMAGE.exists():
        raise SystemExit(
            f"HATA: Referans sahne bulunamadı: {REFERENCE_IMAGE.relative_to(ROOT)}\n"
            "CLAUDE.md §0 gereği karakterler ve mekân yalnızca bu görselden alınır. "
            "Görseli bu yola ekleyip tekrar çalıştırın."
        )
    from PIL import Image

    src = REFERENCE_RENDER if REFERENCE_RENDER.exists() else REFERENCE_IMAGE
    with Image.open(src) as im:
        w, h = im.size
    cfg = json.loads(json.dumps(SCENE_DEFAULTS))
    if SCENE_JSON.exists():
        user = json.loads(SCENE_JSON.read_text(encoding="utf-8"))
        for k, v in user.items():
            if k.startswith("_"):
                continue
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    else:
        log("UYARI: scene.json yok; karakter konumları varsayılan değerlerle (kalibre edilmemiş).")
    cfg.update({"image": "scene.webp", "width": w, "height": h})
    cfg["_source"] = str(src)
    log(f"Referans sahne: {src.name} ({w}x{h})")
    return cfg


# ---------------------------------------------------------------------------
# Senaryo (LLM)
# ---------------------------------------------------------------------------
SCRIPT_PROMPT = """Sen viral Instagram Reels senaristisin. Konu: "{topic}"

İki yakın girişimci arkadaşın bir podcast'te sohbet ettiği, samimi ve merak uyandırıcı bir diyalog yaz.

KESİN KURALLAR
1. Kitabi/resmi Türkçe YASAK. İki yakın girişimci arkadaşın günlük konuşma dilini kullan:
   "bak şimdi", "aslında olay şu", "aynen öyle", "ya düşünsene", "valla", "e tabii", "hah işte" gibi
   doğal geçişlerle birbirlerinin lafını alıp devam etsinler. "Değerli izleyiciler", "sonuç olarak",
   "öncelikle belirtmek gerekir ki" gibi kalıplar yasak.
2. Seslendirme motorunun doğru yerde nefes alması ve tonlamayı düşürmemesi için noktalamayı
   stratejik kullan:
   - Düşünme/duraksama için cümle içinde üç nokta: "bak şimdi... olay şu"
   - Kısa geçiş/ara söz için boşluklu kısa tire: "ilk iki dakika - direkt demo"
   - Vurgu ve şaşkınlık için ünlem: "En tehlikelisi bu!"
   Her replikte en az bir tanesi olsun ama abartma.
3. TOPLAM uzunluk (tüm "text" alanlarındaki karakterler, boşluk dahil) {min_chars}-{max_chars}
   karakter arasında olmalı. Bu bandın dışına çıkma.
4. İki karakter de genç girişimci ve yakın arkadaş ({names_rule}):
   A (soldaki, gözlüklü): daha enerjik; soru sorar, itiraz eder, şaşırır.
   B (sağdaki, gözlüksüz): daha oturaklı; net ve somut konuşur ama samimidir.
5. 8-10 kısa replik. İlk replik güçlü bir kanca olsun; son replik kaydetmeye/paylaşmaya çağırsın.
   Emoji, sahne yönergesi, parantez içi açıklama yok.
6. "broll_prompt": senaryonun EN VURUCU anını anlatan, İngilizce, 3D stilize, dikey, yazısız
   tek bir sinematik konsept görsel promptu.
7. "broll_line": B-roll'un gösterileceği replik indeksi (0'dan başlar, diyalogun ortasına yakın).

SADECE şu JSON'u döndür:
{{"title": "...", "broll_prompt": "...", "broll_line": 4,
  "lines": [{{"speaker": "A", "text": "..."}}, {{"speaker": "B", "text": "..."}}]}}"""


def _extract_json(text):
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("LLM yanıtında JSON bulunamadı.")
    return json.loads(m.group(0))


def names_rule(names):
    if names and names.get("A") and names.get("B"):
        return f"A'nın adı {names['A']}, B'nin adı {names['B']}; gerekirse birbirlerine adlarıyla hitap etsinler"
    return "isimleri belirlenmedi; birbirlerine isimle hitap ETMESİNLER"


def generate_script(topic, names=None):
    prompt = SCRIPT_PROMPT.format(topic=topic, min_chars=SCRIPT_CHARS[0], max_chars=SCRIPT_CHARS[1],
                                  names_rule=names_rule(names))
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


def in_char_band(script):
    n = ses.script_char_count(script)
    return SCRIPT_CHARS[0] <= n <= SCRIPT_CHARS[1], n


def generate_script_in_band(topic, names=None, attempts=3):
    """LLM bazen uzunluk kuralını kaçırır: band dışındaysa tekrar üret, en yakınını tut."""
    best, best_dist = None, None
    for i in range(attempts):
        script = validate_script(generate_script(topic, names))
        ok, n = in_char_band(script)
        if ok:
            return script
        dist = min(abs(n - SCRIPT_CHARS[0]), abs(n - SCRIPT_CHARS[1]))
        log(f"Senaryo {n} karakter (hedef {SCRIPT_CHARS[0]}-{SCRIPT_CHARS[1]}); tekrar deneniyor ({i + 1}/{attempts})")
        if best is None or dist < best_dist:
            best, best_dist = script, dist
    log("UYARI: hedef karakter bandı tutturulamadı; en yakın senaryo kullanılıyor.")
    return best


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
    # Not: REST yolunda referans görsel Image Reference olarak verilmiyor; stil kilidi prompt ile sağlanır
    leonardo_generate(script["broll_prompt"] + BROLL_STYLE_LOCK, 864, 1536, dst)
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
def prepare_public(scene):
    PUBLIC_DIR.mkdir(parents=True, exist_ok=True)
    pub_audio = PUBLIC_DIR / "audio"
    if pub_audio.exists():
        shutil.rmtree(pub_audio)
    shutil.copytree(AUDIO_DIR, pub_audio)
    for src, name in [(Path(scene["_source"]), "scene.webp"), (ASSETS / "temp_broll.png", "broll.png")]:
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
    ap.add_argument("--tts", choices=["auto", "elevenlabs", "edge"], default="auto",
                    help="Seslendirme motoru (auto: ElevenLabs, sorun olursa edge-tts)")
    ap.add_argument("--speed", type=float, default=PLAYBACK_RATE,
                    help="Remotion playbackRate (önerilen 1.06-1.10)")
    ap.add_argument("--edge-rate", default="+0%", help="edge-tts yedeğinin kendi hızı")
    ap.add_argument("--audio-dir", help="Hazır line_XX.mp3 dosyaları (ör. ElevenLabs uygulamasından)")
    ap.add_argument("--reuse-broll", action="store_true", help="Mevcut temp_broll.png'yi kullan")
    args = ap.parse_args()

    scene = ensure_reference()

    if args.script:
        script = json.loads(Path(args.script).read_text(encoding="utf-8"))
    else:
        log("Diyalog üretiliyor...")
        script = generate_script_in_band(args.topic, scene.get("names"))
    script = validate_script(script)
    ok, n_chars = in_char_band(script)
    if not ok:
        log(f"UYARI: senaryo {n_chars} karakter; hedef {SCRIPT_CHARS[0]}-{SCRIPT_CHARS[1]}.")
    script["topic"] = args.topic
    (ROOT / "script.json").write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"script.json yazıldı ({len(script['lines'])} replik, {n_chars} karakter).")

    if not 1.06 <= args.speed <= 1.10:
        log(f"UYARI: --speed {args.speed} önerilen 1.06-1.10 bandının dışında.")
    timeline, total_ms, provider = ses.synthesize(
        script, AUDIO_DIR, speed=args.speed, provider=args.tts,
        edge_rate=args.edge_rate, external_dir=args.audio_dir,
    )
    log(f"Seslendirme: {provider} | toplam süre: {total_ms / 1000:.1f} sn")

    has_broll = ensure_broll(script, args.reuse_broll)
    b_start, b_end = broll_window(timeline, total_ms, script["broll_line"])

    prepare_public(scene)
    props = {
        "fps": FPS,
        "totalMs": total_ms + 700,
        "lines": timeline,
        "scene": {k: v for k, v in scene.items() if k not in ("names", "_source")},
        "playbackRate": args.speed,
        "wideIntroMs": WIDE_INTRO_MS,
        "broll": {"enabled": has_broll, "startMs": b_start, "endMs": b_end},
    }
    out = render(props)
    log(f"Bitti: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    sys.exit(main())
