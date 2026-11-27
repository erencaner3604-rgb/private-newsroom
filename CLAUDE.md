# CLAUDE.md

## GÖRSEL ÜRETİM VE KURGU KURALI (LEONARDO AI + REMOTION)

1. **Karakter Kontrolü:** `assets/characters/` klasöründe karakter görselleri mevcutsa Leonardo AI'ı karakter üretmek için TEKRAR ÇAĞIRMA, mevcut görselleri kullan. Eğer klasör boşsa, Leonardo AI aracını çağırarak 3D stilize tarzda 2 farklı girişimci karakteri üret, arka planlarını Python `rembg` ile temizle ve klasöre kaydet.
2. **Konuya Özel B-Roll:** Her yeni video konusunda, senaryonun en vurucu anını temsil eden **yalnızca 1 adet** konsept görselini Leonardo AI ile üret (`assets/temp_broll.png`) ve videonun orta bölümünde (15-25. saniyeler arası) ekranda göster.
3. **Ses ve Kurgu:** Diyalogları ücretsiz `edge-tts` (tr-TR-AhmetNeural ve tr-TR-EmelNeural) ile üret, her cümlenin milisaniye süresini ölç ve Remotion ile aktif konuşmacıya zoom-in yaparak 1080x1920 `.mp4` çıktısı al.
