// Firebase Hosting'e yalnızca sitenin kendisi yüklensin diye _site/ klasörünü hazırlar.
// firebase.json'daki "predeploy" adımı bunu çağırır. Komut ayrı dosyada duruyor, çünkü
// Firebase CLI predeploy komutlarını cross-env üzerinden çalıştırır ve komut satırındaki
// "=" işaretlerini ortam değişkeni sanıp komutu bozar.
// Siteye yeni bir dosya eklenecekse FILES listesine eklenmelidir.
const fs = require("fs");
const path = require("path");

const root = path.join(__dirname, "..");
const out = path.join(root, "_site");
const FILES = ["index.html"];

fs.rmSync(out, { recursive: true, force: true });
fs.mkdirSync(out);
for (const f of FILES) {
  fs.copyFileSync(path.join(root, f), path.join(out, f));
}
console.log(`_site hazır: ${FILES.join(", ")}`);
