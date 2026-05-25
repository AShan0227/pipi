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

function assetUrl(layer) {
  const raw = String(layer?.path || layer?.local_path || layer?.url || "").trim();
  if (!raw) return "";
  if (layer?.static_file) return staticFile(raw.replace(/^\/+/, ""));
  if (/^(https?:|file:|data:|blob:)/i.test(raw)) return raw;
  return `file://${raw}`;
}

function isImage(src) {
  return /\.(png|jpe?g|webp|bmp|gif|svg)$/i.test(src.split("?")[0] || "");
}

function asText(value, fallback = "") {
  return typeof value === "string" && value.trim() ? value.trim() : fallback;
}

function layerText(layer, fallback = "") {
  return asText(layer?.text, asText(layer?.asset_id, asText(layer?.id, fallback))).slice(0, 16);
}

function initialText(value) {
  const clean = String(value || "").replace(/[^A-Za-z0-9\u4e00-\u9fff]/g, "").trim();
  if (!clean) return "AI";
  if (/^[A-Za-z]/.test(clean)) return clean.slice(0, 2).toUpperCase();
  return clean.slice(0, 1);
}

function sourceTitle(spec) {
  return asText(spec?.source_asset?.title, asText(spec?.source_asset?.asset_id, "PIPI")).slice(0, 36);
}

function clamp01(value, fallback = 0) {
  const n = Number(value);
  if (!Number.isFinite(n)) return fallback;
  return Math.max(0, Math.min(1, n));
}

