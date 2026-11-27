# CLAUDE.md

## GÖRSEL ÜRETİM VE KURGU KURALI (LEONARDO AI + REMOTION)

1. **Karakter Kontrolü:** `assets/characters/` klasöründe karakter görselleri mevcutsa Leonardo AI'ı karakter üretmek için TEKRAR ÇAĞIRMA, mevcut görselleri kullan. Eğer klasör boşsa, Leonardo AI aracını çağırarak 3D stilize tarzda 2 farklı girişimci karakteri üret, arka planlarını Python `rembg` ile temizle ve klasöre kaydet.
2. **Konuya Özel B-Roll:** Her yeni video konusunda, senaryonun en vurucu anını temsil eden **yalnızca 1 adet** konsept görselini Leonardo AI ile üret (`assets/temp_broll.png`) ve videonun orta bölümünde (15-25. saniyeler arası) ekranda göster.
3. **Ses ve Kurgu:** Diyalogları ElevenLabs `eleven_multilingual_v2` ile üret (Kaan = "Alp" sesi, stability 0.35 / similarity 0.75 / style 0.55; Elif = "Elif" sesi, stability 0.45 / similarity 0.75 / style 0.40 — ayarlar `ses.py` içinde sabit). Kredi/erişim sorunu olursa sistem durmadan tüm senaryoyu `edge-tts` (tr-TR-AhmetNeural / tr-TR-EmelNeural) ile yeniden seslendirir. Her repliğin milisaniye süresini ölç, baş/son sessizliği kırp, Remotion'da `playbackRate` 1.06-1.10 (varsayılan 1.08) ile çal, konuşmacı devrinde boşluk 0.15 sn olsun; aktif konuşmacıya zoom-in yaparak 1080x1920 `.mp4` çıktısı al.
4. **Senaryo Dili:** Kitabi/resmi Türkçe yasak; iki yakın girişimci arkadaşın günlük dili ("bak şimdi", "aslında olay şu", "aynen öyle", "ya düşünsene"). Nefes/tonlama için cümle içinde `...`, ` - ` ve vurgu için `!` stratejik kullanılır. Toplam senaryo 550-650 karakter.

## Reels hattı — nasıl çalışır

```bash
pip install -r requirements-video.txt
(cd remotion && npm install)
python3 uret.py "Konu başlığı"                      # LLM ile diyalog (GROQ_API_KEY veya GEMINI_API_KEY)
python3 uret.py "Konu" --script hazir.json          # hazır senaryo ile
```

- `uret.py`: sabit varlık kontrolü → `script.json` → `ses.py` (ElevenLabs → edge-tts yedeği, kelime zamanlı, sessizlik kırpılmış) → B-roll → Remotion render → `output/son_video.mp4`.
- Seslendirme için `ELEVENLABS_API_KEY` gerekir; yoksa ya da kota/yetki hatasında otomatik edge-tts kullanılır. Dışarıda üretilmiş sesler için: `--audio-dir klasor/` (line_00.mp3, line_01.mp3 ...).
- Hız: `--speed 1.08` (Remotion playbackRate). Motor seçimi: `--tts auto|elevenlabs|edge`.
- Leonardo REST çağrıları için `LEONARDO_API_KEY` gerekir; yoksa mevcut `assets/temp_broll.png` kullanılır ve uyarı basılır.
- Remotion şablonu: `remotion/src/Reels.tsx` (1080x1920, 30 fps; süre props'tan hesaplanır).
- Sabit varlıklar git'te tutulur: `assets/characters/char_a.png`, `char_b.png`, `assets/backgrounds/studio.png`.
