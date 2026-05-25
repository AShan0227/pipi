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

function existingLocalPath(raw) {
  const value = String(raw || "").trim();
  if (!value || /^(https?:|data:|blob:)/i.test(value)) return "";
  const abs = path.resolve(value.replace(/^file:\/\//i, ""));
  return fs.existsSync(abs) ? abs : "";
}

function publicSlug(value, fallback) {
  const slug = String(value || "")
    .toLowerCase()
    .replace(/[^a-z0-9._-]+/g, "-")
    .replace(/-{2,}/g, "-")
    .replace(/^[-_.]+|[-_.]+$/g, "");
  return slug || fallback;
}

function copyPublicAsset(raw, tempDir, nameHint, {leadingSlash = false, unique = false} = {}) {
  const abs = existingLocalPath(raw);
  if (!abs) return null;
  const ext = path.extname(abs) || ".bin";
  const suffix = unique ? `-${process.pid}-${Date.now()}-${Math.random().toString(16).slice(2)}` : "";
  const publicName = `${publicSlug(nameHint, "asset")}${suffix}${ext}`;
  const publicPath = path.join(tempDir, publicName);
  fs.copyFileSync(abs, publicPath);
  return {
    path: leadingSlash ? `/${publicName}` : publicName,
    file: publicPath,
  };
}

function materializeAssetLayers(next, tempDir, {leadingSlash = false, unique = false} = {}) {
  const files = [];
  if (!Array.isArray(next.asset_layers)) return files;
  next.asset_layers = next.asset_layers.map((layer, index) => {
    if (!layer || typeof layer !== "object") return layer;
    const raw = String(layer.path || layer.local_path || "").trim();
    const copied = copyPublicAsset(raw, tempDir, `pipi-layer-${index}-${layer.id || layer.asset_id || layer.type}`, {leadingSlash, unique});
    if (!copied) return layer;
    files.push(copied.file);
    return {
      ...layer,
      path: copied.path,
      static_file: true,
    };
  });
  return files;
}

function remotionInputSpec(spec) {
  const next = JSON.parse(JSON.stringify(spec || {}));
  const source = next.source_asset || {};
  const raw = String(source.path || source.local_path || "").trim();
  let tempDir = null;
  const files = [];
  if (raw && existingLocalPath(raw)) {
    tempDir = fs.mkdtempSync(path.join("/tmp", "pipi-remotion-public-"));
    const copied = copyPublicAsset(raw, tempDir, "pipi-source");
    if (copied) {
      files.push(copied.file);
      next.source_asset = {
        ...source,
        path: copied.path,
        static_file: true,
      };
    }
  }
  const hasLayerPaths = Array.isArray(next.asset_layers) && next.asset_layers.some((layer) => existingLocalPath(layer?.path || layer?.local_path));
  if (hasLayerPaths && !tempDir) {
    tempDir = fs.mkdtempSync(path.join("/tmp", "pipi-remotion-public-"));
  }
  if (tempDir) {
    files.push(...materializeAssetLayers(next, tempDir));
  }
  return {spec: next, publicDir: tempDir};
}

function publicInputSpec(spec, prefix, publicRoot = null) {
  const next = JSON.parse(JSON.stringify(spec || {}));
  const source = next.source_asset || {};
  const raw = String(source.path || source.local_path || "").trim();
  const hasSource = raw && existingLocalPath(raw);
  const hasLayerPaths = Array.isArray(next.asset_layers) && next.asset_layers.some((layer) => existingLocalPath(layer?.path || layer?.local_path));
  if (!hasSource && !hasLayerPaths) {
    return {spec: next, publicDir: null, publicFile: null, publicFiles: []};
  }
  const tempDir = publicRoot || fs.mkdtempSync(path.join("/tmp", `pipi-${prefix}-public-`));
  const unique = Boolean(publicRoot);
  const publicFiles = [];
  fs.mkdirSync(tempDir, {recursive: true});
  if (hasSource) {
    const copied = copyPublicAsset(raw, tempDir, "pipi-source", {leadingSlash: true, unique});
    if (copied) {
      publicFiles.push(copied.file);
      next.source_asset = {
        ...source,
        path: copied.path,
        static_file: true,
      };
    }
  }
  publicFiles.push(...materializeAssetLayers(next, tempDir, {leadingSlash: true, unique}));
  return {
    spec: next,
    publicDir: publicRoot ? null : tempDir,
    publicFile: publicRoot ? publicFiles[0] || null : null,
    publicFiles: publicRoot ? publicFiles : [],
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

function layerMode(spec, opts) {
  return String(opts?.["layer-mode"] || spec?.render_mode || spec?.layer_mode || "").trim().toLowerCase();
}

function isOverlaySourceMode(spec, opts) {
  return ["overlay", "overlay_source", "source_overlay"].includes(layerMode(spec, opts));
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

function stableMaterialFilters(width, height, fps) {
  return [
    `fps=${fps}`,
    `scale=${width}:${height}:force_original_aspect_ratio=decrease`,
    `pad=${width}:${height}:(ow-iw)/2:(oh-ih)/2:color=0x000000`,
    "setsar=1",
  ];
}

function overlayFilters(spec, width, height, duration) {
  return [
    ...accentFilters(spec, width, height, duration),
    ...presetImpactFilters(spec, width, height, duration),
  ];
}

function stableSourceOverlayFilters(spec, width, height, fps, duration) {
  return [
    ...stableMaterialFilters(width, height, fps),
    ...overlayFilters(spec, width, height, duration),
    "format=yuv420p",
  ].join(",");
}

function accentFilters(spec, width, height, duration) {
  return [];
}

function presetImpactFilters(spec, width, height, duration) {
  return [];
}

function coverScaleCropFilters(spec, width, height, fps, duration) {
  // Keep captured/source media stable. Motion polish belongs to the overlay
  // layer; moving the underlying evidence creates visible jitter and makes
  // screenshots harder to inspect.
  const scaleW = width;
  const scaleH = height;
  let x = `(in_w-${width})/2`;
  let y = `(in_h-${height})/2`;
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
  const bgFilters = [
    ...coverScaleCropFilters({...spec, camera_motion: "none"}, width, height, fps, duration),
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

  const overlayMode = isOverlaySourceMode(spec, opts);
  const simpleFilters = overlayMode
    ? stableSourceOverlayFilters(spec, width, height, fps, duration)
    : simpleVideoFilters(spec, width, height, fps, duration);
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
      "-vf", [`fps=${fps}`, "format=yuv420p"].join(","),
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
  if (isOverlaySourceMode(spec, opts)) {
    renderSpec.render_mode = "overlay_source";
    renderSpec.camera_motion = "none";
  }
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
    const cleanupFiles = new Set([...(Array.isArray(input.publicFiles) ? input.publicFiles : []), input.publicFile].filter(Boolean));
    for (const file of cleanupFiles) {
      fs.rmSync(file, {force: true});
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
