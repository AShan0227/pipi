# PIPI Module Slimming Plan

Date: 2026-05-22

## Product Direction

PIPI is an evidence-to-clip system, not a generic "make everything from text"
video generator.

The production chain should stay focused:

1. Gather real sources and usable media.
2. Index and slice media into action units.
3. Write a source-grounded script.
4. Bind every segment to real material.
5. Direct a timeline from those bindings.
6. Generate voice and subtitles from the same script clock.
7. Render real-material montage with optional overlay motion.
8. Run quality gates before publishing.

## Production Core

The `production_core` profile is the default formal path. It skips optional
exploration modules that slow down runs or add unstable behavior.

Enabled by default:

- `producer`
- `scout`
- `trend`
- `researcher`
- `material_scout`
- `material_indexer`
- `script_planner`
- `screenwriter`
- `script_editor`
- `hook_engineer`
- `material_curator`
- `material_backfill`
- `material_reindex`
- `material_recurator`
- `director`
- `quality_repair`
- `motion_prompt_planner`
- `motion_designer`
- `voice`
- `visual`
- `editor`
- `critic`
- `vision_critic`

Production rules:

- Real material is the main visual layer.
- Motion is an overlay on real material, not standalone text-card filler.
- Old `code_video`, `image_motion`, `html_anim`, and `animation` cards must not
  be used as production visuals.
- Missing material should be black or blocked by quality gates, not disguised as
  a generated card.
- Source audio remains optional and off by default.
- Publishing remains manual unless explicitly enabled.

## Refine Layer

The `refine` profile is for publish-polish runs.

Additional modules/capabilities:

- `asset_scout`
- `visual_treatment`
- `duo_conversation_planner` when dialogue mode is duo
- `audience`
- OpenCLIP and Chroma material memory
- Stronger motion overlay review

Use this when the production core output is already coherent and needs better
visual matching, stronger hooks, or a higher-quality publish pass.

## Experimental Layer

The `experimental` profile is for plugin-style research and should not be the
default production path.

Examples:

- ComfyUI concept visuals
- AI video providers
- Revideo / Motion Canvas / advanced Remotion experiments
- Publisher automation
- Feedback-learning experiments
- Multi-host formats

Anything in this layer must prove quality through scorecards before graduating
into `refine` or `production_core`.

## Legacy / Quarantine

These modules can remain as compatibility shims, but should not create visible
production cards:

- `code_video`
- `image_motion`
- free-form `html_anim`
- free-form `animation`
- old FFmpeg `motion_effects` HUD marks

If a run still shows low-quality text cards, the bug is usually upstream:
director or quality guards produced a legacy visual engine instead of a real
material binding or black hold.

