# PIPI Motion Renderer

This directory is the local renderer adapter for `pipi.motion.v1` MotionSpec.

Default provider is `native`, implemented with FFmpeg and no paid API. The same
CLI contract can also be rendered by the Remotion and Revideo backends:

```bash
node style/motion_renderer/render.mjs \
  --spec shot.motion.json \
  --out shot.motion.mp4 \
  --width 1080 \
  --height 1920 \
  --fps 30 \
  --duration 3.0
```

Provider priority:

- `native`: stable FFmpeg overlays and fade handles for real material.
- `remotion`: React-based `pipi.motion.v1` template backend. It is available
  when `@remotion/renderer` and `@remotion/bundler` are installed, and can be
  selected with `--provider remotion`.
- `revideo`: Vite-based parameterized video template backend. It is available
  when `@revideo/renderer`, `@revideo/2d`, `@revideo/vite-plugin`, and
  `@revideo/ui` are installed, and can be selected with `--provider revideo`.
- `motion_canvas`: installed as a future voice-synchronized explainer backend,
  but it is not a production renderer yet. It needs a dedicated Vite/exporter
  wrapper before PIPI can call it headlessly.

PIPI currently keeps `native` as the production default for speed and stability.
Use `remotion` or `revideo` explicitly when testing richer template animation.
With `provider: auto`, PIPI now prefers Revideo when its packages are available,
then Remotion, then the native FFmpeg fallback.

Short-video presets currently handled by the local renderer:

- `cold_open_flash`: opening flash, impact bar, fast keyword reveal.
- `number_hit`: metric/number pop with short accent flashes.
- `scan_reveal` / `source_scan`: source screenshot scan line and punch-in.
- `opinion_whip`: judgement or reversal beat with whip-style accents.
- `takeaway_hit` / `takeaway_pulse`: final phrase pulse for conclusions.

```bash
node style/motion_renderer/render.mjs \
  --spec shot.motion.json \
  --out shot.remotion.mp4 \
  --width 1080 \
  --height 1920 \
  --fps 30 \
  --duration 3.0 \
  --provider remotion
```

```bash
node style/motion_renderer/render.mjs \
  --spec shot.motion.json \
  --out shot.revideo.mp4 \
  --width 1080 \
  --height 1920 \
  --fps 30 \
  --duration 3.0 \
  --provider revideo
```

Run a health check with:

```bash
npm --prefix style/motion_renderer run doctor
```
