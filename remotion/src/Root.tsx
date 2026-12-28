import React from "react";
import { Composition } from "remotion";
import { Reels, ReelsProps, defaultScene } from "./Reels";

const defaultProps: ReelsProps = {
  fps: 30,
  totalMs: 6000,
  lines: [
    {
      speaker: "A",
      text: "Merhaba dünya, bu bir önizleme.",
      audio: "",
      startMs: 3200,
      durationMs: 2500,
      words: [
        { text: "Merhaba", start: 0, end: 500 },
        { text: "dünya,", start: 500, end: 1000 },
        { text: "bu", start: 1000, end: 1300 },
        { text: "bir", start: 1300, end: 1600 },
        { text: "önizleme.", start: 1600, end: 2500 },
      ],
    },
  ],
  scene: defaultScene,
  broll: { enabled: false, startMs: 0, endMs: 0 },
  playbackRate: 1.08,
  wideIntroMs: 3000,
};

export const RemotionRoot: React.FC = () => (
  <Composition
    id="Reels"
    component={Reels}
    width={1080}
    height={1920}
    fps={30}
    durationInFrames={180}
    defaultProps={defaultProps}
    calculateMetadata={({ props }) => ({
      fps: props.fps,
      durationInFrames: Math.max(1, Math.ceil((props.totalMs / 1000) * props.fps)),
    })}
  />
);
