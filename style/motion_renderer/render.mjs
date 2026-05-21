#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import {spawnSync} from "node:child_process";
import {createRequire} from "node:module";
import {fileURLToPath} from "node:url";

const require = createRequire(import.meta.url);

function parseArgs(argv) {
  const out = {};
  for (let i = 2; i < argv.length; i += 1) {
    const item = argv[i];
    if (!item.startsWith("--")) continue;
    const key = item.slice(2);
    const next = argv[i + 1];
    if (!next || next.startsWith("--")) {
      out[key] = true;
    } else {
      out[key] = next;
      i += 1;
    }
  }
  return out;
}

function hasPackage(name) {
  try {
    require.resolve(name);
    return true;
  } catch {
    return false;
  }
}

function packageLoadable(name, {loader = "require"} = {}) {
  if (!hasPackage(name)) return false;
  try {
    if (loader === "import") {
      return true;
    }
    require(name);
    return true;
  } catch {
    return false;
  }
}

function revideoAvailable() {
  const project = fs.existsSync(path.join(rendererDir(), "revideo", "project.ts"))
    && fs.existsSync(path.join(rendererDir(), "revideo", "scene.tsx"));
  return packageLoadable("@revideo/renderer")
    && hasPackage("@revideo/2d")
    && hasPackage("@revideo/vite-plugin")
    && project;
}

async function probePackage(name, {loader = "require"} = {}) {
  const installed = hasPackage(name);
  if (!installed) {
    return {installed: false, loadable: false, error: "not installed"};
  }
  try {
    if (loader === "import") {
      await import(name);
    } else {
      require(name);
    }
    return {installed: true, loadable: true, error: ""};
  } catch (error) {
    return {
      installed: true,
      loadable: false,
      error: String(error?.message || error).slice(0, 220),
    };
  }
}

async function doctor() {
  const remotion = await probePackage("@remotion/renderer");
  const remotionBundler = await probePackage("@remotion/bundler");
  const revideo = await probePackage("@revideo/renderer");
  const revideo2d = await probePackage("@revideo/2d", {loader: "import"});
  const revideoVite = await probePackage("@revideo/vite-plugin");
  const revideoUi = await probePackage("@revideo/ui");
  const motionCanvas = await probePackage("@motion-canvas/core", {loader: "import"});
  const motionCanvas2d = await probePackage("@motion-canvas/2d", {loader: "import"});
  const motionCanvasVite = await probePackage("@motion-canvas/vite-plugin");
  const motionCanvasFfmpeg = await probePackage("@motion-canvas/ffmpeg");
  const revideoProject = fs.existsSync(path.join(rendererDir(), "revideo", "project.ts"))
    && fs.existsSync(path.join(rendererDir(), "revideo", "scene.tsx"));
  const report = {
    node: process.version,
    native: {installed: true, loadable: true, implemented: true, role: "production FFmpeg MotionSpec renderer"},
    remotion: {
      ...remotion,
      bundler: remotionBundler,
      implemented: remotion.loadable && remotionBundler.loadable,
      role: "React/MP4 template backend for pipi.motion.v1",
    },
    revideo: {
      ...revideo,
      two_d: revideo2d,
      vite_plugin: revideoVite,
      ui: revideoUi,
      project_template: revideoProject,
      implemented: revideo.loadable && revideoProject && revideoVite.installed && revideoUi.installed,
      role: "programmatic Vite template backend for pipi.motion.v1; select with --provider revideo",
    },
    motion_canvas: {
      ...motionCanvas,
      two_d: motionCanvas2d,
      vite_plugin: motionCanvasVite,
      ffmpeg_exporter: motionCanvasFfmpeg,
      implemented: false,
      role: "voice-synchronized animation backend; installed, but PIPI needs a Vite/exporter wrapper before it can render headlessly",
    },
  };
  console.log(JSON.stringify(report, null, 2));
}

function ffmpegExists() {
  const proc = spawnSync("ffmpeg", ["-version"], {encoding: "utf8"});
  return proc.status === 0;
}

