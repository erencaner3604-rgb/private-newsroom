# CLAUDE.md

## GÖRSEL ÜRETİM VE KURGU KURALI (LEONARDO AI + REMOTION)

1. **Karakter Kontrolü:** `assets/characters/` klasöründe karakter görselleri mevcutsa Leonardo AI'ı karakter üretmek için TEKRAR ÇAĞIRMA, mevcut görselleri kullan. Eğer klasör boşsa, Leonardo AI aracını çağırarak 3D stilize tarzda 2 farklı girişimci karakteri üret, arka planlarını Python `rembg` ile temizle ve klasöre kaydet.
2. **Konuya Özel B-Roll:** Her yeni video konusunda, senaryonun en vurucu anını temsil eden **yalnızca 1 adet** konsept görselini Leonardo AI ile üret (`assets/temp_broll.png`) ve videonun orta bölümünde (15-25. saniyeler arası) ekranda göster.
3. **Ses ve Kurgu:** Diyalogları ücretsiz `edge-tts` (tr-TR-AhmetNeural ve tr-TR-EmelNeural) ile üret, her cümlenin milisaniye süresini ölç ve Remotion ile aktif konuşmacıya zoom-in yaparak 1080x1920 `.mp4` çıktısı al.

## Reels hattı — nasıl çalışır

```bash
pip install -r requirements-video.txt
(cd remotion && npm install)
python3 uret.py "Konu başlığı"                      # LLM ile diyalog (GROQ_API_KEY veya GEMINI_API_KEY)
python3 uret.py "Konu" --script hazir.json          # hazır senaryo ile
```

- `uret.py`: sabit varlık kontrolü → `script.json` → edge-tts (kelime zamanlamalı, sessizlik kırpılmış) → B-roll → Remotion render → `output/son_video.mp4`.
- Leonardo REST çağrıları için `LEONARDO_API_KEY` gerekir; yoksa mevcut `assets/temp_broll.png` kullanılır ve uyarı basılır.
- Remotion şablonu: `remotion/src/Reels.tsx` (1080x1920, 30 fps; süre props'tan hesaplanır).
- Sabit varlıklar git'te tutulur: `assets/characters/char_a.png`, `char_b.png`, `assets/backgrounds/studio.png`.
