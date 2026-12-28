# CLAUDE.md

## 0. REFERANS GÖRSEL KİLİDİ (ZERO DRIFT) — EN ÜST ÖNCELİK

Projedeki tüm görsel stil, karakter tasarımı ve mekân atmosferi referans görsele **%100 sadık** kalır.
Referans: `assets/reference/can_ve_mert.webp` (kaynak: kullanıcının `Studio\characters\can` klasörü).
Yorum katmak, karakter kıyafetlerini veya mekânı değiştirmek **KESİNLİKLE YASAKTIR**. Bu bölüm aşağıdaki
tüm kurallarla çelişirse bu bölüm geçerlidir.

- **Karakter A (sol, gözlüklü):** 3D stilize animasyon tarzı, koyu saçlı, ince siyah çerçeveli gözlüklü,
  siyah tişört üzerine siyah blazer ceket, siyah pantolon/ayakkabı giyen genç girişimci.
- **Karakter B (sağ, gözlüksüz):** Aynı 3D animasyon tarzı, koyu saçlı, gözlüksüz, siyah tişört üzerine
  siyah blazer ceket, siyah pantolon/ayakkabı giyen genç girişimci.
- **Mekân ve ışık:** Taba rengi deri tekli koltuklar; ortada ahşap yuvarlak sehpa (üzerinde kupalar,
  kitaplar ve laptop); arkada cam bölmeli modern startup ofisi; sol duvarda çerçeveli posterler; sağda LED
  aydınlatmalı ahşap kitaplık; sol pencereden vuran sıcak gün batımı (golden hour) ışığı.

### Görsel üretim
- Referans görsel doğrudan kullanılabilecek netlikteyse Leonardo AI ile **sıfırdan karakter üretilmez**;
  görsel ana sahne olarak kullanılır. Leonardo yalnızca karakterlerin mimik/el hareketi varyasyonları için,
  `can_ve_mert.webp` doğrudan Image/Character Reference olarak verilerek çağrılabilir.
- Eski ayrı karakter PNG'leri (`assets/characters/char_a.png`, `char_b.png`) ve `assets/backgrounds/studio.png`
  referans görsel varken **kullanılmaz**.
- Konuya özel tek B-roll görseli de birebir aynı 3D Pixar-vari render kalitesinde ve sıcak gün batımı ışık
  paletinde üretilir (mümkünse referans görsel Image Reference olarak verilir). Gerçek fotoğraf veya farklı
  çizim tarzı **kullanılmaz**.