function rendererDir() {
  return path.dirname(fileURLToPath(import.meta.url));
}

function sourcePath(spec) {
  const source = spec.source_asset || {};
  const raw = String(source.path || source.local_path || "").trim();
  return raw ? path.resolve(raw) : "";
}

function remotionInputSpec(spec) {
  const next = JSON.parse(JSON.stringify(spec || {}));
  const source = next.source_asset || {};
  const raw = String(source.path || source.local_path || "").trim();
  if (!raw) {
    return {spec: next, publicDir: null};
  }
  const abs = path.resolve(raw);
  if (!fs.existsSync(abs)) {
    return {spec: next, publicDir: null};
  }
  const tempDir = fs.mkdtempSync(path.join("/tmp", "pipi-remotion-public-"));
  const ext = path.extname(abs) || ".mp4";
  const publicName = `pipi-source${ext}`;
  fs.copyFileSync(abs, path.join(tempDir, publicName));
  next.source_asset = {
    ...source,
    path: publicName,
    static_file: true,
  };
  return {spec: next, publicDir: tempDir};
}

function publicInputSpec(spec, prefix, publicRoot = null) {
  const next = JSON.parse(JSON.stringify(spec || {}));
  const source = next.source_asset || {};
  const raw = String(source.path || source.local_path || "").trim();
  if (!raw) {
    return {spec: next, publicDir: null, publicFile: null};
  }
  const abs = path.resolve(raw);
  if (!fs.existsSync(abs)) {
    return {spec: next, publicDir: null, publicFile: null};
  }
  const tempDir = publicRoot || fs.mkdtempSync(path.join("/tmp", `pipi-${prefix}-public-`));
  fs.mkdirSync(tempDir, {recursive: true});
  const ext = path.extname(abs) || ".mp4";
  const publicName = publicRoot
    ? `pipi-source-${process.pid}-${Date.now()}-${Math.random().toString(16).slice(2)}${ext}`
    : `pipi-source${ext}`;
  fs.copyFileSync(abs, path.join(tempDir, publicName));
  next.source_asset = {
    ...source,
    path: `/${publicName}`,
    static_file: true,
  };
  return {
    spec: next,
    publicDir: publicRoot ? null : tempDir,
    publicFile: publicRoot ? path.join(tempDir, publicName) : null,
  };
}

function transitionFadeFilters(spec, duration) {
  const filters = [];
  const fade = Math.min(0.18, Math.max(0.06, duration / 8));
  if (["fade", "slide", "zoom"].includes(String(spec.transition_in || ""))) {
    filters.push(`fade=t=in:st=0:d=${fade.toFixed(3)}`);
  }
  if (["fade", "slide", "zoom"].includes(String(spec.transition_out || ""))) {
    filters.push(`fade=t=out:st=${Math.max(0, duration - fade).toFixed(3)}:d=${fade.toFixed(3)}`);
  }
  return filters;
}

function lookFilters(spec) {
  const look = String(spec.look || "neutral");
  if (look === "source_contrast") {
    return ["eq=saturation=0.96:contrast=1.06:brightness=0.005"];
  }
  if (look === "cinematic_soft") {
    return ["eq=saturation=0.98:contrast=1.03:brightness=-0.005"];
  }
  if (look === "news_clean") {
    return ["eq=saturation=1.04:contrast=1.03:brightness=0.004"];
  }
  return [];
}

