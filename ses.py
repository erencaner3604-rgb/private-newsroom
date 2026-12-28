"""
Seslendirme modülü: ElevenLabs (ana) -> edge-tts (yedek) + kırpma + kelime hizalama.

Sağlayıcılar
  elevenlabs : REST /with-timestamps (karakter hizalaması ile kesin kelime zamanları)
  edge       : Microsoft edge-tts (WordBoundary ile kelime zamanları)
  external   : Dışarıda üretilmiş line_XX.mp3 dosyaları (ör. ElevenLabs uygulaması/MCP);
               kelime zamanları ses enerjisine göre tahmin edilir.

Çıktı zaman çizelgesi, Remotion'daki playbackRate hızlandırması hesaba katılarak
"kompozisyon zamanı" (ms) cinsinden döner.
"""
import asyncio
import base64
import json
import os
import re
import shutil
import ssl
import subprocess
import time
from pathlib import Path

# ---------------------------------------------------------------------------
# Ayarlar
# ---------------------------------------------------------------------------
ELEVEN_MODEL = "eleven_multilingual_v2"
ELEVEN_API = "https://api.elevenlabs.io/v1"

# Sesler: ElevenLabs kütüphanesinden test edilerek seçildi (CLAUDE.md'ye bkz.)
#   A = soldaki gözlüklü girişimci (daha enerjik) -> "Alp - Friendly, Casual, Clear"
#   B = sağdaki gözlüksüz girişimci (daha oturaklı) -> "Bahadır - Podcast Host"
ELEVEN_VOICES = {
    "A": {
        "voice_id": "QKYtglm8EuIgEe3ZmvUj",
        "name": "Alp",
        "settings": {"stability": 0.35, "similarity_boost": 0.75, "style": 0.55, "use_speaker_boost": True},
    },
    "B": {
        "voice_id": "0ihNFH9CLA2jdpJLovFF",
        "name": "Bahadır",
        "settings": {"stability": 0.45, "similarity_boost": 0.75, "style": 0.40, "use_speaker_boost": True},
    },
}
# edge-tts'de tek Türkçe erkek ses var; iki karakter ayırt edilsin diye B daha pes perdede
EDGE_VOICES = {
    "A": {"voice": "tr-TR-AhmetNeural", "pitch": "+0Hz"},
    "B": {"voice": "tr-TR-AhmetNeural", "pitch": "-12Hz"},
}
LOUDNESS_LUFS = -16  # her replik aynı algılanan ses seviyesine çekilir

HANDOFF_GAP_MS = 150     # konuşmacı değişirken boşluk (kompozisyon zamanı)
SAME_SPEAKER_GAP_MS = 300
LEAD_PAD_MS = 40         # ilk kelimeden önce bırakılan pay
TAIL_PAD_MS = 160        # son kelimeden sonra bırakılan pay


def log(msg):
    print(f"[ses] {msg}", flush=True)


class TTSUnavailable(Exception):
    """Sağlayıcı kullanılamıyor (kredi bitti, yetki yok, ağ yok...) -> yedeğe geç."""


# ---------------------------------------------------------------------------
# Yardımcılar
# ---------------------------------------------------------------------------
def display_tokens(text):
    """Altyazıda gösterilecek kelimeler: yalnız noktalamadan oluşan parçalar ('-', '...') atılır."""
    return [t for t in text.split() if re.search(r"\w", t)]


def script_char_count(script):
    return sum(len(ln["text"]) for ln in script["lines"])


def probe_ms(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
         "default=nw=1:nk=1", str(path)], capture_output=True, text=True, check=True,
    ).stdout.strip()
    return int(round(float(out) * 1000))


def _load_mono(path, sr=16000):
    import numpy as np

    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(sr),
                          "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32), sr


def _voiced_mask(path, frame_ms=10):
    """10 ms'lik karelerde konuşma var/yok maskesi (kısa iç boşluklar doldurulur)."""
    import numpy as np

    x, sr = _load_mono(path)
    n = int(sr * frame_ms / 1000)
    frames = len(x) // n
    rms = np.sqrt(np.mean(x[: frames * n].reshape(frames, n) ** 2, axis=1))
    thr = max(0.008, 0.08 * float(np.percentile(rms, 95)))
    voiced = rms > thr
    # 80 ms'den kısa sessizlikleri (patlamalı ünsüzler vb.) konuşma say
    gap = 0
    for i in range(len(voiced)):
        if voiced[i]:
            if 0 < gap <= 8:
                voiced[i - gap:i] = True
            gap = 0
        else:
            gap += 1
    return voiced, frame_ms


