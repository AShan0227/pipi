# PIPI Animation Engineering Playbook

Updated: 2026-05-21

## Position

PIPI animation is not "turn narration into moving text". The animation layer
should be a reusable visual-communication layer that can be composed over real
footage, screenshots, charts, or blank inserts.

The animation output should normally be one of these:

- Transparent overlay material: ProRes 4444 `.mov` or alpha WebM.
- Insert b-roll material: short abstract motion scene without subtitles,
  titles, or PIPI frame.
- Source-attached enhancement: highlight, mask, magnifier, route, arrow, pulse,
  object outline, or transition bound to a real material region.

## Hard Rules

1. Do not use full sentences from the script as animation visuals.
2. Do not duplicate subtitles inside animation.
3. Do not bake the PIPI frame, bottom title, or subtitle area into standalone
   animation assets.
4. Do not use brand logos/icons unless the asset is explicitly licensed or
   manually approved.
5. Do not make a decorative card when the shot has real source material.
6. If a concept has no real material, generate a visual metaphor, not a text
   summary card.
7. Animations must be short, composable, and have clear entry/exit handles.
8. Animation prompt expansion must produce visual metaphors, motion language,
   layout intent, forbidden elements, and compositing role.

## Reference Distillation

From accessible 差评前沿部 / knowledge-video examples and public motion-tool
research, the useful pattern is not "pretty text". It is a layered language:

- Real material is the anchor: screenshots, product demos, webpages, people,
  tools, dashboards, phone/computer recordings.
- Animation explains relations: cause/effect, contrast, timeline, evidence,
  data flow, ownership, verification, uncertainty.
- Text is sparse: labels, numbers, small tags, not the narration itself.
- Motion is attached: arrows point to something, glow follows a region, masks
  reveal evidence, zoom targets a real UI area.
- Transitions are editorial: whip, light wipe, zoom-to-region, split reveal,
  blur cut, source-to-claim match cut.
- Abstract animation is a bridge, not a replacement for facts.

## Pattern Library

### 1. Evidence Highlight

Use when: source screenshot or document is available.

Inputs:

- source material path
- focus rectangle
- evidence type: number, claim, author, date, source logo, code block

Motion:

- dim whole source slightly
- draw highlight rectangle/underline
- short magnifier or punch-in
- optional arrow/dot that lands on evidence

Avoid:

- large explanatory text
- fake source card
- long hold over static screenshot

Renderer:

- Remotion overlay for alpha highlight
- FFmpeg final composite

### 2. Data Flow / Infrastructure Flow

Use when: script talks about deployment, model pipeline, API, platform,
workflow, compute, enterprise adoption.

Inputs:

- 2-5 nodes
- direction: left-to-right, radial, vertical stack
- color role: source, transform, output, risk

Motion:

- route lines draw-on
- particles travel along path
- nodes pulse at key beats
- end node locks or flashes

Avoid:

- writing node labels from full script
- treating it as a complete explainer slide

Renderer:

- Remotion or Motion Canvas
- transparent ProRes 4444 asset

### 3. Product / Force Orbit

Use when: multiple products/companies/models compete or converge.

Inputs:

- entities
- center concept
- force relation: competition, ecosystem, platform gravity

Motion:

- orbital rings
- collision pulse
- gravity pull toward center
- brief icon/shape if licensed

Avoid:

- unlicensed logos
- lonely icon pasted on a screenshot

Renderer:

- Remotion/Rive-style state motif
- transparent square or vertical overlay

### 4. Editorial Turn / Beam Wipe

Use when: the narration pivots from "surface" to "real point", or from evidence
to judgement.

Inputs:

- previous shot role
- next shot role
- turn intensity: soft, medium, hard

Motion:

- diagonal light wipe
- fast streaks
- one-frame impact flash
- optional short glitch only if story tone fits

Avoid:

- random shake on original material
- heavy full-screen visual effects over evidence

Renderer:

- Revideo transitions when available
- Remotion alpha overlay or FFmpeg xfade fallback

### 5. Verification Chain

Use when: provenance, watermark, trust, source chain, copyright, or claim
lineage is discussed.

Inputs:

- states: generate -> mark -> verify -> trace
- confidence/risk state

Motion:

- chain nodes connect
- one node turns red/yellow/green
- hash-like particles or stamp animation
- optional lock/check icon from licensed source

Avoid:

- explaining the whole policy as text

Renderer:

- Motion Canvas for timed explainer
- Remotion overlay for production default

### 6. Atmosphere / Emotional Particle Layer

Use when: real material is strong but needs rhythm, texture, or transition.

Inputs:

- mood: tense, futuristic, calm, noisy, investigative
- density
- color palette

Motion:

- subtle particles
- drifting depth field
- low-opacity wave/line texture

Avoid:

- masking the evidence
- being used as factual substitute

Renderer:

- Remotion alpha overlay
- Lottie/Rive imported asset when licensed

## Prompt Expansion Contract

The animation prompt writer must output this shape:

```json
{
  "visual_metaphor": "infrastructure signals moving across a system backbone",
  "motion_language": ["curved signal routes", "glowing nodes", "parallax flow"],
  "compositing_role": "transparent_overlay_material",
  "target_material_role": "real_footage|screenshot|blank_insert",
  "forbidden": [
    "full sentence on screen",
    "subtitle duplication",
    "PIPI frame",
    "decorative text card"
  ],
  "renderer": "remotion|revideo|motion_canvas",
  "output_format": "prores_4444_mov"
}
```

## Tool Mapping

- Remotion: production overlay renderer; output alpha-capable materials and
  reusable React templates.
- Revideo: scene transitions and programmatic video templates; especially
  fade/slide/zoom transition grammar.
- Motion Canvas: voice-synchronized vector explainers and timed source-region
  callouts.
- Rive: reusable state-machine animation assets where designer-authored
  interactions are needed.
- Lottie: licensed lightweight icon/micro-animation imports.
- FFmpeg: final compositing, alpha overlay, timing, and encoding.

## Current PIPI Implementation

Implemented:

- `scripts/build_motion_overlay_assets.py`
- `style/motion_renderer/render_overlay_asset.mjs`
- `style/motion_renderer/remotion/PipiOverlayAssetRoot.jsx`
- Transparent ProRes 4444 overlay asset output.
- Manifest records `visual_metaphor`, `motion_language`, `forbidden`, source
  segment IDs, dimensions, duration, and compositing role.

Deprecated:

- Python/Pillow full-screen animation preview.
- Remotion full-screen script animation lane.
- Text-card animation based on narration lines.

Next:

- Add licensed SVG/icon ingestion from Iconify/SVG Repo/Lottie/Rive.
- Add source-attached overlays with focus rectangles from screenshots/video
  frames.
- Split overlay assets into per-shot candidates and let director choose them
  like b-roll.
- Add quality gate: reject animation asset if screen text ratio is too high.
