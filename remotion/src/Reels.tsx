import React, { useEffect, useState } from "react";
import {
  AbsoluteFill,
  Audio,
  Img,
  Sequence,
  continueRender,
  delayRender,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

export type Word = { text: string; start: number; end: number };
export type Line = {
  speaker: "A" | "B";
  text: string;
  audio: string;
  startMs: number;
  durationMs: number;
  words: Word[];
};

/** Referans sahnede bir karakterin konumu (görsele göre 0-1 normalize). */
export type CharacterBox = {
  /** Karakterin yatay merkezi */
  cx: number;
  /** Karakterin dikey merkezi */
  cy: number;
  /** Karakterin (baştan koltuğa) yüksekliği, görsel yüksekliğine oranla */
  h: number;
};

export type SceneConfig = {
  image: string; // public/ altındaki dosya adı
  width: number; // piksel
  height: number; // piksel
  A: CharacterBox; // sol, gözlüklü
  B: CharacterBox; // sağ, gözlüksüz
  /** Yakın planda karakterin kaplayacağı kadraj yüksekliği oranı (kural: 0.65) */
  closeFill: number;
  /** Yakın planda karakter merkezinin kadrajdaki dikey konumu (0 = üst) */
  closeFocusY: number;
  /** Geniş açıda görselin dikey merkezi (0 = üst) */
  wideFocusY: number;
  /** Geniş açıda altyazı bloğunun dikey merkezi (kadraja oranla; sehpadaki eşyaların hemen üstü) */
  subtitleY: number;
  /** Yakın planda altyazının dikey merkezi (sehpa gövdesi hizası; masadaki eşyaları örtmez) */
  subtitleYClose?: number;
};

export type ReelsProps = {
  fps: number;
  totalMs: number;
  lines: Line[];
  scene: SceneConfig;
  broll: { enabled: boolean; startMs: number; endMs: number };
  /** Sesleri hafif hızlandırır (1.06-1.10): yapay zekâ seslerindeki yavaşlığı alır. */
  playbackRate: number;
  /** İlk kaç ms geniş açıda kalınacak (kural: 3000) */
  wideIntroMs: number;
};

const FONT = "ReelsFont";
const W = 1080;
const H = 1920;
const GOLDEN = "#FFC15E"; // gün batımı paletine uyan vurgu rengi

// ---------------------------------------------------------------------------
// Font: yerel woff2 dosyaları (ağ bağımlılığı yok)
// ---------------------------------------------------------------------------
const useLocalFont = () => {
  const [handle] = useState(() => delayRender("font"));
  useEffect(() => {
    const faces = [
      ["montserrat-latin-800-normal.woff2", "800", "U+0000-00FF,U+2000-206F"],
      ["montserrat-latin-ext-800-normal.woff2", "800", "U+0100-024F,U+1E00-1EFF"],
    ].map(
      ([file, weight, range]) =>
        new FontFace(FONT, `url(${staticFile(`fonts/${file}`)}) format("woff2")`, {
          weight,
          unicodeRange: range,
        }),
    );
    Promise.all(faces.map((f) => f.load()))
      .then((loaded) => loaded.forEach((f) => document.fonts.add(f)))
      .catch((e) => console.error("Font yüklenemedi", e))
      .finally(() => continueRender(handle));
  }, [handle]);
};

// ---------------------------------------------------------------------------
// Yardımcılar
// ---------------------------------------------------------------------------
const currentLineIndex = (lines: Line[], ms: number) => {
  let idx = 0;
  for (let i = 0; i < lines.length; i++) if (lines[i].startMs <= ms) idx = i;
  return idx;
};

/** Kelimeleri okunur parçalara böl (en fazla 5 kelime / ~26 karakter, cümle sonunda kes). */
const paginate = (words: Word[]) => {
  const pages: Word[][] = [];
  let cur: Word[] = [];
  let len = 0;
  words.forEach((w) => {
    if (cur.length && (cur.length >= 5 || len + w.text.length > 26)) {
      pages.push(cur);
      cur = [];
      len = 0;
    }
    cur.push(w);
    len += w.text.length + 1;
    if (/[.!?…]$/.test(w.text)) {
      pages.push(cur);
      cur = [];
      len = 0;
    }
  });
  if (cur.length) pages.push(cur);
  return pages;
};

// ---------------------------------------------------------------------------
// Kamera
// ---------------------------------------------------------------------------
type Shot = "wide" | "A" | "B";
/** Kamera durumu: görselin ölçeği + kadraj içinde hangi görsel noktası nereye gelecek */
type Cam = { s: number; fx: number; fy: number; sx: number; sy: number };

const shotCam = (shot: Shot, sc: SceneConfig): Cam => {
  if (shot === "wide") {
    // Tam kadraj: görselin tamamı görünür (contain)
    const s = Math.min(W / sc.width, H / sc.height);
    return { s, fx: 0.5, fy: 0.5, sx: W / 2, sy: sc.wideFocusY * H };
  }
  const c = sc[shot];
  // Karakter yüksekliği kadrajın closeFill oranını kaplasın
  const s = (sc.closeFill * H) / (c.h * sc.height);
  return { s, fx: c.cx, fy: c.cy, sx: W / 2, sy: sc.closeFocusY * H };
};

const shotSubY = (shot: Shot, sc: SceneConfig) =>
  shot === "wide" ? sc.subtitleY : sc.subtitleYClose ?? sc.subtitleY;

const lerpCam = (a: Cam, b: Cam, t: number): Cam => ({
  // Ölçek logaritmik aralıkta karışır: zoom hızı göze doğal gelir
  s: Math.exp(Math.log(a.s) + (Math.log(b.s) - Math.log(a.s)) * t),
  fx: a.fx + (b.fx - a.fx) * t,
  fy: a.fy + (b.fy - a.fy) * t,
  sx: a.sx + (b.sx - a.sx) * t,
  sy: a.sy + (b.sy - a.sy) * t,
});

/** Kamerayı görselin sol-üst köşesinin kadrajdaki konumuna çevir; mümkünse boş kenar bırakma. */
const camToRect = (c: Cam, sc: SceneConfig) => {
  const w = sc.width * c.s;
  const h = sc.height * c.s;
  let x = c.sx - c.fx * w;
  let y = c.sy - c.fy * h;
  if (w >= W) x = Math.min(0, Math.max(W - w, x));
  else x = (W - w) / 2;
  if (h >= H) y = Math.min(0, Math.max(H - h, y));
  return { x, y, w, h };
};

/** Kamera, konuşmacı değişiminden biraz önce (devir sessizliğinde) hareket etmeye başlar */
const CAMERA_LEAD_MS = 200;
/** Geçiş süresi: kısa repliklerde bile kamera konuşmacıya zamanında varır */
const CAMERA_MOVE_FRAMES = 15;

const buildShots = (lines: Line[], wideIntroMs: number) => {
  const shots: { at: number; shot: Shot }[] = [{ at: 0, shot: "wide" }];
  lines.forEach((l) => {
    const at = Math.max(l.startMs - CAMERA_LEAD_MS, wideIntroMs);
    const last = shots[shots.length - 1];
    if (last.shot !== l.speaker) {
      if (last.at === at) last.shot = l.speaker;
      else shots.push({ at, shot: l.speaker });
    }
  });
  return shots;
};

// ---------------------------------------------------------------------------
// Altyazı (alt-orta, sade, kelime kelime renklenen)
// ---------------------------------------------------------------------------
const Subtitles: React.FC<{ line: Line; ms: number; y: number }> = ({ line, ms, y }) => {
  const local = ms - line.startMs;
  if (local < 0 || local > line.durationMs + 150) return null;
  const pages = paginate(line.words);
  let pageIdx = pages.findIndex((p) => local < p[p.length - 1].end);
  if (pageIdx === -1) pageIdx = pages.length - 1;
  const page = pages[pageIdx];
  const appear = interpolate(local - page[0].start, [0, 140], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <div
      style={{
        position: "absolute",
        left: 70,
        right: 70,
        top: y * H,
        transform: `translateY(-50%) translateY(${(1 - appear) * 14}px)`,
        opacity: appear,
        display: "flex",
        flexWrap: "wrap",
        justifyContent: "center",
        gap: "2px 16px",
        zIndex: 10,
      }}
    >
      {page.map((w, i) => {
        const active = local >= w.start && local < w.end;
        const spoken = local >= w.end;
        return (
          <span
            key={i}
            style={{
              fontFamily: FONT,
              fontWeight: 800,
              fontSize: 68,
              lineHeight: 1.18,
              letterSpacing: -0.5,
              color: active ? GOLDEN : spoken ? "#FFFFFF" : "rgba(255,255,255,0.72)",
              textShadow: "0 2px 3px rgba(0,0,0,0.55), 0 6px 22px rgba(0,0,0,0.45)",
            }}
          >
            {w.text}
          </span>
        );
      })}
    </div>
  );
};

// ---------------------------------------------------------------------------
// B-roll: tam ekran ara plan (sahnenin üzerine kart bindirilmez)
// ---------------------------------------------------------------------------
const BRollCutaway: React.FC<{ startMs: number; endMs: number; ms: number }> = ({ startMs, endMs, ms }) => {
  if (ms < startMs || ms > endMs + 450) return null;
  const opacity = interpolate(ms, [startMs, startMs + 450, endMs, endMs + 450], [0, 1, 1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const zoom = interpolate(ms, [startMs, endMs + 450], [1.0, 1.08]);
  return (
    <AbsoluteFill style={{ opacity, zIndex: 5 }}>
      <Img
        src={staticFile("broll.png")}
        style={{ width: "100%", height: "100%", objectFit: "cover", transform: `scale(${zoom})` }}
      />
    </AbsoluteFill>
  );
};

// ---------------------------------------------------------------------------
// Ana kompozisyon
// ---------------------------------------------------------------------------
export const Reels: React.FC<ReelsProps> = ({ lines, scene, broll, totalMs, playbackRate, wideIntroMs }) => {
  useLocalFont();
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const ms = (frame / fps) * 1000;

  const idx = currentLineIndex(lines, ms);
  const line = lines[idx];

  // --- Kamera: aktif plan + önceki plandan spring geçiş
  const shots = buildShots(lines, wideIntroMs);
  let k = 0;
  for (let i = 0; i < shots.length; i++) if (shots[i].at <= ms) k = i;
  const cur = shots[k];
  const from = shotCam(k > 0 ? shots[k - 1].shot : cur.shot, scene);
  const to = shotCam(cur.shot, scene);
  const shotFrame = (cur.at / 1000) * fps;
  const p =
    k === 0
      ? 1
      : spring({ frame: frame - shotFrame, fps, config: { damping: 200 }, durationInFrames: CAMERA_MOVE_FRAMES });
  let cam = lerpCam(from, to, p);
  const fromShot = k > 0 ? shots[k - 1].shot : cur.shot;
  const subY = shotSubY(fromShot, scene) + (shotSubY(cur.shot, scene) - shotSubY(fromShot, scene)) * p;

  // Plan içinde çok yavaş itme: statik sahneye nefes verir
  const sinceShot = Math.max(0, ms - cur.at);
  cam = { ...cam, s: cam.s * (1 + Math.min(sinceShot / 1000, 8) * 0.0025) };

  // Head-bob: konuşan karakterin planındayken, kelime söylenirken daha belirgin mikro hareket
  const talking = cur.shot === line.speaker && ms >= line.startMs && ms <= line.startMs + line.durationMs;
  const local = ms - line.startMs;
  const inWord = line.words.some((w) => local >= w.start && local < w.end);
  const amp = talking ? (inWord ? 1 : 0.45) : 0;
  const bobY = amp * (Math.sin(frame * 0.52) * 5 + Math.sin(frame * 1.27 + 0.7) * 2.2);
  const bobX = amp * Math.sin(frame * 0.31 + 1.1) * 2.4;
  const bobRot = amp * Math.sin(frame * 0.23) * 0.18;

  const rect = camToRect(cam, scene);
  const brollOn = broll.enabled && ms >= broll.startMs && ms <= broll.endMs + 450;

  return (
    <AbsoluteFill style={{ backgroundColor: "#1a120c" }}>
      {/* Görsel kadrajı doldurmadığında (geniş açı) aynı sahnenin bulanık hâli kenarları doldurur */}
      <AbsoluteFill>
        <Img
          src={staticFile(scene.image)}
          style={{ width: "100%", height: "100%", objectFit: "cover", filter: "blur(38px) brightness(0.8)", transform: "scale(1.15)" }}
        />
      </AbsoluteFill>

      {/* Referans sahne: değiştirilmez, yalnız kamera hareket eder */}
      <div
        style={{
          position: "absolute",
          left: rect.x,
          top: rect.y,
          width: rect.w,
          height: rect.h,
          transform: `translate(${bobX}px, ${bobY}px) rotate(${bobRot}deg)`,
          transformOrigin: `${W / 2 - rect.x}px ${H / 2 - rect.y}px`,
        }}
      >
        <Img src={staticFile(scene.image)} style={{ width: "100%", height: "100%", display: "block" }} />
      </div>

      {broll.enabled && <BRollCutaway startMs={broll.startMs} endMs={broll.endMs} ms={ms} />}

      {/* B-roll sırasında altyazı görselin odak noktasının (laptop ekranı) üstüne çıkar */}
      <Subtitles line={line} ms={ms} y={brollOn ? 0.4 : subY} />

      {/* Ses */}
      {lines.map((l, i) =>
        l.audio ? (
          <Sequence
            key={i}
            from={Math.round((l.startMs / 1000) * fps)}
            durationInFrames={Math.ceil((l.durationMs / 1000) * fps) + 2}
            layout="none"
          >
            <Audio src={staticFile(l.audio)} playbackRate={playbackRate} />
          </Sequence>
        ) : null,
      )}
    </AbsoluteFill>
  );
};

export const defaultScene: SceneConfig = {
  image: "scene.webp",
  width: 1920,
  height: 1080,
  A: { cx: 0.27, cy: 0.52, h: 0.62 },
  B: { cx: 0.73, cy: 0.52, h: 0.62 },
  closeFill: 0.65,
  closeFocusY: 0.42,
  wideFocusY: 0.42,
  subtitleY: 0.72,
};