def speech_bounds_ms(path):
    voiced, fm = _voiced_mask(path)
    idx = voiced.nonzero()[0]
    if len(idx) == 0:
        return 0, probe_ms(path)
    return int(idx[0] * fm), int((idx[-1] + 1) * fm)


def estimate_word_timing(path, text):
    """Kelime zamanlarını sesin konuşulan kısımlarına harf ağırlığıyla yay.

    Sessizlikler ('...', '-' duraksamaları) atlandığı için düz orantılamaya göre
    altyazı senkronu belirgin şekilde daha iyidir.
    """
    import numpy as np

    tokens = display_tokens(text)
    voiced, fm = _voiced_mask(path)
    vidx = voiced.nonzero()[0]
    if not tokens:
        return []
    if len(vidx) == 0:
        return [{"text": t, "start": 0, "end": 0} for t in tokens]
    weights = np.array([len(re.sub(r"\W", "", t)) + 1 for t in tokens], float)
    cum = np.concatenate([[0], np.cumsum(weights)]) / weights.sum()
    nv = len(vidx)

    def at(frac, end=False):
        k = min(nv - 1, max(0, int(round(frac * nv)) - (1 if end else 0)))
        return int((vidx[k] + (1 if end else 0)) * fm)

    return [{"text": t, "start": at(cum[i]), "end": at(cum[i + 1], end=True)} for i, t in enumerate(tokens)]


def map_display_text(text, words):
    """Sağlayıcının kelimelerini orijinal yazımla (noktalama dahil) eşle."""
    tokens = display_tokens(text)
    if len(tokens) == len(words):
        for w, tok in zip(words, tokens):
            w["text"] = tok
    return words


def trim_audio(path, start_ms, end_ms):
    """Baştaki/sondaki sessizliği örnek hassasiyetinde kes ve ses seviyesini eşitle (yerinde).

    Farklı sesler farklı seviyede gelir (testte Bahadır, Alp'ten ~7 dB yüksekti);
    loudnorm ile her replik aynı algılanan seviyeye çekilir.
    """
    tmp = path.with_suffix(".trim.mp3")
    subprocess.run([
        "ffmpeg", "-v", "error", "-y", "-i", str(path),
        "-af", (f"atrim=start={start_ms / 1000:.3f}:end={end_ms / 1000:.3f},asetpts=N/SR/TB,"
                f"loudnorm=I={LOUDNESS_LUFS}:TP=-1.5:LRA=11,aresample=44100"),
        "-c:a", "libmp3lame", "-b:a", "192k", str(tmp),
    ], check=True)
    tmp.replace(path)


# ---------------------------------------------------------------------------
# ElevenLabs
# ---------------------------------------------------------------------------
def _eleven_key():
    return os.environ.get("ELEVENLABS_API_KEY", "").strip()


def eleven_remaining_chars():
    """Kalan karakter kotası; okunamazsa None."""
    import requests

    try:
        r = requests.get(f"{ELEVEN_API}/user/subscription", headers={"xi-api-key": _eleven_key()}, timeout=20)
        if r.status_code != 200:
            return None
        d = r.json()
        return int(d["character_limit"]) - int(d["character_count"])
    except Exception:
        return None


def _eleven_error(r):
    try:
        detail = r.json().get("detail")
    except Exception:
        detail = r.text[:200]
    if isinstance(detail, dict):
        return detail.get("status", ""), detail.get("message", "")
    return "", str(detail)


