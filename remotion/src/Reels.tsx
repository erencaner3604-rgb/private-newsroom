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
export type ReelsProps = {
  title: string;
  fps: number;
  totalMs: number;
  lines: Line[];
  speakerNames: Record<"A" | "B", string>;
  broll: { enabled: boolean; startMs: number; endMs: number };
  /** Sesleri hafif hızlandırır (1.06-1.10): yapay zekâ seslerindeki yavaşlığı alır. */
  playbackRate: number;
};

const FONT = "ReelsFont";
const ACCENT = "#FFD60A";
const COLORS = { A: "#38BDF8", B: "#F472B6" } as const;

// ---------------------------------------------------------------------------
// Font: yerel woff2 dosyaları (ağ bağımlılığı yok)
// ---------------------------------------------------------------------------
const useLocalFont = () => {
  const [handle] = useState(() => delayRender("font"));
  useEffect(() => {
    const faces = [
      ["montserrat-latin-900-normal.woff2", "900", "U+0000-00FF,U+2000-206F"],
      ["montserrat-latin-ext-900-normal.woff2", "900", "U+0100-024F,U+1E00-1EFF"],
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

const isSpeakingNow = (line: Line, ms: number) =>
  ms >= line.startMs && ms <= line.startMs + line.durationMs;

/** Kelimeleri ekranda okunur parçalara böl (en fazla ~3-4 kelime / 20 karakter). */
const paginate = (words: Word[]) => {
  const pages: Word[][] = [];
  let cur: Word[] = [];
  let len = 0;
  words.forEach((w) => {
    const endsSentence = /[.!?…]$/.test(w.text);
    if (cur.length && (cur.length >= 4 || len + w.text.length > 20)) {
      pages.push(cur);
      cur = [];
      len = 0;
    }
    cur.push(w);
    len += w.text.length + 1;
    if (endsSentence) {
      pages.push(cur);
      cur = [];
      len = 0;
    }
  });
  if (cur.length) pages.push(cur);
  return pages;
};

// ---------------------------------------------------------------------------
// Karakter
// ---------------------------------------------------------------------------
const Character: React.FC<{
  side: "left" | "right";
  src: string;
  activeness: number; // 0 = dinliyor, 1 = konuşuyor
  talking: boolean;
  name: string;
  color: string;
}> = ({ side, src, activeness, talking, name, color }) => {
  const frame = useCurrentFrame();
  const scale = interpolate(activeness, [0, 1], [1, 1.06]);
  const brightness = interpolate(activeness, [0, 1], [0.5, 1]);
  // Konuşma hareketi: iki frekansın toplamı -> daha doğal yukarı-aşağı salınım
  const bob = talking
    ? Math.sin(frame * 0.55) * 7 + Math.sin(frame * 1.3 + 1) * 3
    : Math.sin(frame * 0.08) * 2; // dinleyen için çok hafif nefes
  const tilt = talking ? Math.sin(frame * 0.35) * 0.8 : 0;

  return (
    <div
      style={{
        position: "absolute",
        bottom: -30,
        [side]: side === "left" ? -60 : -10,
        height: 1000,
        width: 620,
        display: "flex",
        alignItems: "flex-end",
        justifyContent: "center",
        transform: `translateY(${bob}px) scale(${scale}) rotate(${tilt}deg)`,
        transformOrigin: "bottom center",
        filter: `brightness(${brightness}) saturate(${0.7 + 0.3 * activeness}) drop-shadow(0 20px 40px rgba(0,0,0,0.55))`,
        zIndex: activeness > 0.5 ? 3 : 2,
      }}
    >
      <Img src={staticFile(src)} style={{ height: "100%", objectFit: "contain" }} />
      <div
        style={{
          position: "absolute",
          bottom: 70,
          [side]: side === "left" ? 120 : 70,
          padding: "10px 26px",
          borderRadius: 999,
          background: color,
          color: "#0B1020",
          fontFamily: FONT,
          fontWeight: 800,
          fontSize: 30,
          opacity: interpolate(activeness, [0, 1], [0.35, 1]),
          boxShadow: "0 8px 24px rgba(0,0,0,0.35)",
        }}
      >
        {name}
      </div>
    </div>
  );
};

// ---------------------------------------------------------------------------
// Altyazı (kelime kelime renklenen)
// ---------------------------------------------------------------------------
const Subtitles: React.FC<{ line: Line; ms: number }> = ({ line, ms }) => {
  const local = ms - line.startMs;
  if (local < 0 || local > line.durationMs + 150) return null;
  const pages = paginate(line.words);
  let pageIdx = pages.findIndex((p) => local < p[p.length - 1].end);
  if (pageIdx === -1) pageIdx = pages.length - 1;
  const page = pages[pageIdx];
  const pageStart = page[0].start;
  const pop = interpolate(local - pageStart, [0, 120], [0.85, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <div
      style={{
        position: "absolute",
        top: 690,
        left: 50,
        right: 60,
        display: "flex",
        flexWrap: "wrap",
        justifyContent: "center",
        alignItems: "center",
        gap: "4px 30px",
        transform: `scale(${pop})`,
        zIndex: 10,
      }}
    >
      {page.map((w, i) => {
        const active = local >= w.start && local < w.end;
        const spoken = local >= w.end;
        const wordPop = active
          ? interpolate(local - w.start, [0, 90], [1.0, 1.06], {
              extrapolateRight: "clamp",
            })
          : 1;
        return (
          <span
            key={i}
            style={{
              fontFamily: FONT,
              fontWeight: 900,
              fontSize: 92,
              lineHeight: 1.12,
              letterSpacing: -1,
              color: active ? ACCENT : spoken ? "#FFFFFF" : "rgba(255,255,255,0.55)",
              WebkitTextStroke: "14px #000",
              paintOrder: "stroke fill",
              textShadow: "0 10px 30px rgba(0,0,0,0.6)",
              display: "inline-block",
              transform: `scale(${wordPop})`,
              transformOrigin: "center bottom",
            }}
          >
            {w.text.toLocaleUpperCase("tr-TR")}
          </span>
        );
      })}
    </div>
  );
};

// ---------------------------------------------------------------------------
// B-roll kartı
// ---------------------------------------------------------------------------
const BRoll: React.FC<{ startMs: number; endMs: number; ms: number }> = ({ startMs, endMs, ms }) => {
  const { fps } = useVideoConfig();
  const frame = useCurrentFrame();
  if (ms < startMs - 50 || ms > endMs + 400) return null;
  const startFrame = (startMs / 1000) * fps;
  const enter = spring({ frame: frame - startFrame, fps, config: { damping: 14, mass: 0.7 } });
  const exit = interpolate(ms, [endMs, endMs + 350], [1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const zoom = interpolate(ms, [startMs, endMs], [1.0, 1.06]);
  return (
    <div
      style={{
        position: "absolute",
        top: 110,
        left: 90,
        right: 90,
        height: 530,
        borderRadius: 36,
        overflow: "hidden",
        border: "6px solid rgba(255,255,255,0.9)",
        boxShadow: "0 30px 80px rgba(0,0,0,0.6)",
        transform: `scale(${interpolate(enter, [0, 1], [0.7, 1])}) translateY(${(1 - enter) * -60}px)`,
        opacity: Math.min(enter, exit),
        zIndex: 8,
      }}
    >
      <Img
        src={staticFile("broll.png")}
        style={{ width: "100%", height: "100%", objectFit: "cover", transform: `scale(${zoom})` }}
      />
    </div>
  );
};

// ---------------------------------------------------------------------------
// Ana kompozisyon
// ---------------------------------------------------------------------------
export const Reels: React.FC<ReelsProps> = ({ title, lines, speakerNames, broll, totalMs, playbackRate }) => {
  useLocalFont();
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const ms = (frame / fps) * 1000;

  const idx = currentLineIndex(lines, ms);
  const line = lines[idx];
  const prev = idx > 0 ? lines[idx - 1] : null;
  const lineStartFrame = (line.startMs / 1000) * fps;
  const sw =
    prev && prev.speaker !== line.speaker
      ? spring({ frame: frame - lineStartFrame, fps, config: { damping: 200 }, durationInFrames: 8 })
      : 1;
  const activeness = (s: "A" | "B") => (line.speaker === s ? sw : 1 - sw);
  const talking = isSpeakingNow(line, ms);

  const brollOn = broll.enabled && ms >= broll.startMs && ms <= broll.endMs + 350;
  const bgZoom = interpolate(frame, [0, (totalMs / 1000) * fps], [1.05, 1.15]);
  const titleOpacity = brollOn ? 0 : 1;

  return (
    <AbsoluteFill style={{ backgroundColor: "#0B1020" }}>
      {/* Arka plan stüdyo */}
      <AbsoluteFill style={{ transform: `scale(${bgZoom})` }}>
        <Img
          src={staticFile("studio.png")}
          style={{ width: "100%", height: "100%", objectFit: "cover", filter: "blur(2px) brightness(0.8)" }}
        />
      </AbsoluteFill>
      <AbsoluteFill
        style={{
          background:
            "linear-gradient(180deg, rgba(0,0,0,0.55) 0%, rgba(0,0,0,0) 25%, rgba(0,0,0,0) 60%, rgba(0,0,0,0.65) 100%)",
        }}
      />

      {/* Üst başlık */}
      <div
        style={{
          position: "absolute",
          top: 140,
          left: 70,
          right: 70,
          textAlign: "center",
          fontFamily: FONT,
          fontWeight: 900,
          fontSize: 54,
          lineHeight: 1.15,
          color: "#fff",
          padding: "26px 30px",
          borderRadius: 28,
          background: "rgba(11,16,32,0.72)",
          border: `3px solid ${ACCENT}`,
          opacity: titleOpacity,
          zIndex: 5,
        }}
      >
        {title}
      </div>

      {/* Karakterler */}
      <Character
        side="left"
        src="char_a.png"
        activeness={activeness("A")}
        talking={talking && line.speaker === "A"}
        name={speakerNames.A}
        color={COLORS.A}
      />
      <Character
        side="right"
        src="char_b.png"
        activeness={activeness("B")}
        talking={talking && line.speaker === "B"}
        name={speakerNames.B}
        color={COLORS.B}
      />

      {broll.enabled && <BRoll startMs={broll.startMs} endMs={broll.endMs} ms={ms} />}

      <Subtitles line={line} ms={ms} />

      {/* İlerleme çubuğu */}
      <div
        style={{
          position: "absolute",
          top: 0,
          left: 0,
          height: 10,
          width: `${Math.min(100, (ms / totalMs) * 100)}%`,
          background: ACCENT,
          zIndex: 20,
        }}
      />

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