function accentFilters(spec, width, height, duration) {
  const accent = "0x6EE7D8";
  const warm = "0xFFD60A";
  const focus = spec.focus_rect || {};
  const x = Math.round(Number(focus.x ?? 0.04) * width);
  const y = Math.round(Number(focus.y ?? 0.05) * height);
  const w = Math.round(Number(focus.w ?? 0.92) * width);
  const h = Math.round(Number(focus.h ?? 0.78) * height);
  const reveal = Math.min(0.8, Math.max(0.25, duration * 0.22));
  const safeW = Math.max(80, Math.min(width - x - 8, w));
  const safeH = Math.max(80, Math.min(height - y - 8, h));
  const hasCallouts = Array.isArray(spec.callouts) && spec.callouts.length > 0;
  const component = String(spec.component || "");
  const filters = [];
  if (!hasCallouts && !["source_zoom", "callout_overlay"].includes(component)) {
    return filters;
  }
  filters.push(`drawbox=x=${Math.max(0, x)}:y=${Math.max(0, y)}:w=${safeW}:h=${safeH}:color=${accent}@0.10:t=2`);
  filters.push(`drawbox=x=${Math.max(0, x + 12)}:y=${Math.max(0, y + 14)}:w='${Math.max(120, Math.min(safeW - 24, 360))}*min(t/${reveal.toFixed(3)},1)':h=4:color=${warm}@0.64:t=fill`);
  if (String(spec.component || "") === "source_zoom") {
    filters.push(`drawbox=x=${Math.max(0, x + 24)}:y=${Math.max(0, y + safeH - 34)}:w=${Math.max(120, Math.min(safeW - 48, 280))}:h=4:color=${accent}@0.58:t=fill`);
  }
  return filters;
}

