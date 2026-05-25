#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import {spawnSync} from "node:child_process";
import {fileURLToPath} from "node:url";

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

function rendererDir() {
  return path.dirname(fileURLToPath(import.meta.url));
}

function readJson(file) {
  return JSON.parse(fs.readFileSync(path.resolve(String(file)), "utf8"));
}

function previewVideo({source, out, width, height, fps, duration}) {
  const proc = spawnSync("ffmpeg", [
    "-y",
    "-hide_banner",
    "-loglevel",
    "error",
    "-f",
    "lavfi",
    "-i",
    `color=c=0x061015:s=${width}x${height}:r=${fps}:d=${duration}`,
    "-i",
    source,
    "-filter_complex",
    "[0:v][1:v]overlay=format=auto,format=yuv420p[v]",
    "-map",
    "[v]",
    "-c:v",
    "libx264",
    "-preset",
    "fast",
    "-pix_fmt",
    "yuv420p",
    out,
  ], {encoding: "utf8"});
  if (proc.status !== 0 || !fs.existsSync(out)) {
    throw new Error((proc.stderr || proc.stdout || "ffmpeg preview failed").slice(0, 1000));
  }
}

async function render(spec, args) {
  const {bundle} = await import("@remotion/bundler");
  const {renderMedia, selectComposition} = await import("@remotion/renderer");
  const width = Number(args.width || spec.width || 1080);
  const height = Number(args.height || spec.height || 1080);
  const fps = Number(args.fps || spec.fps || 30);
  const duration = Math.max(0.5, Number(args.duration || spec.duration || 3));
  const out = path.resolve(String(args.out || ""));
  fs.mkdirSync(path.dirname(out), {recursive: true});

  const entryPoint = path.join(rendererDir(), "remotion", "PipiOverlayAssetRoot.jsx");
  const serveUrl = await bundle({entryPoint});
  const composition = await selectComposition({
    serveUrl,
    id: "PipiOverlayAsset",
    inputProps: {spec},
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
    codec: "prores",
    proResProfile: "4444",
    pixelFormat: "yuva444p10le",
    imageFormat: "png",
    outputLocation: out,
    inputProps: {spec},
    overwrite: true,
    muted: true,
    logLevel: "warn",
  });
  if (!fs.existsSync(out)) {
    throw new Error("Remotion overlay render did not create output");
  }
  if (args["preview-out"]) {
    previewVideo({
      source: out,
      out: path.resolve(String(args["preview-out"])),
      width,
      height,
      fps,
      duration,
    });
  }
  return out;
}

async function main() {
  const args = parseArgs(process.argv);
  if (!args.spec || !args.out) {
    throw new Error("Usage: node render_overlay_asset.mjs --spec spec.json --out overlay.mov [--preview-out overlay_preview.mp4]");
  }
  const spec = readJson(args.spec);
  if (String(args.out).toLowerCase().endsWith(".mp4")) {
    throw new Error("Transparent overlay assets should be .mov ProRes 4444 or another alpha-capable format, not mp4");
  }
  const out = await render(spec, args);
  console.error(`[pipi-overlay-asset] provider=remotion alpha=prores4444 out=${out}`);
}

try {
  await main();
} catch (error) {
  console.error(error?.stack || String(error));
  process.exit(1);
}
