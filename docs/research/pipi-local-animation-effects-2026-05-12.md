# PIPI Local Animation and Effects Options

Date: 2026-05-12

This note focuses on local/open-source animation and effects systems that can
improve PIPI's current visual pipeline for screenshots, web captures, fetched
videos, source cards, and data explainers.

## Current PIPI Gap

PIPI already has useful pieces:

- `expression/visual/animation.py`: matplotlib-driven data animation.
- `expression/visual/html_anim.py`: local HTML/Canvas animation templates.
- `expression/visual/code_video.py`: static/structured information cards.
- `expression/visual/screenshot.py`: source/page capture.
- `rendering/timeline.py`: FFmpeg-based assembly.

The missing layer is not "animation exists or not." The missing layer is a
unified motion/effects contract for real materials:

- screenshot zoom, pan, crop, spotlight, blur, callout, cursor path
- source page region highlight and evidence reveal
- fetched video reframing, punch-in, freeze, marker overlay, masked cutout
- consistent transitions between screenshot, data card, quote card, and clip
- reusable branded motion presets that the director can request explicitly

## Strongest Candidates

| Tool | Type | Local deploy | Best for PIPI | Integration fit |
| --- | --- | --- | --- | --- |
| [Motion Canvas](https://motioncanvas.io/docs/) | TypeScript Canvas animation system | Yes | Explainable vector animation, synchronized with voice-over, screenshot callouts, diagrams | Very high |
| [Revideo](https://docs.re.video/) | Motion Canvas fork for programmatic video editing | Yes | API-driven templates, dynamic inputs, video/audio elements, preview and render | High, but younger |
| [Remotion](https://www.remotion.dev/) | React-to-video framework | Yes | Rich web/CSS/SVG animation, templates, captions, editor surface | High, but license/commercial terms need review |
| [FFmpeg filters](https://ffmpeg.org/ffmpeg-filters.html) | CLI video effects/compositing | Already local | Crop, zoompan, overlay, drawbox, xfade, blur, color, concat | Immediate |
| [MoviePy](https://pypi.org/project/moviepy/) | Python video compositing library | Already dependency | Python-native layer compositing and custom effects | Medium |
| [Lottie / lottie-web](https://github.com/airbnb/lottie-web) | Vector animation playback | Yes | Reusable icon/motion accents, loaders, arrows, stickers, emphasis marks | Medium-high |
| [Blender](https://docs.blender.org/manual/en/latest/advanced/command_line/render.html) | 3D/compositing/video render suite | Yes | 3D screenshot walls, parallax scenes, advanced compositing | High impact, heavier |
| [Manim](https://docs.manim.community/en/stable/) | Python programmatic animation | Yes | Technical diagrams, algorithm explainers, math/AI architecture visuals | Medium |
| [Kdenlive / MLT](https://kdenlive.org/) | GUI editor and multimedia framework | Yes | Manual review/editing and mature transitions/effects | Lower for automation |
| [SAM 2](https://ai.meta.com/research/sam2/) | Image/video segmentation model | Yes | Video object selection, masking, foreground/background effects | High for advanced VFX |
| [MatAnyone](https://github.com/pq-yang/MatAnyone) | Video matting | Yes | Stable cutouts of people/objects in fetched video | Medium-high |
| [Video Depth Anything](https://github.com/DepthAnything/Video-Depth-Anything) | Video depth estimation | Yes | 2.5D parallax from stills/video, depth-aware blur/zoom | Medium-high |
| [RIFE](https://github.com/megvii-research/ECCV2022-RIFE) | Frame interpolation | Yes | Smoother slow motion and generated transition frames | Medium |

## Best Fit Ranking

### 1. FFmpeg Motion Presets First

PIPI already depends on FFmpeg through `imageio-ffmpeg` and uses FFmpeg for
timeline assembly. The fastest improvement is to add a `motion_effects.py`
module that turns a still screenshot or short video into a polished shot:

- `screenshot_punch_in`: crop to source region, ease zoom, sharpen slightly.
- `evidence_spotlight`: darken background, draw animated box around claim.
- `scroll_reveal`: simulate vertical page scroll over a tall screenshot.
- `freeze_callout`: freeze video frame, add arrow/box/source label.
- `split_compare`: two screenshots side-by-side with animated divider.
- `source_to_takeaway`: source screenshot fades into branded takeaway card.

This is the least risky route because it fits the current Python/FFmpeg
pipeline and can be added without Node.js.

### 2. Motion Canvas as the Main Motion-Graphics Layer

Motion Canvas is the best external conceptual fit. It is designed for
informative vector animations, syncs naturally with voice-over, has a preview
editor, and uses TypeScript generator functions for deterministic movement.

For PIPI, it would become the renderer for a richer `VisualSpec`:

```json
{
  "visual_spec": "pipi.motion.v1",
  "component": "screenshot_callout",
  "source_image": "data/runs/.../source.png",
  "focus_rect": [120, 480, 820, 260],
  "callout": "真正关键的是这行",
  "motion": "punch_in_spotlight",
  "duration": 4.2
}
```

Why it fits:

- screenshot/image/video can be canvas layers
- arrows, boxes, masks, text, graphs, and transitions are native shapes
- deterministic frame-based render makes QA easier
- the output can be image sequence or MP4 and then enter existing FFmpeg concat

### 3. Revideo if PIPI Wants Programmatic Video Editing APIs

Revideo is a Motion Canvas fork that turns the standalone animation model into a
library and exposes function-call rendering. It is more directly aligned with
"PIPI calls a renderer with dynamic input and gets an MP4." It also supports
video/audio elements and browser preview.

Use it if PIPI wants a separate Node service:

- Python writes `motion_spec.json`.
- Node service renders Motion/Revideo templates.
- PIPI ingests the MP4 as a normal shot asset.

### 4. Remotion if PIPI Wants a Web/React Creative Surface

Remotion is powerful for React/CSS/SVG motion graphics and editor surfaces. It
is especially attractive if the future creator cockpit becomes React-heavy.

Main caution: Remotion is not a simple permissive OSS dependency for every
commercial/team situation. Before building core PIPI rendering around it, review
the current license and pricing terms. For solo/local experimentation it is
excellent; for productized automation it needs a licensing decision.

### 5. AI-Assisted VFX Layer Later

SAM 2, MatAnyone, Video Depth Anything, and RIFE are useful but should come
after deterministic effects. They solve heavier VFX tasks:

- isolate a person/object from fetched video
- blur or darken background while preserving subject
- generate depth maps for 2.5D parallax
- smooth slow motion or transition frames

These can visibly improve quality, but they introduce model downloads, GPU
dependency, latency, and more failure modes.

## Proposed PIPI Architecture

```mermaid
flowchart TD
  A["director creates Shot"] --> B["VisualSpec / MotionSpec"]
  B --> C{"engine"}
  C --> D["ffmpeg_motion: screenshots/videos"]
  C --> E["html_anim: simple cards"]
  C --> F["motion_canvas/revideo: advanced templates"]
  C --> G["animation.py: charts"]
  C --> H["ai_vfx: SAM2/depth/matting"]
  D --> I["shot mp4"]
  E --> I
  F --> I
  G --> I
  H --> I
  I --> J["rendering/timeline.py"]
```

## Concrete Integration Plan

### Phase 1: Add Deterministic Screenshot/Video Effects

Add a new local engine:

- `expression/visual/motion_effects.py`
- visual engine names: `screenshot_motion`, `video_effect`, `source_callout`
- input: `Shot.visual_prompt` as `pipi.motion.v1` JSON
- output: MP4, same as all current visual engines

Initial presets:

- `ken_burns_source`
- `spotlight_rect`
- `cursor_path`
- `drawbox_claim`
- `scroll_page`
- `freeze_frame_callout`
- `split_screen_compare`
- `source_card_transition`

This likely gives the biggest immediate perceived quality jump.

### Phase 2: Extend VisualSpec

Current `core/visual_spec.py` has card components but no motion vocabulary.
Add a parallel schema rather than overloading existing fields:

- `MotionSpec`
- `motion_preset`
- `source_asset`
- `focus_rect`
- `keyframes`
- `callouts`
- `mask`
- `transition_in`
- `transition_out`

Keep it JSON-serializable inside `Shot.visual_prompt`, matching the current
VisualSpec pattern.

### Phase 3: Optional Node Renderer

Add Motion Canvas or Revideo as an optional renderer, not a required dependency:

- `tools/motion-renderer/package.json`
- `tools/motion-renderer/src/templates/*.tsx`
- Python calls `node tools/motion-renderer/render.js motion_spec.json out.mp4`

Use this only for shots where FFmpeg presets are too limited:

- animated flow diagrams
- source page plus callout plus graph in one scene
- multi-layer editorial explainers
- repeated branded transitions

### Phase 4: AI VFX Lab

Add optional local GPU tools behind feature flags:

- SAM 2 for object masks.
- MatAnyone for stable video matting.
- Video Depth Anything for parallax and depth blur.
- RIFE for interpolation.

These should never be the default path for normal source screenshots.

## What I Would Not Do Yet

- Do not replace `rendering/timeline.py` with Kdenlive/MLT/Blender.
- Do not make Remotion mandatory until licensing and Node runtime posture are
  decided.
- Do not use generative video models for source screenshots; they reduce trust.
- Do not make every shot a heavy AI VFX job. Most PIPI shots need editorial
  motion, not synthetic footage.

## Recommended Next Move

Implement `motion_effects.py` first. It can upgrade screenshots and fetched
clips immediately while preserving PIPI's current Python-first architecture.

The first valuable demo should be:

1. Take one captured webpage screenshot.
2. Animate a 4-second punch-in to the claim region.
3. Draw a timed highlight rectangle and short callout.
4. Fade into a `takeaway_card`.
5. Feed the resulting MP4 into the existing timeline composer.

That one demo would prove the missing layer.