function presetImpactFilters(spec, width, height, duration) {
  const preset = String(spec.preset || "");
  const component = String(spec.component || "");
  const accent = "0x6EE7D8";
  const warm = "0xFFD60A";
  const flash = Math.min(0.16, Math.max(0.06, duration / 10));
  const filters = [];

  if (preset === "cold_open_flash" || preset === "brand_cover_collision") {
    filters.push(`drawbox=x=0:y=0:w=iw:h=ih:color=${accent}@0.22:t=fill:enable='between(t,0,${flash.toFixed(3)})'`);
    filters.push(`drawbox=x=iw*0.10:y=ih*0.43:w='iw*0.80*min(t/0.220,1)':h=10:color=${warm}@0.88:t=fill:enable='between(t,0.06,${Math.min(duration, 0.70).toFixed(3)})'`);
    filters.push(`drawbox=x=0:y=0:w=iw:h=8:color=${warm}@0.82:t=fill:enable='between(t,0,${Math.min(duration, 0.28).toFixed(3)})'`);
    filters.push(`drawbox=x=0:y=ih-9:w=iw:h=9:color=${accent}@0.74:t=fill:enable='between(t,${Math.max(0, duration - 0.22).toFixed(3)},${duration.toFixed(3)})'`);
    if (preset === "brand_cover_collision") {
      filters.push(`drawbox=x=iw*0.32:y=ih*0.24:w=iw*0.36:h=iw*0.36:color=0xFFFFFF@0.92:t=fill:enable='between(t,0.08,${duration.toFixed(3)})'`);
      filters.push(`drawbox=x=iw*0.10:y=ih*0.48:w=iw*0.20:h=iw*0.20:color=0xFFFFFF@0.82:t=fill:enable='between(t,0.18,${duration.toFixed(3)})'`);
      filters.push(`drawbox=x=iw*0.70:y=ih*0.45:w=iw*0.20:h=iw*0.20:color=0xFFFFFF@0.82:t=fill:enable='between(t,0.24,${duration.toFixed(3)})'`);
    }
  }

  if (preset === "number_hit" || preset === "metric_icon_hit") {
    filters.push(`drawbox=x=0:y=0:w=iw:h=ih:color=${warm}@0.18:t=fill:enable='between(t,0,${flash.toFixed(3)})'`);
    filters.push(`drawbox=x=iw*0.14:y=ih*0.35:w=iw*0.72:h=6:color=${accent}@0.82:t=fill:enable='between(t,0.10,${Math.min(duration, 1.10).toFixed(3)})'`);
    filters.push(`drawbox=x=iw*0.18:y=ih*0.60:w=iw*0.64:h=5:color=${warm}@0.70:t=fill:enable='between(t,0.22,${Math.min(duration, 1.30).toFixed(3)})'`);
  }

  if (preset === "source_scan" || preset === "scan_reveal" || preset === "source_stage_highlight" || component === "source_zoom" || component === "source_stage") {
    filters.push(`drawbox=x=0:y='ih*(0.16+0.58*min(t/${Math.max(0.5, duration * 0.70).toFixed(3)}\\,1))':w=iw:h=3:color=${accent}@0.55:t=fill`);
    filters.push(`drawbox=x=iw*0.08:y=ih*0.18:w=iw*0.84:h=ih*0.56:color=${accent}@0.10:t=2`);
  }

  if (preset === "opinion_whip" || preset === "glitch_turn_cut" || preset === "mascot_bubble_commentary") {
    filters.push(`drawbox=x=0:y=0:w=iw:h=ih:color=${accent}@0.14:t=fill:enable='between(t,0,${flash.toFixed(3)})'`);
    filters.push(`drawbox=x='iw*(1-min(t/0.260,1))':y=ih*0.18:w=iw*0.82:h=5:color=${warm}@0.75:t=fill:enable='between(t,0.04,${Math.min(duration, 0.55).toFixed(3)})'`);
    filters.push(`drawbox=x='-iw*0.15+iw*min(t/0.300,1)':y=ih*0.72:w=iw*0.52:h=5:color=${accent}@0.64:t=fill:enable='between(t,0.08,${Math.min(duration, 0.72).toFixed(3)})'`);
    filters.push(`drawbox=x=iw*0.12:y=ih*0.17:w=iw*0.34:h=ih*0.075:color=0xFFFFFF@0.86:t=fill:enable='between(t,0.14,${duration.toFixed(3)})'`);
    filters.push(`drawbox=x=iw*0.54:y=ih*0.22:w=iw*0.34:h=ih*0.075:color=0xFFFFFF@0.86:t=fill:enable='between(t,0.30,${duration.toFixed(3)})'`);
  }

  if (preset === "takeaway_pulse" || preset === "takeaway_hit" || preset === "takeaway_asset_stack") {
    filters.push(`drawbox=x=iw*0.08:y=ih*0.38:w=iw*0.84:h=2:color=${accent}@0.62:t=fill:enable='between(t,0.10,${Math.min(duration, 1.30).toFixed(3)})'`);
    filters.push(`drawbox=x=iw*0.08:y=ih*0.62:w=iw*0.84:h=2:color=${warm}@0.52:t=fill:enable='between(t,0.18,${Math.min(duration, 1.45).toFixed(3)})'`);
    filters.push(`drawbox=x=0:y=0:w=iw:h=ih:color=${accent}@0.075:t=fill:enable='between(t,0.42,${Math.min(duration, 0.58).toFixed(3)})'`);
  }

  if (preset === "brand_compare_board") {
    filters.push(`drawbox=x=iw*0.08:y=ih*0.25:w=iw*0.34:h=iw*0.34:color=0xFFFFFF@0.90:t=fill`);
    filters.push(`drawbox=x=iw*0.58:y=ih*0.25:w=iw*0.34:h=iw*0.34:color=0xFFFFFF@0.90:t=fill`);
    filters.push(`drawbox=x=iw*0.47:y=ih*0.36:w=iw*0.06:h=ih*0.18:color=${warm}@0.88:t=fill`);
    filters.push(`drawbox=x=iw*0.14:y=ih*0.64:w=iw*0.72:h=ih*0.075:color=0xFFFFFF@0.86:t=fill:enable='gte(t,0.32)'`);
  }

  return filters;
}