def eleven_tts_line(text, speaker, out_path, prev_text=None, next_text=None):
    """Tek repliği seslendir; dosyayı yazar, kelime zamanlarını (ms) döndürür."""
    import requests

    v = ELEVEN_VOICES[speaker]
    body = {"text": text, "model_id": ELEVEN_MODEL, "voice_settings": v["settings"]}
    # Komşu replikler tonlamanın cümleler arasında kopmamasına yardım eder
    if prev_text:
        body["previous_text"] = prev_text
    if next_text:
        body["next_text"] = next_text
    url = f"{ELEVEN_API}/text-to-speech/{v['voice_id']}/with-timestamps?output_format=mp3_44100_128"
    for attempt in range(4):
        try:
            r = requests.post(url, headers={"xi-api-key": _eleven_key()}, json=body, timeout=120)
        except requests.RequestException as e:
            if attempt == 3:
                raise TTSUnavailable(f"ElevenLabs'a ulaşılamadı: {e}")
            time.sleep(2 * (attempt + 1))
            continue
        if r.status_code == 200:
            break
        status, msg = _eleven_error(r)
        # Eşzamanlılık/yoğunluk -> bekle ve tekrar dene; diğer her şey -> yedeğe geç
        if r.status_code == 429 or status in ("too_many_concurrent_requests", "system_busy"):
            if attempt < 3:
                time.sleep(3 * (attempt + 1))
                continue
        raise TTSUnavailable(f"ElevenLabs {r.status_code} {status}: {msg}")
    d = r.json()
    Path(out_path).write_bytes(base64.b64decode(d["audio_base64"]))

    al = d.get("alignment") or d.get("normalized_alignment")
    if not al:
        return estimate_word_timing(out_path, text)
    words, cur, cs, ce = [], "", None, None
    for ch, s, e in zip(al["characters"], al["character_start_times_seconds"], al["character_end_times_seconds"]):
        if ch.isspace():
            if cur:
                words.append({"text": cur, "start": round(cs * 1000), "end": round(ce * 1000)})
            cur, cs = "", None
            continue
        if cs is None:
            cs = s
        cur += ch
        ce = e
    if cur:
        words.append({"text": cur, "start": round(cs * 1000), "end": round(ce * 1000)})
    words = [w for w in words if re.search(r"\w", w["text"])]
    return map_display_text(text, words)


