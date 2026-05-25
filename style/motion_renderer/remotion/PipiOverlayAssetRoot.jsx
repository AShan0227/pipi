import React from "react";
import {
  AbsoluteFill,
  Composition,
  interpolate,
  registerRoot,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

const cyan = "#76F4E6";
const yellow = "#FFD60A";
const red = "#FF4338";
const green = "#55DE69";

function clamp01(value) {
  return Math.max(0, Math.min(1, value));
}

function easeOut(value) {
  const t = clamp01(value);
  return 1 - Math.pow(1 - t, 3);
}

function hashString(value) {
  let h = 2166136261;
  const text = String(value || "pipi");
  for (let i = 0; i < text.length; i += 1) {
    h ^= text.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

function rand(seed, offset = 0) {
  let x = (seed + offset * 1013904223) >>> 0;
  x ^= x << 13;
  x ^= x >>> 17;
  x ^= x << 5;
  return ((x >>> 0) % 10000) / 10000;
}

function palette(spec) {
  const colors = Array.isArray(spec?.palette) ? spec.palette.filter(Boolean) : [];
  return [colors[0] || cyan, colors[1] || yellow, colors[2] || red, colors[3] || green];
}

function intensity(spec, fallback = 1) {
  const value = Number(spec?.intensity ?? fallback);
  return clamp01(Number.isFinite(value) ? value : fallback);
}

function normalizedRegions(spec, key) {
  const raw = Array.isArray(spec?.[key]) ? spec[key] : [];
  return raw
    .map((region) => ({
      x: Number(region?.x ?? 0),
      y: Number(region?.y ?? 0),
      w: Number(region?.w ?? 1),
      h: Number(region?.h ?? 1),
    }))
    .filter((region) => region.w > 0 && region.h > 0);
}

function p(frame, duration, fps) {
  return clamp01(frame / Math.max(1, duration * fps));
}

function NetworkFlow({spec}) {
  const frame = useCurrentFrame();
  const {width, height, fps} = useVideoConfig();
  const duration = Number(spec.duration || 3);
  const progress = easeOut(p(frame, duration, fps));
  const seed = hashString(spec.id || spec.visual_metaphor);
  const colors = palette(spec);
  const power = intensity(spec, 0.72);
  const preferred = normalizedRegions(spec, "preferred_regions");
  const regionFor = (index) => preferred.length ? preferred[index % preferred.length] : null;
  const lines = Array.from({length: 9}, (_, index) => {
    const region = regionFor(index);
    const y = region
      ? height * (region.y + region.h * (0.18 + rand(seed, index) * 0.64))
      : height * (0.18 + rand(seed, index) * 0.62);
    const x1 = region
      ? width * (region.x + region.w * (0.08 + rand(seed, index + 20) * 0.20))
      : width * (0.08 + rand(seed, index + 20) * 0.18);
    const x2 = region
      ? width * (region.x + region.w * (0.72 + rand(seed, index + 40) * 0.20))
      : width * (0.72 + rand(seed, index + 40) * 0.20);
    const bend = height * (region ? region.h : 1) * (-0.18 + rand(seed, index + 60) * 0.36);
    return {x1, y, x2, bend, color: colors[index % colors.length]};
  });
  return (
    <AbsoluteFill>
      <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`}>
        <defs>
          <filter id="pipiGlow" x="-50%" y="-50%" width="200%" height="200%">
            <feGaussianBlur stdDeviation="7" result="coloredBlur" />
            <feMerge>
              <feMergeNode in="coloredBlur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>
        {lines.map((line, index) => {
          const dash = 0.32 + rand(seed, index + 80) * 0.34;
          const reveal = clamp01(progress * 1.25 - index * 0.045);
          const sx = line.x1;
          const ex = line.x1 + (line.x2 - line.x1) * reveal;
          return (
            <g key={index} opacity={(0.16 + reveal * 0.58) * power} filter="url(#pipiGlow)">
              <path
                d={`M ${sx} ${line.y} C ${width * 0.36} ${line.y + line.bend}, ${width * 0.58} ${line.y - line.bend}, ${ex} ${line.y}`}
                stroke={line.color}
                strokeWidth={index % 3 === 0 ? 7 : 4}
                strokeLinecap="round"
                fill="none"
                strokeDasharray={`${width * dash} ${width * 0.9}`}
              />
              <circle cx={ex} cy={line.y} r={8 + rand(seed, index + 100) * 10} fill={line.color} />
            </g>
          );
        })}
        {Array.from({length: 18}, (_, index) => {
          const region = regionFor(index + 4);
          const local = (frame / Math.max(1, fps * duration) + rand(seed, index)) % 1;
          const x = region
            ? width * (region.x + region.w * local)
            : interpolate(local, [0, 1], [width * 0.08, width * 0.92]);
          const y = region
            ? height * (region.y + region.h * (0.18 + rand(seed, index + 130) * 0.64))
            : height * (0.18 + rand(seed, index + 130) * 0.64);
          return <circle key={`dot-${index}`} cx={x} cy={y} r={3 + rand(seed, index + 150) * 6} fill={colors[index % colors.length]} opacity={(0.14 + local * 0.50) * power} />;
        })}
      </svg>
    </AbsoluteFill>
  );
}

function OrbitCluster({spec}) {
  const frame = useCurrentFrame();
  const {width, height, fps} = useVideoConfig();
  const duration = Number(spec.duration || 3);
  const progress = easeOut(p(frame, duration, fps));
  const seed = hashString(spec.id || spec.visual_metaphor);
  const colors = palette(spec);
  const cx = width / 2;
  const cy = height / 2;
  const base = Math.min(width, height) * 0.18;
  return (
    <AbsoluteFill>
      <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`}>
        <defs>
          <filter id="orbitGlow" x="-60%" y="-60%" width="220%" height="220%">
            <feGaussianBlur stdDeviation="9" result="b" />
            <feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge>
          </filter>
        </defs>
        {[0, 1, 2].map((ring) => (
          <ellipse
            key={ring}
            cx={cx}
            cy={cy}
            rx={base * (1 + ring * 0.54) * progress}
            ry={base * (0.42 + ring * 0.22) * progress}
            transform={`rotate(${ring * 34 + frame * 0.08} ${cx} ${cy})`}
            stroke={colors[ring]}
            strokeWidth={4 - ring * 0.5}
            fill="none"
            opacity={0.26 + ring * 0.14}
            filter="url(#orbitGlow)"
          />
        ))}
        {Array.from({length: 8}, (_, index) => {
          const angle = frame * (0.012 + index * 0.001) + index * Math.PI * 0.55 + rand(seed, index) * 3;
          const radius = base * (1.1 + (index % 3) * 0.5) * progress;
          const x = cx + Math.cos(angle) * radius;
          const y = cy + Math.sin(angle) * radius * 0.58;
          return <circle key={index} cx={x} cy={y} r={10 + (index % 3) * 5} fill={colors[index % colors.length]} opacity={0.62} filter="url(#orbitGlow)" />;
        })}
        <circle cx={cx} cy={cy} r={base * 0.24 * progress} fill="rgba(118,244,230,0.24)" stroke={colors[0]} strokeWidth={5} filter="url(#orbitGlow)" />
      </svg>
    </AbsoluteFill>
  );
}

function BeamTransition({spec}) {
  const frame = useCurrentFrame();
  const {width, height, fps} = useVideoConfig();
  const duration = Number(spec.duration || 2.4);
  const progress = p(frame, duration, fps);
  const colors = palette(spec);
  const power = intensity(spec, 0.5);
  const leftEdge = spec?.edge_bias === "left_edge";
  const sweep = leftEdge
    ? interpolate(progress, [0, 1], [-width * 0.18, width * 0.46])
    : interpolate(progress, [0, 1], [-width * 0.35, width * 1.15]);
  return (
    <AbsoluteFill>
      <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`}>
        <defs>
          <linearGradient id="beamGrad" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0" stopColor={colors[0]} stopOpacity="0" />
            <stop offset="0.45" stopColor={colors[0]} stopOpacity="0.75" />
            <stop offset="0.55" stopColor={colors[1]} stopOpacity="0.82" />
            <stop offset="1" stopColor={colors[1]} stopOpacity="0" />
          </linearGradient>
          <filter id="beamGlow" x="-80%" y="-80%" width="260%" height="260%">
            <feGaussianBlur stdDeviation="14" result="b" />
            <feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge>
          </filter>
        </defs>
        <g transform={`translate(${sweep} ${height / 2}) rotate(-18)`} filter="url(#beamGlow)">
          <rect x={-width * 0.42} y={-height * 0.58} width={width * 0.20} height={height * 1.16} fill="url(#beamGrad)" opacity={0.62 * power} />
          <rect x={-width * 0.17} y={-height * 0.58} width={width * 0.035} height={height * 1.16} fill={red} opacity={0.40 * power} />
        </g>
        {Array.from({length: 12}, (_, index) => {
          const local = clamp01(progress * 1.25 - index * 0.035);
          return (
            <line
              key={index}
              x1={width * (0.15 + index * 0.06)}
              y1={height * (0.20 + (index % 4) * 0.16)}
              x2={width * (0.15 + index * 0.06 + local * 0.22)}
              y2={height * (0.20 + (index % 4) * 0.16)}
              stroke={colors[index % colors.length]}
              strokeWidth={4}
              opacity={(0.12 + local * 0.34) * power}
              strokeLinecap="round"
            />
          );
        })}
      </svg>
    </AbsoluteFill>
  );
}

function EvidenceGlow({spec}) {
  const frame = useCurrentFrame();
  const {width, height, fps} = useVideoConfig();
  const duration = Number(spec.duration || 3);
  const progress = easeOut(p(frame, duration, fps));
  const colors = palette(spec);
  const power = intensity(spec, 0.78);
  const focus = spec?.focus_rect || {};
  const w = width * Number(focus.w ?? 0.54);
  const h = height * Number(focus.h ?? 0.22);
  const x = width * Number(focus.x ?? 0.23);
  const y = height * Number(focus.y ?? 0.39);
  const dash = Math.max(1, (w + h) * 2);
  return (
    <AbsoluteFill>
      <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`}>
        <defs>
          <filter id="evidenceGlow" x="-60%" y="-60%" width="220%" height="220%">
            <feGaussianBlur stdDeviation="10" result="b" />
            <feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge>
          </filter>
        </defs>
        <rect
          x={x}
          y={y}
          width={w}
          height={h}
          rx={30}
          fill="rgba(118,244,230,0.045)"
          stroke={colors[0]}
          strokeWidth={6}
          strokeDasharray={dash}
          strokeDashoffset={dash * (1 - progress)}
          opacity={power}
          filter="url(#evidenceGlow)"
        />
        <path
          d={`M ${x + w * 0.14} ${y + h + 54} C ${x + w * 0.38} ${y + h + 110}, ${x + w * 0.60} ${y + h + 110}, ${x + w * 0.86} ${y + h + 54}`}
          stroke={colors[1]}
          strokeWidth={8}
          strokeLinecap="round"
          fill="none"
          opacity={progress * 0.70 * power}
          filter="url(#evidenceGlow)"
        />
        {Array.from({length: 22}, (_, index) => {
          const local = (frame / (duration * fps) + index * 0.077) % 1;
          return (
            <circle
              key={index}
              cx={x + w * local}
              cy={y + h * (0.14 + ((index * 37) % 100) / 140)}
              r={2 + (index % 4)}
              fill={colors[index % colors.length]}
              opacity={(0.10 + local * 0.32) * power}
            />
          );
        })}
      </svg>
    </AbsoluteFill>
  );
}

function ParticleSweep({spec}) {
  const frame = useCurrentFrame();
  const {width, height, fps} = useVideoConfig();
  const duration = Number(spec.duration || 3);
  const seed = hashString(spec.id || spec.visual_metaphor);
  const colors = palette(spec);
  const power = intensity(spec, 0.46);
  const preferred = normalizedRegions(spec, "preferred_regions");
  const regionFor = (index) => preferred.length ? preferred[index % preferred.length] : null;
  return (
    <AbsoluteFill>
      <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`}>
        <defs>
          <filter id="particleGlow" x="-80%" y="-80%" width="260%" height="260%">
            <feGaussianBlur stdDeviation="8" result="b" />
            <feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge>
          </filter>
        </defs>
        {Array.from({length: 54}, (_, index) => {
          const region = regionFor(index);
          const local = (frame / (fps * duration) + rand(seed, index)) % 1;
          const x = region
            ? width * (region.x + region.w * local)
            : interpolate(local, [0, 1], [-width * 0.1, width * 1.1]);
          const y = region
            ? height * (region.y + region.h * (0.08 + rand(seed, index + 50) * 0.84))
            : height * (0.08 + rand(seed, index + 50) * 0.84);
          const r = 2 + rand(seed, index + 100) * 9;
          const driftY = y + Math.sin(local * Math.PI * 2 + index) * height * 0.018;
          return <circle key={index} cx={x} cy={driftY} r={r} fill={colors[index % colors.length]} opacity={(0.10 + (1 - Math.abs(local - 0.5) * 2) * 0.42) * power} filter="url(#particleGlow)" />;
        })}
      </svg>
    </AbsoluteFill>
  );
}

function pickRegion(spec) {
  const preferred = normalizedRegions(spec, "preferred_regions");
  if (preferred.length) return preferred[0];
  return {x: 0.08, y: 0.08, w: 0.84, h: 0.58};
}

function regionPoint(width, height, region, nx, ny) {
  return {
    x: width * (region.x + region.w * nx),
    y: height * (region.y + region.h * ny),
  };
}

function iconPoints(layout, width, height, spec, seed) {
  const region = pickRegion(spec);
  const base = (nx, ny, role = "node") => ({...regionPoint(width, height, region, nx, ny), role});
  if (layout === "orbit") {
    const center = base(0.5, 0.48, "hub");
    return [
      center,
      ...Array.from({length: 6}, (_, index) => {
        const angle = -Math.PI / 2 + index * (Math.PI * 2 / 6);
        return {
          x: center.x + Math.cos(angle) * width * region.w * 0.29,
          y: center.y + Math.sin(angle) * height * region.h * 0.35,
          role: "satellite",
        };
      }),
    ];
  }
  if (layout === "split") {
    return [base(0.17, 0.32), base(0.17, 0.68), base(0.50, 0.50, "hub"), base(0.83, 0.32), base(0.83, 0.68)];
  }
  if (layout === "ladder") {
    return [base(0.30, 0.18), base(0.70, 0.18), base(0.30, 0.50), base(0.70, 0.50), base(0.30, 0.82), base(0.70, 0.82)];
  }
  if (layout === "funnel") {
    return [base(0.18, 0.14), base(0.50, 0.14), base(0.82, 0.14), base(0.37, 0.52), base(0.63, 0.52), base(0.50, 0.84, "hub")];
  }
  if (layout === "radar") {
    return [base(0.50, 0.50, "hub"), base(0.24, 0.24), base(0.75, 0.30), base(0.30, 0.73), base(0.78, 0.76)];
  }
  if (layout === "timeline") {
    return [base(0.14, 0.56), base(0.32, 0.42), base(0.50, 0.56), base(0.68, 0.42), base(0.86, 0.56)];
  }
  if (layout === "constellation") {
    return Array.from({length: 8}, (_, index) => base(0.14 + rand(seed, index) * 0.72, 0.16 + rand(seed, index + 40) * 0.68));
  }
  if (layout === "stack") {
    return [base(0.22, 0.26), base(0.50, 0.22), base(0.78, 0.26), base(0.30, 0.52), base(0.70, 0.52), base(0.50, 0.78, "hub")];
  }
  if (layout === "compare") {
    return [base(0.24, 0.28), base(0.24, 0.68), base(0.50, 0.48, "bridge"), base(0.76, 0.28), base(0.76, 0.68)];
  }
  return [base(0.12, 0.50), base(0.30, 0.38), base(0.48, 0.50), base(0.66, 0.38), base(0.84, 0.50)];
}

function connectionPairs(layout, count) {
  if (layout === "orbit") return Array.from({length: count - 1}, (_, index) => [0, index + 1]);
  if (layout === "split") return [[0, 2], [1, 2], [2, 3], [2, 4], [0, 1], [3, 4]];
  if (layout === "ladder") return [[0, 1], [0, 2], [1, 3], [2, 3], [2, 4], [3, 5], [4, 5]];
  if (layout === "funnel") return [[0, 3], [1, 3], [1, 4], [2, 4], [3, 5], [4, 5]];
  if (layout === "radar") return [[0, 1], [0, 2], [0, 3], [0, 4]];
  if (layout === "timeline") return [[0, 1], [1, 2], [2, 3], [3, 4]];
  if (layout === "constellation") return Array.from({length: count - 1}, (_, index) => [index, index + 1]);
  if (layout === "stack") return [[0, 3], [1, 3], [1, 4], [2, 4], [3, 5], [4, 5]];
  if (layout === "compare") return [[0, 2], [1, 2], [2, 3], [2, 4]];
  return Array.from({length: count - 1}, (_, index) => [index, index + 1]);
}

function IconGlyph({kind, x, y, size, color, accent, progress, rotate = 0}) {
  const s = size;
  const reveal = easeOut(progress);
  const scale = 0.72 + reveal * 0.28;
  const common = {
    stroke: color,
    strokeWidth: Math.max(4, s * 0.07),
    strokeLinecap: "round",
    strokeLinejoin: "round",
    fill: "none",
  };
  let body;
  if (kind === "cloud") {
    body = (
      <>
        <path {...common} d={`M ${-s * 0.34} ${s * 0.10} C ${-s * 0.44} ${-s * 0.08}, ${-s * 0.26} ${-s * 0.26}, ${-s * 0.08} ${-s * 0.20} C ${s * 0.02} ${-s * 0.42}, ${s * 0.34} ${-s * 0.32}, ${s * 0.34} ${-s * 0.08} C ${s * 0.52} ${-s * 0.08}, ${s * 0.56} ${s * 0.18}, ${s * 0.36} ${s * 0.22} L ${-s * 0.28} ${s * 0.22}`} />
        <circle cx={s * 0.18} cy={s * 0.02} r={s * 0.08} fill={accent} opacity="0.7" />
      </>
    );
  } else if (kind === "lock") {
    body = (
      <>
        <path {...common} d={`M ${-s * 0.22} ${-s * 0.04} L ${-s * 0.22} ${-s * 0.18} C ${-s * 0.22} ${-s * 0.42}, ${s * 0.22} ${-s * 0.42}, ${s * 0.22} ${-s * 0.18} L ${s * 0.22} ${-s * 0.04}`} />
        <rect x={-s * 0.36} y={-s * 0.04} width={s * 0.72} height={s * 0.50} rx={s * 0.12} fill="rgba(255,255,255,0.035)" {...common} />
        <line {...common} x1="0" y1={s * 0.12} x2="0" y2={s * 0.27} stroke={accent} />
      </>
    );
  } else if (kind === "search") {
    body = (
      <>
        <circle cx={-s * 0.08} cy={-s * 0.08} r={s * 0.28} {...common} />
        <line {...common} x1={s * 0.13} y1={s * 0.13} x2={s * 0.40} y2={s * 0.40} stroke={accent} />
        <path {...common} d={`M ${-s * 0.22} ${-s * 0.08} L ${-s * 0.02} ${-s * 0.08}`} opacity="0.55" />
      </>
    );
  } else if (kind === "database") {
    body = (
      <>
        <ellipse cx="0" cy={-s * 0.24} rx={s * 0.38} ry={s * 0.16} {...common} />
        <path {...common} d={`M ${-s * 0.38} ${-s * 0.24} L ${-s * 0.38} ${s * 0.24} C ${-s * 0.38} ${s * 0.44}, ${s * 0.38} ${s * 0.44}, ${s * 0.38} ${s * 0.24} L ${s * 0.38} ${-s * 0.24}`} />
        <path {...common} d={`M ${-s * 0.38} ${s * 0.02} C ${-s * 0.38} ${s * 0.20}, ${s * 0.38} ${s * 0.20}, ${s * 0.38} ${s * 0.02}`} opacity="0.65" stroke={accent} />
      </>
    );
  } else if (kind === "shield") {
    body = (
      <>
        <path {...common} d={`M 0 ${-s * 0.48} L ${s * 0.38} ${-s * 0.28} L ${s * 0.30} ${s * 0.18} C ${s * 0.24} ${s * 0.36}, 0 ${s * 0.48}, ${-s * 0.30} ${s * 0.18} L ${-s * 0.38} ${-s * 0.28} Z`} />
        <path {...common} d={`M ${-s * 0.16} ${s * 0.02} L ${-s * 0.04} ${s * 0.16} L ${s * 0.20} ${-s * 0.10}`} stroke={accent} />
      </>
    );
  } else if (kind === "phone") {
    body = (
      <>
        <rect x={-s * 0.24} y={-s * 0.44} width={s * 0.48} height={s * 0.88} rx={s * 0.11} fill="rgba(255,255,255,0.035)" {...common} />
        <circle cx="0" cy={s * 0.30} r={s * 0.035} fill={accent} />
        <line {...common} x1={-s * 0.09} y1={-s * 0.32} x2={s * 0.09} y2={-s * 0.32} opacity="0.5" />
      </>
    );
  } else if (kind === "rocket") {
    body = (
      <>
        <path {...common} d={`M 0 ${-s * 0.48} C ${s * 0.30} ${-s * 0.22}, ${s * 0.26} ${s * 0.20}, 0 ${s * 0.42} C ${-s * 0.26} ${s * 0.20}, ${-s * 0.30} ${-s * 0.22}, 0 ${-s * 0.48} Z`} />
        <circle cx="0" cy={-s * 0.12} r={s * 0.10} fill={accent} opacity="0.75" />
        <path {...common} d={`M ${-s * 0.16} ${s * 0.30} L ${-s * 0.34} ${s * 0.52}`} stroke={accent} />
        <path {...common} d={`M ${s * 0.16} ${s * 0.30} L ${s * 0.34} ${s * 0.52}`} stroke={accent} />
      </>
    );
  } else if (kind === "eye") {
    body = (
      <>
        <path {...common} d={`M ${-s * 0.48} 0 C ${-s * 0.24} ${-s * 0.26}, ${s * 0.24} ${-s * 0.26}, ${s * 0.48} 0 C ${s * 0.24} ${s * 0.26}, ${-s * 0.24} ${s * 0.26}, ${-s * 0.48} 0 Z`} />
        <circle cx="0" cy="0" r={s * 0.14} fill={accent} opacity="0.82" />
      </>
    );
  } else if (kind === "chain") {
    body = (
      <>
        <rect x={-s * 0.48} y={-s * 0.14} width={s * 0.46} height={s * 0.28} rx={s * 0.14} {...common} transform={`rotate(-28 ${-s * 0.25} 0)`} />
        <rect x={s * 0.02} y={-s * 0.14} width={s * 0.46} height={s * 0.28} rx={s * 0.14} {...common} transform={`rotate(-28 ${s * 0.25} 0)`} stroke={accent} />
      </>
    );
  } else if (kind === "chart") {
    body = (
      <>
        <path {...common} d={`M ${-s * 0.42} ${s * 0.34} L ${-s * 0.20} ${s * 0.10} L ${s * 0.02} ${s * 0.18} L ${s * 0.36} ${-s * 0.26}`} />
        <path {...common} d={`M ${s * 0.16} ${-s * 0.28} L ${s * 0.38} ${-s * 0.28} L ${s * 0.38} ${-s * 0.06}`} stroke={accent} />
        <line {...common} x1={-s * 0.42} y1={s * 0.42} x2={s * 0.44} y2={s * 0.42} opacity="0.42" />
      </>
    );
  } else if (kind === "cursor") {
    body = (
      <>
        <path {...common} d={`M ${-s * 0.30} ${-s * 0.42} L ${s * 0.36} ${s * 0.04} L ${s * 0.05} ${s * 0.12} L ${s * 0.22} ${s * 0.42} L ${s * 0.04} ${s * 0.52} L ${-s * 0.14} ${s * 0.20} L ${-s * 0.34} ${s * 0.42} Z`} />
        <circle cx={s * 0.25} cy={-s * 0.24} r={s * 0.05} fill={accent} />
      </>
    );
  } else if (kind === "cube") {
    body = (
      <>
        <path {...common} d={`M 0 ${-s * 0.45} L ${s * 0.40} ${-s * 0.20} L ${s * 0.40} ${s * 0.24} L 0 ${s * 0.48} L ${-s * 0.40} ${s * 0.24} L ${-s * 0.40} ${-s * 0.20} Z`} />
        <path {...common} d={`M 0 ${s * 0.48} L 0 0 L ${s * 0.40} ${-s * 0.20}`} opacity="0.5" />
        <path {...common} d={`M 0 0 L ${-s * 0.40} ${-s * 0.20}`} opacity="0.5" stroke={accent} />
      </>
    );
  } else if (kind === "brain") {
    body = (
      <>
        {[[-0.22, -0.16], [0.02, -0.24], [0.24, -0.10], [-0.12, 0.10], [0.16, 0.18]].map(([cx, cy], index) => (
          <circle key={index} cx={s * cx} cy={s * cy} r={s * 0.16} {...common} stroke={index % 2 ? color : accent} />
        ))}
        <path {...common} d={`M ${-s * 0.22} ${-s * 0.16} L ${s * 0.02} ${-s * 0.24} L ${s * 0.24} ${-s * 0.10} L ${s * 0.16} ${s * 0.18} L ${-s * 0.12} ${s * 0.10}`} opacity="0.55" />
      </>
    );
  } else if (kind === "globe") {
    body = (
      <>
        <circle cx="0" cy="0" r={s * 0.40} {...common} />
        <ellipse cx="0" cy="0" rx={s * 0.18} ry={s * 0.40} {...common} opacity="0.55" />
        <path {...common} d={`M ${-s * 0.36} ${-s * 0.12} C ${-s * 0.10} ${-s * 0.04}, ${s * 0.10} ${-s * 0.04}, ${s * 0.36} ${-s * 0.12}`} stroke={accent} opacity="0.7" />
        <path {...common} d={`M ${-s * 0.36} ${s * 0.12} C ${-s * 0.10} ${s * 0.04}, ${s * 0.10} ${s * 0.04}, ${s * 0.36} ${s * 0.12}`} opacity="0.55" />
      </>
    );
  } else if (kind === "robot") {
    body = (
      <>
        <rect x={-s * 0.38} y={-s * 0.28} width={s * 0.76} height={s * 0.56} rx={s * 0.13} fill="rgba(255,255,255,0.035)" {...common} />
        <line {...common} x1="0" y1={-s * 0.28} x2="0" y2={-s * 0.46} stroke={accent} />
        <circle cx="0" cy={-s * 0.50} r={s * 0.045} fill={accent} />
        <circle cx={-s * 0.16} cy={-s * 0.04} r={s * 0.055} fill={accent} />
        <circle cx={s * 0.16} cy={-s * 0.04} r={s * 0.055} fill={accent} />
        <line {...common} x1={-s * 0.15} y1={s * 0.16} x2={s * 0.15} y2={s * 0.16} opacity="0.55" />
      </>
    );
  } else {
    body = (
      <>
        <rect x={-s * 0.34} y={-s * 0.34} width={s * 0.68} height={s * 0.68} rx={s * 0.12} fill="rgba(255,255,255,0.035)" {...common} />
        {[-0.52, 0.52].map((side) => (
          <g key={side}>
            <line {...common} x1={s * side} y1={-s * 0.20} x2={s * side * 0.66} y2={-s * 0.20} />
            <line {...common} x1={s * side} y1="0" x2={s * side * 0.66} y2="0" stroke={accent} />
            <line {...common} x1={s * side} y1={s * 0.20} x2={s * side * 0.66} y2={s * 0.20} />
          </g>
        ))}
        <path {...common} d={`M ${-s * 0.12} ${-s * 0.06} L 0 ${s * 0.08} L ${s * 0.18} ${-s * 0.14}`} stroke={accent} />
      </>
    );
  }
  return (
    <g transform={`translate(${x} ${y}) rotate(${rotate}) scale(${scale})`} opacity={0.18 + reveal * 0.82}>
      <circle r={s * 0.58} fill={color} opacity={0.045 * reveal} />
      <circle r={s * (0.58 + 0.20 * (1 - reveal))} stroke={color} strokeWidth={Math.max(2, s * 0.025)} fill="none" opacity={0.15 * (1 - reveal)} />
      {body}
    </g>
  );
}

function IconExplainer({spec}) {
  const frame = useCurrentFrame();
  const {width, height, fps} = useVideoConfig();
  const duration = Number(spec.duration || 2.6);
  const progress = easeOut(p(frame, duration, fps));
  const seed = hashString(spec.id || spec.visual_metaphor || spec.layout);
  const colors = palette(spec);
  const power = intensity(spec, 0.82);
  const layout = String(spec.layout || spec.icon_layout || "pipeline");
  const motifs = Array.isArray(spec.icon_motifs) && spec.icon_motifs.length
    ? spec.icon_motifs
    : ["chip", "cloud", "lock", "search", "database", "chart"];
  const points = iconPoints(layout, width, height, spec, seed);
  const size = Math.min(width, height) * Number(spec.icon_scale || 0.066);
  const pairs = connectionPairs(layout, points.length);
  const pulse = 0.5 + 0.5 * Math.sin(frame * 0.16);
  const scanX = interpolate((frame / Math.max(1, fps * duration)) % 1, [0, 1], [-width * 0.08, width * 1.08]);
  return (
    <AbsoluteFill>
      <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`}>
        <defs>
          <filter id="iconGlow" x="-70%" y="-70%" width="240%" height="240%">
            <feGaussianBlur stdDeviation="8" result="b" />
            <feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge>
          </filter>
          <linearGradient id="iconSweep" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0" stopColor={colors[0]} stopOpacity="0" />
            <stop offset="0.52" stopColor={colors[0]} stopOpacity="0.50" />
            <stop offset="1" stopColor={colors[1]} stopOpacity="0" />
          </linearGradient>
        </defs>
        {layout === "radar" && points[0] && [0.18, 0.34, 0.50].map((scale, index) => (
          <circle
            key={`radar-${index}`}
            cx={points[0].x}
            cy={points[0].y}
            r={Math.min(width, height) * scale * (0.55 + progress * 0.45)}
            stroke={colors[index % colors.length]}
            strokeWidth={4}
            fill="none"
            opacity={(0.18 + pulse * 0.10) * power}
            filter="url(#iconGlow)"
          />
        ))}
        {layout === "funnel" && points.length >= 6 && (
          <path
            d={`M ${points[0].x} ${points[0].y} L ${points[2].x} ${points[2].y} L ${points[5].x} ${points[5].y} Z`}
            fill={colors[0]}
            opacity={0.045 * progress * power}
            stroke={colors[1]}
            strokeWidth={5}
            strokeLinejoin="round"
            strokeDasharray="1"
            strokeDashoffset={1 - progress}
            pathLength="1"
            filter="url(#iconGlow)"
          />
        )}
        {pairs.map(([from, to], index) => {
          const a = points[from];
          const b = points[to];
          if (!a || !b) return null;
          const reveal = clamp01(progress * 1.35 - index * 0.08);
          const mx = (a.x + b.x) / 2 + Math.sin(index + seed) * width * 0.025;
          const my = (a.y + b.y) / 2 - height * 0.045 + Math.cos(index + seed) * height * 0.018;
          return (
            <g key={`line-${index}`} filter="url(#iconGlow)" opacity={(0.18 + reveal * 0.64) * power}>
              <path
                d={`M ${a.x} ${a.y} Q ${mx} ${my} ${b.x} ${b.y}`}
                stroke={colors[index % colors.length]}
                strokeWidth={Math.max(4, size * 0.06)}
                fill="none"
                strokeLinecap="round"
                strokeDasharray="1"
                strokeDashoffset={1 - reveal}
                pathLength="1"
              />
              <circle cx={a.x + (b.x - a.x) * reveal} cy={a.y + (b.y - a.y) * reveal} r={size * 0.06} fill={colors[(index + 1) % colors.length]} opacity={reveal} />
            </g>
          );
        })}
        <g filter="url(#iconGlow)">
          {points.map((point, index) => {
            const nodeProgress = clamp01(progress * 1.45 - index * 0.045);
            const kind = motifs[index % motifs.length];
            const color = colors[index % colors.length];
            const accent = colors[(index + 1) % colors.length];
            const rotate = layout === "constellation" ? -8 + rand(seed, index + 90) * 16 : 0;
            return (
              <g key={`icon-${index}`}>
                <circle
                  cx={point.x}
                  cy={point.y}
                  r={size * (0.74 + pulse * 0.10)}
                  fill={color}
                  opacity={(point.role === "hub" ? 0.09 : 0.045) * nodeProgress * power}
                />
                <IconGlyph
                  kind={kind}
                  x={point.x}
                  y={point.y}
                  size={point.role === "hub" ? size * 1.18 : size}
                  color={color}
                  accent={accent}
                  progress={nodeProgress}
                  rotate={rotate}
                />
              </g>
            );
          })}
        </g>
        <g transform={`translate(${scanX} 0) rotate(-12 ${scanX} ${height / 2})`} opacity={0.22 * power}>
          <rect x={-width * 0.035} y={height * 0.05} width={width * 0.055} height={height * 0.58} fill="url(#iconSweep)" />
        </g>
      </svg>
    </AbsoluteFill>
  );
}

function OverlayAsset({spec}) {
  const template = String(spec?.template || "network_flow");
  if (template === "icon_explainer") return <IconExplainer spec={spec} />;
  if (template === "orbit_cluster") return <OrbitCluster spec={spec} />;
  if (template === "beam_transition") return <BeamTransition spec={spec} />;
  if (template === "evidence_glow") return <EvidenceGlow spec={spec} />;
  if (template === "particle_sweep") return <ParticleSweep spec={spec} />;
  return <NetworkFlow spec={spec} />;
}

function Root() {
  const defaultSpec = {
    schema: "pipi.overlay_asset.v1",
    id: "demo_network_flow",
    template: "network_flow",
    duration: 3,
    palette: [cyan, yellow, red, green],
    visual_metaphor: "signal routes through infrastructure",
  };
  return (
    <Composition
      id="PipiOverlayAsset"
      component={OverlayAsset}
      durationInFrames={90}
      fps={30}
      width={1080}
      height={1080}
      defaultProps={{spec: defaultSpec}}
    />
  );
}

registerRoot(Root);