function coverScaleCropFilters(spec, width, height, fps, duration) {
  const camera = String(spec.camera_motion || "none");
  const needsRoom = !["none", ""].includes(camera);
  const scaleW = needsRoom ? Math.round(width * 1.06) : width;
  const scaleH = needsRoom ? Math.round(height * 1.06) : height;
  let x = `(in_w-${width})/2`;
  let y = `(in_h-${height})/2`;
  const progress = `min(t/${duration.toFixed(3)},1)`;
  if (camera === "drift_left") {
    x = `(in_w-${width})*(0.58-0.16*${progress})`;
  } else if (camera === "drift_right") {
    x = `(in_w-${width})*(0.42+0.16*${progress})`;
  } else if (camera === "handheld_soft") {
    x = `(in_w-${width})/2+sin(t*1.7)*4`;
    y = `(in_h-${height})/2+cos(t*1.3)*3`;
  }
  return [
    `fps=${fps}`,
    `scale=${scaleW}:${scaleH}:force_original_aspect_ratio=increase`,
    `crop=${width}:${height}:x='${x}':y='${y}'`,
    "setsar=1",
    ...lookFilters(spec),
  ];
}

function simpleVideoFilters(spec, width, height, fps, duration) {
  const fitMode = String(spec.fit_mode || "cover");
  if (["contain", "contain_blur", "cinematic_contain"].includes(fitMode)) {
    return null;
  }
  return [
    ...coverScaleCropFilters(spec, width, height, fps, duration),
    ...accentFilters(spec, width, height, duration),
    ...presetImpactFilters(spec, width, height, duration),
    ...transitionFadeFilters(spec, duration),
    "format=yuv420p",
  ].join(",");
}

function complexContainFilters(spec, width, height, fps, duration) {
  const fgW = Math.max(160, Math.round(width * 0.94));
  const fgH = Math.max(160, Math.round(height * 0.84));
  const fitMode = String(spec.fit_mode || "contain_blur");
  const bgBlur = fitMode === "contain" ? 0 : 28;
  const bgFilters = [
    ...coverScaleCropFilters({...spec, camera_motion: "none"}, width, height, fps, duration),
    ...(bgBlur ? [`gblur=sigma=${bgBlur}`] : []),
    "eq=saturation=0.78:contrast=0.9:brightness=-0.055",
    "format=yuv420p",
  ].join(",");
  const fgFilters = [
    `fps=${fps}`,
    `scale=${fgW}:${fgH}:force_original_aspect_ratio=decrease`,
    "setsar=1",
    ...lookFilters(spec),
  ].join(",");
  const postFilters = [
    ...accentFilters(spec, width, height, duration),
    ...presetImpactFilters(spec, width, height, duration),
    ...transitionFadeFilters(spec, duration),
    "format=yuv420p",
  ].join(",");
  return `[0:v]${bgFilters}[bg];[0:v]${fgFilters}[fg];[bg][fg]overlay=x=(W-w)/2:y=(H-h)/2${postFilters ? `,${postFilters}` : ""}[v]`;
}

function runNative(spec, opts) {
  if (!ffmpegExists()) {
    throw new Error("ffmpeg is not available");
  }
  const width = Number(opts.width || 1080);
  const height = Number(opts.height || 1920);
  const fps = Number(opts.fps || 30);
  const duration = Math.max(0.5, Number(opts.duration || spec.duration || 1));
  const out = path.resolve(String(opts.out || ""));
  const source = sourcePath(spec);
  fs.mkdirSync(path.dirname(out), {recursive: true});

  const simpleFilters = simpleVideoFilters(spec, width, height, fps, duration);
  const complexFilters = simpleFilters ? "" : complexContainFilters(spec, width, height, fps, duration);

  let cmd;
  if (source && fs.existsSync(source)) {
    const isStill = /\.(png|jpe?g|webp|bmp)$/i.test(source);
    cmd = [
      "ffmpeg", "-y",
      ...(isStill ? ["-loop", "1", "-framerate", String(fps)] : ["-stream_loop", "-1"]),
      "-i", source,
      "-t", duration.toFixed(3),
      ...(simpleFilters ? ["-vf", simpleFilters] : ["-filter_complex", complexFilters, "-map", "[v]"]),
      "-c:v", "libx264",
      "-preset", "fast",
      "-pix_fmt", "yuv420p",
      "-r", String(fps),
      "-an",
      out,
    ];
  } else {
    cmd = [
      "ffmpeg", "-y",
      "-f", "lavfi",
      "-i", `color=c=0x000000:s=${width}x${height}:r=${fps}:d=${duration.toFixed(3)}`,
      "-t", duration.toFixed(3),
      "-vf", [
        `fps=${fps}`,
        ...accentFilters(spec, width, height, duration),
        ...presetImpactFilters(spec, width, height, duration),
        ...transitionFadeFilters(spec, duration),
        "format=yuv420p",
      ].join(","),
      "-c:v", "libx264",
      "-preset", "fast",
      "-pix_fmt", "yuv420p",
      "-r", String(fps),
      out,
    ];
  }

  const proc = spawnSync(cmd[0], cmd.slice(1), {encoding: "utf8"});
  if (proc.status !== 0 || !fs.existsSync(out)) {
    throw new Error((proc.stderr || proc.stdout || "ffmpeg render failed").slice(0, 1000));
  }
}

