import React from "react";
import {
  AbsoluteFill,
  Composition,
  Img,
  Video,
  interpolate,
  registerRoot,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

const fontStack = "Inter, -apple-system, BlinkMacSystemFont, 'PingFang SC', 'Microsoft YaHei', sans-serif";

function sourceUrl(source) {
  const raw = String(source?.path || source?.url || "").trim();
  if (!raw) return "";
  if (source?.static_file) return staticFile(raw.replace(/^\/+/, ""));
  if (/^(https?:|file:|data:|blob:)/i.test(raw)) return raw;
  return `file://${raw}`;
}

function isImage(src) {
  return /\.(png|jpe?g|webp|bmp|gif)$/i.test(src.split("?")[0] || "");
}

function fitObject(fitMode) {
  if (["contain", "contain_blur", "cinematic_contain"].includes(String(fitMode || ""))) {
    return "contain";
  }
  return "cover";
}

function lookFilter(look) {
  if (look === "source_contrast") return "contrast(1.08) saturate(0.98) brightness(1.01)";
  if (look === "cinematic_soft") return "contrast(1.03) saturate(0.98) brightness(0.99)";
  if (look === "news_clean") return "contrast(1.04) saturate(1.05) brightness(1.01)";
  return "none";
}

function cameraTransform(frame, fps, spec) {
  const durationFrames = Math.max(1, Math.round((spec.duration || 3) * fps));
  const p = Math.min(1, frame / durationFrames);
  const motion = String(spec.camera_motion || "none");
  if (motion === "slow_push") {
    const scale = interpolate(p, [0, 1], [1.0, 1.045]);
    return `scale(${scale})`;
  }
  if (motion === "slow_pull") {
    const scale = interpolate(p, [0, 1], [1.045, 1.0]);
    return `scale(${scale})`;
  }
  if (motion === "drift_left") {
    return `scale(1.035) translateX(${interpolate(p, [0, 1], [16, -16])}px)`;
  }
  if (motion === "drift_right") {
    return `scale(1.035) translateX(${interpolate(p, [0, 1], [-16, 16])}px)`;
  }
  if (motion === "handheld_soft") {
    return `scale(1.025) translate(${Math.sin(frame / 13) * 4}px, ${Math.cos(frame / 17) * 3}px)`;
  }
  return "none";
}

function MediaLayer({src, spec, blurred = false}) {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const common = {
    width: "100%",
    height: "100%",
    objectFit: blurred ? "cover" : fitObject(spec.fit_mode),
    filter: blurred ? "blur(28px) saturate(0.72) brightness(0.55)" : lookFilter(spec.look),
    transform: blurred ? "scale(1.08)" : cameraTransform(frame, fps, spec),
  };
  if (!src) {
    return <AbsoluteFill style={{backgroundColor: "#03070B"}} />;
  }
  if (isImage(src)) {
    return <Img src={src} style={common} />;
  }
  return <Video src={src} muted style={common} />;
}

function AccentLayer({spec}) {
  const frame = useCurrentFrame();
  const {fps, width, height} = useVideoConfig();
  const durationFrames = Math.max(1, Math.round((spec.duration || 3) * fps));
  const p = Math.min(1, frame / durationFrames);
  const focus = spec.focus_rect || {};
  const x = (focus.x ?? 0.04) * width;
  const y = (focus.y ?? 0.05) * height;
  const w = (focus.w ?? 0.92) * width;
  const h = (focus.h ?? 0.78) * height;
  const hasCallouts = Array.isArray(spec.callouts) && spec.callouts.length > 0;
  if (!hasCallouts && !["source_zoom", "callout_overlay"].includes(String(spec.component || ""))) {
    return null;
  }
  const reveal = interpolate(p, [0.1, 0.36], [0, 1], {extrapolateLeft: "clamp", extrapolateRight: "clamp"});
  return (
    <AbsoluteFill>
      <div style={{
        position: "absolute",
        left: x,
        top: y,
        width: w,
        height: h,
        border: "2px solid rgba(110, 231, 216, 0.20)",
        borderRadius: 16,
      }} />
      <div style={{
        position: "absolute",
        left: x + 18,
        top: y + 18,
        width: Math.max(120, Math.min(w - 36, 360)) * reveal,
        height: 5,
        backgroundColor: "rgba(255, 214, 10, 0.75)",
        borderRadius: 8,
      }} />
      {spec.component === "source_zoom" ? (
        <div style={{
          position: "absolute",
          left: x + 24,
          top: y + h - 40,
          width: Math.max(120, Math.min(w - 48, 280)) * reveal,
          height: 4,
          backgroundColor: "rgba(110, 231, 216, 0.7)",
          borderRadius: 8,
        }} />
      ) : null}
    </AbsoluteFill>
  );
}

function PipiMotion({spec}) {
  const src = sourceUrl(spec.source_asset || {});
  const contain = ["contain", "contain_blur", "cinematic_contain"].includes(String(spec.fit_mode || ""));
  return (
    <AbsoluteFill style={{backgroundColor: "#03070B", fontFamily: fontStack, overflow: "hidden"}}>
      {contain ? <MediaLayer src={src} spec={spec} blurred /> : null}
      <AbsoluteFill style={{padding: contain ? "7% 5%" : 0}}>
        <MediaLayer src={src} spec={spec} />
      </AbsoluteFill>
      <AccentLayer spec={spec} />
    </AbsoluteFill>
  );
}

function Root() {
  const defaultSpec = {
    visual_spec: "pipi.motion.v1",
    component: "asset_focus",
    preset: "slow_push",
    source_asset: {},
    duration: 3,
    fit_mode: "contain_blur",
    look: "news_clean",
    camera_motion: "slow_push",
    focus_rect: {x: 0.04, y: 0.05, w: 0.92, h: 0.78},
    callouts: [],
  };
  return (
    <Composition
      id="PipiMotion"
      component={PipiMotion}
      durationInFrames={90}
      fps={30}
      width={1080}
      height={1920}
      defaultProps={{spec: defaultSpec}}
    />
  );
}

registerRoot(Root);
