# PIPI Motion Renderer

This directory is the local renderer adapter for `pipi.motion.v1` MotionSpec.

Default production animation should be rendered by the Remotion/Revideo/Motion
Canvas family of backends, with FFmpeg only used for stable material compositing
and lightweight transitions. Do not add standalone Pillow/OpenCV animation
preview scripts back into the pipeline; they are too easy to drift away from the
MotionSpec contract and create low-quality one-off visuals.

Important: PIPI animation is not a second subtitle renderer. Animation prompts
must expand narration into visual metaphors, motifs, rhythm and reusable overlay
assets. They must not copy long script lines into screen text. The preferred
output for reusable animation is a transparent overlay material:

```bash
python scripts/build_motion_overlay_assets.py \
  --state data/runs/<run_id>/state_publisher.json \
  --out-dir data/runs/<run_id>/overlay_assets \
  --count 5

node style/motion_renderer/render_overlay_asset.mjs \
  --spec data/runs/<run_id>/overlay_assets/01_network_flow.json \
  --out data/runs/<run_id>/overlay_assets/01_network_flow.mov \
  --preview-out data/runs/<run_id>/overlay_assets/01_network_flow.preview.mp4
```

Overlay assets use ProRes 4444 alpha (`.mov`) so they can be composited over
real footage, screenshots, or a future packaging layer without baking in PIPI
frames, subtitles, or bottom titles.

The same CLI contract can be rendered by the Remotion and Revideo backends:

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

- `remotion`: React-based `pipi.motion.v1` template backend. It is available
  when `@remotion/renderer` and `@remotion/bundler` are installed, and can be
  selected with `--provider remotion`. Use this first for PIPI's branded frame,
  title area, subtitle-safe overlays, callouts, and source-aware graphic layers.
- `revideo`: Vite-based parameterized video template backend. It is available
  when `@revideo/renderer`, `@revideo/2d`, `@revideo/vite-plugin`, and
  `@revideo/ui` are installed, and can be selected with `--provider revideo`.
  Use this for reusable programmatic templates and timeline-driven overlays.
- `motion_canvas`: installed as a future voice-synchronized explainer backend,
  but it is not a production renderer yet. It needs a dedicated Vite/exporter
  wrapper before PIPI can call it headlessly.
- `native`: stable FFmpeg overlays and fade handles for real material. Keep it
  as a compositing fallback, not as the main creative animation renderer.

PIPI currently keeps `native` as the production default for speed and stability.
Use `remotion` or `revideo` explicitly when testing richer template animation.
With `provider: auto`, PIPI now prefers Revideo when its packages are available,
then Remotion, then the native FFmpeg fallback.

Animation assets:

- Prefer free/open SVG sources with per-asset license metadata, such as
  Iconify, Simple Icons, SVG Repo, Wikimedia Commons, and official press kits.
- Brand logos are never auto-approved for publish. They must enter through
  `asset_scout.manual_assets` with `license_status: manual_approved`.
- Store source URL, license name, author/owner, and attribution text beside each
  downloaded icon or graphic asset.

Short-video presets currently handled by the renderer:

- `cold_open_flash`: opening flash, impact bar, fast keyword reveal.
- `number_hit`: metric/number pop with short accent flashes.
- `scan_reveal` / `source_scan`: source screenshot scan line and punch-in.
- `opinion_whip`: judgement or reversal beat with whip-style accents.
- `takeaway_hit` / `takeaway_pulse`: final phrase pulse for conclusions.
- `network_flow`: transparent infrastructure signal routes.
- `orbit_cluster`: transparent orbiting node/energy-ring motif.
- `evidence_glow`: transparent source/evidence highlight motif.
- `beam_transition`: transparent diagonal light wipe/turn transition.
- `particle_sweep`: transparent particle atmosphere/field motif.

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