async function runRemotion(spec, opts) {
  if (!packageLoadable("@remotion/renderer") || !packageLoadable("@remotion/bundler")) {
    throw new Error("Remotion renderer or bundler package is not available");
  }
  const {bundle} = await import("@remotion/bundler");
  const {renderMedia, selectComposition} = await import("@remotion/renderer");
  const width = Number(opts.width || 1080);
  const height = Number(opts.height || 1920);
  const fps = Number(opts.fps || 30);
  const duration = Math.max(0.5, Number(opts.duration || spec.duration || 1));
  const out = path.resolve(String(opts.out || ""));
  fs.mkdirSync(path.dirname(out), {recursive: true});

  const entryPoint = path.join(rendererDir(), "remotion", "PipiMotionRoot.jsx");
  const input = remotionInputSpec(spec);
  const renderSpec = input.spec;
  const serveUrl = await bundle({entryPoint, publicDir: input.publicDir});
  const composition = await selectComposition({
    serveUrl,
    id: "PipiMotion",
    inputProps: {spec: renderSpec},
  });
  await renderMedia({
    composition: {
      ...composition,
      width,
      height,
      fps,
      durationInFrames: Math.max(1, Math.round(duration * fps)),
    },
    serveUrl,
    codec: "h264",
    outputLocation: out,
    inputProps: {spec: renderSpec},
    overwrite: true,
    muted: true,
  });
  if (!fs.existsSync(out)) {
    throw new Error("Remotion render did not create output");
  }
}