function focusBox(spec, width, height) {
  const raw = spec?.focus_rect || {};
  const w = Math.max(width * 0.10, clamp01(raw.w, 0.84) * width);
  const h = Math.max(height * 0.06, clamp01(raw.h, 0.32) * height);
  const x = Math.min(clamp01(raw.x, 0.08) * width, width - w - 4);
  const y = Math.min(clamp01(raw.y, 0.08) * height, height - h - 4);
  return {x, y, w, h};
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

function sourceOverlayMode(spec) {
  return ["overlay", "overlay_source", "source_overlay"].includes(String(spec.render_mode || spec.layer_mode || "").trim());
}

function cameraTransform(frame, fps, spec) {
  // PIPI 的动画应该作为上层图层叠到证据素材上，不能移动底层真实素材。
  // 旧的 slow_push/drift 会让截图和视频产生“莫名抖动”的观感。
  return "none";
}

function MediaLayer({src, spec, blurred = false, stable = false}) {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const common = {
    width: "100%",
    height: "100%",
    objectFit: stable ? "contain" : (blurred ? "cover" : fitObject(spec.fit_mode)),
    filter: stable ? "none" : (blurred ? "none" : lookFilter(spec.look)),
    transform: stable ? "none" : (blurred ? "none" : cameraTransform(frame, fps, spec)),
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
  // Source footage should stay clean. The old HUD-style corner brackets,
  // scan lines, and label pills made evidence look synthetic, so production
  // now keeps this layer silent until a higher-quality template is selected.
  return null;
}

function BrandIconLayer({layer, index, width, height}) {
  const text = layerText(layer, `AI${index + 1}`);
  const src = assetUrl(layer);
  const scale = Number(layer?.scale ?? 1);
  const card = Math.min(230, width * 0.18) * scale;
  const left = Number(layer?.x ?? 0.5) * width - card / 2;
  const top = Number(layer?.y ?? 0.5) * height - card / 2;
  return (
    <div style={{
      position: "absolute",
      left,
      top,
      width: card,
      height: card + 52,
      zIndex: Number(layer?.z ?? 2),
      textAlign: "center",
      color: "#FFFFFF",
    }}>
      <div style={{
        width: card,
        height: card,
        borderRadius: 34,
        backgroundColor: "#FFFFFF",
        boxShadow: "0 0 24px rgba(118,244,230,0.48)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        overflow: "hidden",
      }}>
        {src && isImage(src) ? (
          <Img src={src} style={{width: card * 0.78, height: card * 0.78, objectFit: "contain"}} />
        ) : (
          <div style={{color: "#2F5BFF", fontWeight: 900, fontSize: Math.min(86, card * 0.40), letterSpacing: 0}}>
            {initialText(text)}
          </div>
        )}
      </div>
      <div style={{
        marginTop: 12,
        width: card * 1.35,
        marginLeft: -card * 0.175,
        fontWeight: 900,
        fontSize: Math.min(30, width / 34),
        lineHeight: 1.05,
        textShadow: "0 0 12px rgba(110,231,216,0.72)",
      }}>
        {text}
      </div>
    </div>
  );
}

function SpeechBubbleLayer({layer, width, height}) {
  const text = layerText(layer, "重点");
  const scale = Number(layer?.scale ?? 1);
  const bw = Math.min(width * 0.56, 470) * scale;
  const bh = Math.min(height * 0.070, 116) * scale;
  return (
    <div style={{
      position: "absolute",
      left: Number(layer?.x ?? 0.5) * width - bw / 2,
      top: Number(layer?.y ?? 0.5) * height - bh / 2,
      width: bw,
      height: bh,
      zIndex: Number(layer?.z ?? 3),
      borderRadius: 20,
      backgroundColor: "rgba(255,255,255,0.98)",
      border: "3px solid #D1D5DB",
      boxShadow: "0 10px 24px rgba(0,0,0,0.28)",
      display: "flex",
      alignItems: "center",
      justifyContent: "center",
      color: "#333333",
      fontWeight: 900,
      fontSize: Math.min(40, width / 25),
      lineHeight: 1,
    }}>
      {text}
    </div>
  );
}

function MetricLayer({layer, width, height}) {
  const text = layerText(layer, "VS");
  const scale = Number(layer?.scale ?? 1);
  const bw = Math.min(width * 0.34, 320) * scale;
  const bh = 86 * scale;
  return (
    <div style={{
      position: "absolute",
      left: Number(layer?.x ?? 0.5) * width - bw / 2,
      top: Number(layer?.y ?? 0.5) * height - bh / 2,
      width: bw,
      height: bh,
      zIndex: Number(layer?.z ?? 4),
      borderRadius: 18,
      border: "4px solid #FFD60A",
      backgroundColor: "rgba(10,16,32,0.94)",
      boxShadow: "0 0 18px rgba(255,214,10,0.46)",
      color: "#FFD60A",
      display: "flex",
      alignItems: "center",
      justifyContent: "center",
      fontWeight: 900,
      fontSize: Math.min(64, width / 17),
      lineHeight: 1,
    }}>
      {text}
    </div>
  );
}

function HeadlineLayer({layer, width, height}) {
  const text = layerText(layer, "重点");
  return (
    <div style={{
      position: "absolute",
      left: width * 0.09,
      top: Number(layer?.y ?? 0.5) * height - 60,
      width: width * 0.82,
      zIndex: Number(layer?.z ?? 4),
      color: "#FFFFFF",
      fontWeight: 900,
      fontSize: Math.min(84, width / 11),
      lineHeight: 1.05,
      textAlign: "center",
      textShadow: "0 0 16px rgba(110,231,216,0.7)",
    }}>
      {text}
    </div>
  );
}

function FrontierLayers({spec}) {
  const frame = useCurrentFrame();
  const {width, height, fps} = useVideoConfig();
  const durationFrames = Math.max(1, Math.round((spec.duration || 3) * fps));
  const progress = Math.min(1, frame / durationFrames);
  const box = focusBox(spec, width, height);
  const dash = Math.max(1, (box.w + box.h) * 2);
  const accent = asText(spec?.accent, "#76F4E6") || "#76F4E6";
  const warm = "#FFD60A";
  const glow = 0.50 + Math.sin(frame * 0.16) * 0.16;
  return (
    <AbsoluteFill style={{pointerEvents: "none"}}>
      <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`}>
        <defs>
          <filter id="sourceBoundGlow" x="-60%" y="-60%" width="220%" height="220%">
            <feGaussianBlur stdDeviation="8" result="b" />
            <feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge>
          </filter>
        </defs>
        <rect
          x={box.x}
          y={box.y}
          width={box.w}
          height={box.h}
          rx={Math.min(22, box.h * 0.18)}
          fill="rgba(118,244,230,0.025)"
          stroke={accent}
          strokeWidth={4}
          strokeDasharray={dash}
          strokeDashoffset={dash * (1 - progress)}
          opacity={0.58 + glow * 0.18}
          filter="url(#sourceBoundGlow)"
        />
        <path
          d={`M ${box.x + box.w * 0.10} ${box.y + box.h + 20} C ${box.x + box.w * 0.34} ${box.y + box.h + 52}, ${box.x + box.w * 0.66} ${box.y + box.h + 52}, ${box.x + box.w * 0.90} ${box.y + box.h + 20}`}
          stroke={warm}
          strokeWidth={5}
          strokeLinecap="round"
          fill="none"
          opacity={0.34 * progress}
          filter="url(#sourceBoundGlow)"
        />
        {[0, 1, 2].map((index) => {
          const local = Math.min(1, Math.max(0, progress * 1.35 - index * 0.18));
          const y = box.y + box.h * (0.22 + index * 0.25);
          return (
            <line
              key={index}
              x1={box.x + box.w * 0.08}
              y1={y}
              x2={box.x + box.w * (0.08 + 0.68 * local)}
              y2={y}
              stroke={index === 1 ? warm : accent}
              strokeWidth={3}
              strokeLinecap="round"
              opacity={0.13 + 0.20 * local}
            />
          );
        })}
      </svg>
    </AbsoluteFill>
  );
}

function phase(frame, start, duration) {
  return Math.max(0, Math.min(1, (frame - start) / Math.max(1, duration)));
}

function lerp(from, to, p) {
  return from + (to - from) * p;
}

function layerTexts(spec, type, fallback = []) {
  const layers = Array.isArray(spec?.asset_layers) ? spec.asset_layers : [];
  const out = layers
    .filter((layer) => String(layer?.type || "") === type)
    .map((layer) => type === "formula" ? asText(layer?.text, "") : layerText(layer, ""))
    .filter(Boolean);
  return out.length ? out : fallback;
}

function VibeExplainerScene({spec}) {
  const frame = useCurrentFrame();
  const {width, height, fps} = useVideoConfig();
  const totalFrames = Math.max(1, Math.round((spec.duration || 4) * fps));
  const p = Math.min(1, frame / totalFrames);
  const headline = layerTexts(spec, "headline", [sourceTitle(spec) || "科普动画"])[0];
  const nodes = layerTexts(spec, "node", ["脚本", "对象", "时间轴", "渲染"]).slice(0, 5);
  const keywords = layerTexts(spec, "keyword", ["结构化", "可调参", "本地渲染"]).slice(0, 3);
  const formula = layerTexts(spec, "formula", ["Prompt -> Code -> Scene -> Video"])[0];
  const accent = asText(spec?.accent, "#E83B46") || "#E83B46";
  const ink = "#111111";
  const paper = "#F4F0E8";
  const cyan = "#13B5B1";
  const yellow = "#FFD166";
  const stageIn = phase(frame, 0, fps * 0.35);
  const titleIn = phase(frame, fps * 0.12, fps * 0.55);
  const flowIn = phase(frame, fps * 0.75, fps * 1.15);
  const timelineIn = phase(frame, fps * 1.5, fps * 0.7);
  const sweepX = lerp(-width * 0.35, width * 1.2, p);
  const nodeY = height * 0.49;
  const nodeGap = width * 0.15;
  const firstNodeX = width * 0.18;
  const nodeRadius = Math.min(58, width * 0.052);
  return (
    <AbsoluteFill style={{backgroundColor: paper, color: ink, fontFamily: fontStack, overflow: "hidden"}}>
      <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} style={{position: "absolute", inset: 0}}>
        <defs>
          <pattern id="paperGrid" width="44" height="44" patternUnits="userSpaceOnUse">
            <path d="M 44 0 L 0 0 0 44" fill="none" stroke="rgba(17,17,17,0.065)" strokeWidth="1" />
          </pattern>
          <filter id="softShadow" x="-30%" y="-30%" width="160%" height="160%">
            <feDropShadow dx="0" dy="18" stdDeviation="18" floodColor="rgba(0,0,0,0.23)" />
          </filter>
        </defs>
        <rect width={width} height={height} fill="url(#paperGrid)" />
        <rect x={0} y={0} width={width} height={height * 0.135} fill={ink} />
        <rect x={width * 0.075} y={height * 0.116} width={width * 0.85 * stageIn} height={8} fill={accent} />
        <circle cx={width * 0.12} cy={height * 0.08} r={13} fill={accent} />
        <circle cx={width * 0.17} cy={height * 0.08} r={13} fill={yellow} />
        <circle cx={width * 0.22} cy={height * 0.08} r={13} fill={cyan} />
        <path
          d={`M ${firstNodeX} ${nodeY} C ${width * 0.34} ${height * 0.38}, ${width * 0.52} ${height * 0.62}, ${width * 0.82} ${nodeY}`}
          fill="none"
          stroke={ink}
          strokeWidth={9}
          strokeLinecap="round"
          strokeDasharray={width * 1.2}
          strokeDashoffset={width * 1.2 * (1 - flowIn)}
          opacity={0.88}
        />
        <path
          d={`M ${firstNodeX} ${nodeY + height * 0.105} L ${width * 0.82} ${nodeY + height * 0.105}`}
          fill="none"
          stroke={accent}
          strokeWidth={5}
          strokeLinecap="round"
          strokeDasharray="18 18"
          strokeDashoffset={-frame * 2.2}
          opacity={0.8}
        />
      </svg>

      <div style={{
        position: "absolute",
        left: width * 0.075,
        top: height * 0.047,
        color: "#FFFFFF",
        fontSize: Math.min(30, width / 24),
        fontWeight: 900,
        letterSpacing: 0,
      }}>
        VIBE MOTION / EXPLAINER
      </div>
      <div style={{
        position: "absolute",
        right: width * 0.075,
        top: height * 0.092,
        color: "rgba(255,255,255,0.76)",
        fontSize: Math.min(19, width / 38),
        fontWeight: 800,
      }}>
        LOCAL RENDER
      </div>

      <div style={{
        position: "absolute",
        left: width * 0.075,
        top: height * 0.19,
        width: width * 0.85,
        transform: `translateY(${lerp(40, 0, titleIn)}px)`,
        opacity: titleIn,
      }}>
        <div style={{
          display: "inline-block",
          padding: "12px 20px",
          backgroundColor: accent,
          color: "#FFFFFF",
          fontSize: Math.min(30, width / 25),
          fontWeight: 900,
          lineHeight: 1,
          transform: `rotate(${lerp(-2, -1, Math.sin(frame * 0.04) * 0.5 + 0.5)}deg)`,
        }}>
          SEEDANCE 不擅长的部分
        </div>
        <div style={{
          marginTop: 24,
          fontSize: Math.min(104, width / 6.6),
          lineHeight: 0.98,
          fontWeight: 950,
          letterSpacing: 0,
        }}>
          {headline}
        </div>
      </div>

      {keywords.map((text, index) => {
        const local = phase(frame, fps * (0.55 + index * 0.14), fps * 0.35);
        return (
          <div key={`kw-${index}`} style={{
            position: "absolute",
            left: width * (0.075 + index * 0.27),
            top: height * 0.36,
            padding: "11px 18px",
            border: `3px solid ${index === 1 ? cyan : ink}`,
            backgroundColor: index === 2 ? yellow : "#FFFFFF",
            color: ink,
            fontSize: Math.min(30, width / 23),
            lineHeight: 1,
            fontWeight: 950,
            opacity: local,
            transform: `translateY(${lerp(30, 0, local)}px) rotate(${[-2, 1.5, -1][index] || 0}deg)`,
            boxShadow: "0 14px 24px rgba(0,0,0,0.13)",
          }}>
            {text}
          </div>
        );
      })}

      {nodes.map((text, index) => {
        const local = phase(frame, fps * (0.9 + index * 0.20), fps * 0.38);
        const x = firstNodeX + index * nodeGap;
        const y = nodeY + Math.sin(index * 1.8) * height * 0.045;
        return (
          <div key={`node-${index}`} style={{
            position: "absolute",
            left: x - nodeRadius,
            top: y - nodeRadius,
            width: nodeRadius * 2,
            height: nodeRadius * 2 + 52,
            opacity: local,
            transform: `scale(${lerp(0.55, 1, local)})`,
            textAlign: "center",
          }}>
            <div style={{
              width: nodeRadius * 2,
              height: nodeRadius * 2,
              borderRadius: nodeRadius,
              backgroundColor: index % 2 ? ink : "#FFFFFF",
              border: `6px solid ${index === nodes.length - 1 ? accent : ink}`,
              color: index % 2 ? "#FFFFFF" : ink,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              fontSize: Math.min(34, width / 23),
              fontWeight: 950,
              filter: "url(#softShadow)",
            }}>
              {String(index + 1).padStart(2, "0")}
            </div>
            <div style={{
              marginTop: 14,
              padding: "8px 10px",
              backgroundColor: "#FFFFFF",
              border: `3px solid ${ink}`,
              color: ink,
              fontSize: Math.min(27, width / 27),
              fontWeight: 950,
              lineHeight: 1,
              whiteSpace: "nowrap",
              boxShadow: "0 8px 16px rgba(0,0,0,0.10)",
            }}>
              {text}
            </div>
          </div>
        );
      })}

      <div style={{
        position: "absolute",
        left: width * 0.075,
        bottom: height * 0.13,
        width: width * 0.85,
        height: height * 0.20,
        border: `5px solid ${ink}`,
        backgroundColor: "#FFFFFF",
        boxShadow: "0 24px 42px rgba(0,0,0,0.18)",
        opacity: timelineIn,
        transform: `translateY(${lerp(52, 0, timelineIn)}px)`,
      }}>
        <div style={{
          height: 56,
          backgroundColor: ink,
          color: "#FFFFFF",
          display: "flex",
          alignItems: "center",
          padding: "0 20px",
          fontSize: Math.min(25, width / 30),
          fontWeight: 900,
        }}>
          ANIMATION TIMELINE
        </div>
        {[0, 1, 2].map((row) => {
          const barIn = phase(frame, fps * (1.70 + row * 0.10), fps * 0.55);
          return (
            <div key={`track-${row}`} style={{
              position: "absolute",
              left: width * 0.05,
              top: 80 + row * 48,
              width: width * 0.72,
              height: 25,
              backgroundColor: "rgba(17,17,17,0.08)",
            }}>
              <div style={{
                width: `${lerp(0, [68, 48, 58, 74][row], barIn)}%`,
                height: "100%",
                backgroundColor: [accent, cyan, yellow, ink][row],
              }} />
            </div>
          );
        })}
        <div style={{
          position: "absolute",
          left: `${lerp(6, 88, p)}%`,
          top: 58,
          width: 5,
          height: "calc(100% - 58px)",
          backgroundColor: accent,
          boxShadow: `0 0 18px ${accent}`,
        }} />
        <div style={{
          position: "absolute",
          left: width * 0.05,
          bottom: 18,
          color: ink,
          fontSize: Math.min(24, width / 30),
          fontWeight: 950,
        }}>
          {formula}
        </div>
      </div>

      <div style={{
        position: "absolute",
        left: sweepX,
        top: 0,
        width: width * 0.18,
        height,
        background: "linear-gradient(90deg, rgba(255,255,255,0), rgba(255,255,255,0.38), rgba(255,255,255,0))",
        transform: "skewX(-16deg)",
        mixBlendMode: "screen",
        pointerEvents: "none",
      }} />
    </AbsoluteFill>
  );
}

function PipiMotion({spec}) {
  if (String(spec?.style_package || "") === "vibe_motion_explainer") {
    return <VibeExplainerScene spec={spec} />;
  }
  const src = sourceUrl(spec.source_asset || {});
  const overlaySource = sourceOverlayMode(spec);
  const contain = ["contain", "contain_blur", "cinematic_contain"].includes(String(spec.fit_mode || ""));
  if (overlaySource) {
    return (
      <AbsoluteFill style={{backgroundColor: "#03070B", fontFamily: fontStack, overflow: "hidden"}}>
        <MediaLayer src={src} spec={spec} stable />
        <FrontierLayers spec={spec} />
        <AccentLayer spec={spec} />
      </AbsoluteFill>
    );
  }
  return (
    <AbsoluteFill style={{backgroundColor: "#03070B", fontFamily: fontStack, overflow: "hidden"}}>
      <AbsoluteFill style={{padding: contain ? "7% 5%" : 0}}>
        <MediaLayer src={src} spec={spec} />
      </AbsoluteFill>
      <FrontierLayers spec={spec} />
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