# ---------------------------------------------------------------------------
# edge-tts (yedek)
# ---------------------------------------------------------------------------
async def _edge_stream(text, voice, out_path, rate, pitch="+0Hz"):
    import edge_tts
    import edge_tts.communicate as _ec

    # edge-tts kendi certifi bağlamını kullanır ve sistem proxy'sini okumaz
    ca = os.environ.get("SSL_CERT_FILE")
    if ca and Path(ca).exists():
        _ec._SSL_CTX = ssl.create_default_context(cafile=ca)
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    comm = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, boundary="WordBoundary", proxy=proxy)
    words = []
    with open(out_path, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                words.append({
                    "text": chunk["text"],
                    "start": round(chunk["offset"] / 10_000),
                    "end": round((chunk["offset"] + chunk["duration"]) / 10_000),
                })
    return words


def edge_tts_line(text, speaker, out_path, rate):
    for attempt in range(3):
        try:
            v = EDGE_VOICES[speaker]
            words = asyncio.run(_edge_stream(text, v["voice"], out_path, rate, v["pitch"]))
            if words:
                return map_display_text(text, words)
            return estimate_word_timing(out_path, text)
        except Exception as e:
            if attempt == 2:
                raise
            log(f"edge-tts hatası ({e}); tekrar deneniyor...")
            time.sleep(2 * (attempt + 1))


# ---------------------------------------------------------------------------
# Ana giriş
# ---------------------------------------------------------------------------
def _choose_provider(script, provider):
    if provider == "edge":
        return "edge"
    if not _eleven_key():
        if provider == "elevenlabs":
            log("UYARI: ELEVENLABS_API_KEY yok; edge-tts yedeğine geçiliyor.")
        return "edge"
    need = script_char_count(script)
    left = eleven_remaining_chars()
    if left is not None and left < need:
        log(f"UYARI: ElevenLabs kotası yetersiz (kalan {left}, gereken {need}); edge-tts yedeğine geçiliyor.")
        return "edge"
    return "elevenlabs"


def synthesize(script, audio_dir, speed=1.08, provider="auto", edge_rate="+0%", external_dir=None):
    """Tüm replikleri seslendir, kırp, hizala; (timeline, toplam_ms, kullanılan_sağlayıcı) döndür."""
    audio_dir = Path(audio_dir)
    audio_dir.mkdir(parents=True, exist_ok=True)
    lines = script["lines"]
    for old in audio_dir.glob("line_*.mp3"):
        old.unlink()

    used = "external" if external_dir else _choose_provider(script, provider)
    raw = []  # (path, words_ms_in_file)

    if used == "external":
        for i, ln in enumerate(lines):
            src = Path(external_dir) / f"line_{i:02d}.mp3"
            if not src.exists():
                raise FileNotFoundError(f"{src} bulunamadı (--audio-dir her replik için line_XX.mp3 içermeli).")
            dst = audio_dir / src.name
            shutil.copy2(src, dst)
            raw.append((dst, None))
    if used == "elevenlabs":
        log(f"ElevenLabs ({ELEVEN_MODEL}) ile seslendiriliyor...")
        try:
            for i, ln in enumerate(lines):
                path = audio_dir / f"line_{i:02d}.mp3"
                prev_t = lines[i - 1]["text"] if i > 0 else None
                next_t = lines[i + 1]["text"] if i + 1 < len(lines) else None
                raw.append((path, eleven_tts_line(ln["text"], ln["speaker"], path, prev_t, next_t)))
        except TTSUnavailable as e:
            # Sesler karışmasın diye tüm senaryo yedek motorla baştan seslendirilir
            log(f"UYARI: {e} -> tüm replikler edge-tts ile yeniden üretiliyor.")
            used, raw = "edge", []
    if used == "edge":
        log("edge-tts ile seslendiriliyor...")
        for i, ln in enumerate(lines):
            path = audio_dir / f"line_{i:02d}.mp3"
            raw.append((path, edge_tts_line(ln["text"], ln["speaker"], path, edge_rate)))

    timeline, end_ms = [], 0
    prev_speech_end = None  # önceki repliğin duyulan konuşmasının bittiği an (kompozisyon ms)
    for i, (ln, (path, words)) in enumerate(zip(lines, raw)):
        file_ms = probe_ms(path)
        if words:
            s_ms = max(0, words[0]["start"] - LEAD_PAD_MS)
            e_ms = min(file_ms, words[-1]["end"] + TAIL_PAD_MS)
        else:
            s_ms, e_ms = speech_bounds_ms(path)
            s_ms, e_ms = max(0, s_ms - LEAD_PAD_MS), min(file_ms, e_ms + TAIL_PAD_MS)
        trim_audio(path, s_ms, e_ms)
        if words:
            words = [{**w, "start": w["start"] - s_ms, "end": w["end"] - s_ms} for w in words]
        else:
            words = estimate_word_timing(path, ln["text"])
        clip_ms = probe_ms(path)
        # Remotion'da playbackRate=speed ile çalınacak -> kompozisyon zamanına çevir
        comp_words = [{"text": w["text"], "start": round(w["start"] / speed), "end": round(w["end"] / speed)}
                      for w in words]
        dur = round(clip_ms / speed)
        # Boşluk, dosya sınırlarına değil DUYULAN konuşmaya göre ayarlanır: kırpma payları
        # (sessiz) bir sonraki replikle üst üste binebilir, böylece gerçek sessizlik = hedef boşluk.
        sp_start, sp_end = speech_bounds_ms(path)
        if prev_speech_end is None:
            start = 0
        else:
            gap = HANDOFF_GAP_MS if ln["speaker"] != lines[i - 1]["speaker"] else SAME_SPEAKER_GAP_MS
            start = max(timeline[-1]["startMs"], round(prev_speech_end + gap - sp_start / speed))
        timeline.append({
            "speaker": ln["speaker"], "text": ln["text"], "audio": f"audio/{path.name}",
            "startMs": start, "durationMs": dur, "words": comp_words,
        })
        prev_speech_end = start + sp_end / speed
        end_ms = max(end_ms, start + dur)
        log(f"Replik {i:02d} [{ln['speaker']}] dosya {file_ms} ms -> kırpılmış {clip_ms} ms -> x{speed} {dur} ms")
    return timeline, end_ms, used