async function runRevideo(spec, opts) {
  if (!packageLoadable("@revideo/renderer")) {
    throw new Error("Revideo renderer package is not available");
  }
  if (!hasPackage("@revideo/2d") || !hasPackage("@revideo/vite-plugin")) {
    throw new Error("Revideo 2D or vite-plugin package is not available");
  }
  const {renderVideo} = await import("@revideo/renderer");
  const width = Number(opts.width || 1080);
  const height = Number(opts.height || 1920);
  const fps = Number(opts.fps || 30);
  const duration = Math.max(0.5, Number(opts.duration || spec.duration || 1));
  const out = path.resolve(String(opts.out || ""));
  const outputFile = path.basename(out);
  fs.mkdirSync(path.dirname(out), {recursive: true});
  const workDir = rendererDir();
  const outputFolder = fs.mkdtempSync(path.join(workDir, ".tmp-revideo-"));
  const outputFolderRelative = path.relative(workDir, outputFolder);

  const revideoPublicDir = path.join(workDir, "public");
  const input = publicInputSpec(spec, "revideo", revideoPublicDir);
  const prevCwd = process.cwd();
  process.chdir(workDir);
  try {
    const rendered = await renderVideo({
      projectFile: "./revideo/project.ts",
      variables: {
        spec: input.spec,
        width,
        height,
        fps,
        duration,
      },
      settings: {
        outDir: outputFolderRelative,
        outFile: outputFile,
        workers: 1,
        logProgress: false,
        projectSettings: {
          size: {x: width, y: height},
          range: [0, duration],
          background: "#000000",
          exporter: {name: "@revideo/core/wasm"},
        },
        viteBasePort: Number(opts.viteBasePort || 9800),
        viteConfig: {
          publicDir: revideoPublicDir,
          resolve: {
            alias: {
              "@revideo/renderer/lib/client/render": path.join(workDir, "node_modules", "@revideo", "renderer", "lib", "client", "render.js"),
              "@revideo/2d/jsx-dev-runtime": path.join(workDir, "node_modules", "@revideo", "2d", "lib", "jsx-dev-runtime.js"),
              "@revideo/2d/jsx-runtime": path.join(workDir, "node_modules", "@revideo", "2d", "lib", "jsx-runtime.js"),
            },
          },
        },
        puppeteer: {
          args: ["--no-sandbox", "--disable-setuid-sandbox", "--single-process"],
        },
      },
    });
    const renderedPath = path.resolve(workDir, rendered || path.join(outputFolderRelative, outputFile));
    if (fs.existsSync(renderedPath)) {
      fs.copyFileSync(renderedPath, out);
    }
  } finally {
    process.chdir(prevCwd);
    fs.rmSync(outputFolder, {recursive: true, force: true});
    if (input.publicDir) {
      fs.rmSync(input.publicDir, {recursive: true, force: true});
    }
    if (input.publicFile) {
      fs.rmSync(input.publicFile, {force: true});
    }
  }
  if (!fs.existsSync(out)) {
    throw new Error("Revideo render did not create output");
  }
}

async function runMotionCanvas() {
  throw new Error("Motion Canvas is installed but not wired as a headless PIPI renderer yet; use native/remotion/revideo for rendering");
}

function chooseProvider(requested) {
  const provider = String(requested || process.env.PIPI_MOTION_RENDERER_PROVIDER || "auto").toLowerCase();
  if (provider === "native" || provider === "ffmpeg") return "native";
  if (provider === "remotion" && packageLoadable("@remotion/renderer") && packageLoadable("@remotion/bundler")) return "remotion";
  if (provider === "revideo" && revideoAvailable()) return "revideo";
  if (["motion_canvas", "motion-canvas"].includes(provider) && hasPackage("@motion-canvas/core")) return "motion_canvas";
  if (provider === "auto") {
    if (revideoAvailable()) return "revideo";
    if (packageLoadable("@remotion/renderer") && packageLoadable("@remotion/bundler")) return "remotion";
  }
  return "native";
}

async function main() {
  const args = parseArgs(process.argv);
  if (args.doctor) {
    await doctor();
    return;
  }
  if (!args.spec || !args.out) {
    throw new Error("Usage: node render.mjs --spec spec.json --out out.mp4 --width 1080 --height 1920 --fps 30 --duration 3");
  }
  const spec = JSON.parse(fs.readFileSync(path.resolve(String(args.spec)), "utf8"));
  const provider = chooseProvider(args.provider);
  if (provider === "remotion") {
    try {
      await runRemotion(spec, args);
    } catch (error) {
      if (String(args.provider || "").toLowerCase() === "remotion") {
        throw error;
      }
      console.error(`[pipi-motion-renderer] remotion failed, falling back native: ${error?.message || error}`);
      runNative(spec, args);
    }
  } else if (provider === "revideo") {
    try {
      await runRevideo(spec, args);
    } catch (error) {
      if (String(args.provider || "").toLowerCase() === "revideo") {
        throw error;
      }
      console.error(`[pipi-motion-renderer] revideo failed, falling back native: ${error?.message || error}`);
      runNative(spec, args);
    }
  } else if (provider === "motion_canvas") {
    await runMotionCanvas(spec, args);
  } else {
    runNative(spec, args);
  }
  console.error(`[pipi-motion-renderer] provider=${provider} out=${args.out}`);
}

try {
  await main();
} catch (error) {
  console.error(error?.stack || String(error));
  process.exit(1);
}