### Kamera ve kurgu (Remotion)
- Arka plan sabittir; dinamizm yalnızca **kamera hareketiyle** verilir.
- İlk 3 saniye: referans görselin tam kadrajı (iki karakterin karşılıklı oturduğu geniş açı).
- Karakter A konuşurken: kamera yumuşak spring geçişle sol koltuktaki gözlüklü karaktere zoom-in yapar
  (karakter kadrajın **%65**'ini kaplar) ve konuşma ritmine uygun hafif mikro hareket (head-bob) uygular.
- Karakter B konuşurken: kamera sağ koltuktaki gözlüksüz karaktere kayıp yakınlaşır (aynı kurallar).
- Sehpanın üzerindeki öğeleri ve sıcak ışık atmosferini bozacak **hiçbir grafik katmanı eklenmez**
  (başlık kutusu, isim etiketi, ilerleme çubuğu, karartma yok).
- Altyazılar ekranın **alt-orta** bölgesinde (sehpanın hemen üzerinde), okunaklı, temiz ve modern
  tipografiyle akar.
- Kadraj kalibrasyonu (karakter konumları, altyazı yüksekliği) `assets/reference/scene.json` dosyasındadır;
  referans görsel değişmedikçe değiştirilmez.
- Yakın planlar ~4x büyütme gerektirdiği için render `assets/reference/can_ve_mert_2x.webp` kopyasından yapılır
  (Leonardo Aurora Upscaler Precise, tasarım birebir aynı; orijinalle ortalama piksel farkı 3.6/255).
  Ana referans her zaman `can_ve_mert.webp`'dir.
- Altyazı Instagram Reels arayüzünün kapladığı alt ~%20'lik alana konmaz: geniş açıda sehpadaki eşyaların
  hemen üstünde, yakın planlarda sehpa gövdesi hizasında durur ve kamera geçişiyle birlikte kayar.

## 1. B-ROLL
Her yeni video konusunda, senaryonun en vurucu anını temsil eden **yalnızca 1 adet** konsept görseli
Leonardo AI ile üretilir (`assets/temp_broll.png`) ve videonun orta bölümünde (15-25. saniyeler arası)
ekranda gösterilir. Referans sahnenin üzerine kart olarak bindirilmez; tam ekran ara plan (cutaway) olarak
yumuşak geçişle girer ve çıkar.

## 2. SES VE KURGU
Diyalogları ElevenLabs `eleven_multilingual_v2` ile üret (ses kimlikleri ve ayarlar `ses.py` içinde sabit;
A = "Alp" sesi, stability 0.35 / similarity 0.75 / style 0.55; B = "Bahadır" sesi, stability 0.45 /
similarity 0.75 / style 0.40). Her replik aynı algılanan ses seviyesine (-16 LUFS) eşitlenir. Kredi/erişim sorunu olursa sistem durmadan tüm senaryoyu `edge-tts` ile yeniden seslendirir.
Her repliğin milisaniye süresini ölç, baş/son sessizliği kırp, Remotion'da `playbackRate` 1.06-1.10
(varsayılan 1.08) ile çal, konuşmacı devrinde duyulan boşluk 0.15 sn olsun; 1080x1920 `.mp4` çıktısı al.

## 3. SENARYO DİLİ
Kitabi/resmi Türkçe yasak; iki yakın girişimci arkadaşın günlük dili ("bak şimdi", "aslında olay şu",
"aynen öyle", "ya düşünsene"). Nefes/tonlama için cümle içinde `...`, ` - ` ve vurgu için `!` stratejik
kullanılır. Toplam senaryo 550-650 karakter.

## Reels hattı — nasıl çalışır

```bash
pip install -r requirements-video.txt
(cd remotion && npm install)
python3 uret.py "Konu başlığı"                      # LLM ile diyalog (GROQ_API_KEY veya GEMINI_API_KEY)
python3 uret.py "Konu" --script hazir.json          # hazır senaryo ile
```

- `uret.py`: referans sahne kontrolü → `script.json` → `ses.py` (ElevenLabs → edge-tts yedeği, kelime
  zamanlı, sessizlik kırpılmış) → B-roll → Remotion render → `output/son_video.mp4`.
- `assets/reference/can_ve_mert.webp` yoksa `uret.py` durur ve görselin eklenmesini ister (eski karakter
  setine sessizce geri dönmez).
- Seslendirme için `ELEVENLABS_API_KEY` gerekir; yoksa ya da kota/yetki hatasında otomatik edge-tts
  kullanılır. Dışarıda üretilmiş sesler için: `--audio-dir klasor/` (line_00.mp3, line_01.mp3 ...).
- Hız: `--speed 1.08` (Remotion playbackRate). Motor seçimi: `--tts auto|elevenlabs|edge`.
- Leonardo REST çağrıları için `LEONARDO_API_KEY` gerekir; yoksa mevcut `assets/temp_broll.png`
  kullanılır ve uyarı basılır.
- Remotion şablonu: `remotion/src/Reels.tsx` (1080x1920, 30 fps; süre props'tan hesaplanır).

## Site yayını (Firebase Hosting)
- Site `https://sifirdan-olcege.web.app` adresinde, Firebase projesi `sifirdanolcege-77e78` içindeki `sifirdan-olcege` sitesinden yayınlanır.
- Haber veritabanı (Firestore) ayrı projededir: `news-c0d54`. `firestore.rules` o projeye aittir; kuralları yüklerken `--project news-c0d54` verilmelidir.
- `main`'e `index.html` (veya hosting ayarları) push edilince `.github/workflows/firebase_hosting.yml` otomatik yayınlar;
  `FIREBASE_HOSTING_SA` secret'ı gerekir (Firebase Hosting Admin + API Keys Viewer rollü servis hesabı).
- Yalnızca `index.html` yayınlanır: `firebase.json` predeploy adımı `scripts/build_site.js`'i çalıştırır, o da `_site/`'a
  kopyalar. Siteye yeni bir dosya eklenecekse o script'teki `FILES` listesine eklenmelidir; repo kökü olduğu gibi yayınlanmaz.
- Predeploy komutuna `=` ya da tırnak içeren satır içi kod yazma: Firebase CLI komutu cross-env ile çalıştırır ve bozar
  (komut hata vermeden hiçbir şey yapmaz). Mantığı script dosyasına koy.
- Telegram linkleri `scraper.py` içindeki `SITE_URL` ayarından gelir.
