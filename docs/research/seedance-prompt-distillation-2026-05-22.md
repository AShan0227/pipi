# Seedance Prompt Distillation

Date: 2026-05-22

This note records the prompt-engineering ideas distilled into
`expression/visual/seedance_prompt.py`. It is intentionally provider-neutral
enough to survive Seedance, Dreamina, Wan, Hunyuan, and local open models.

## Sources Reviewed

- Wan2.2 / Wan2.1 prompt extension: add cinematic elements while preserving the
  original subject and action; choose only useful lighting/camera/composition
  details; fall back to the original prompt if extension fails.
- HunyuanVideo 1.5 prompt rewriting: organize from subject and scene to
  chronological action, environment, camera, lighting, style, then final
  validation; keep user-specified camera/counts; fit the action into the clip
  duration; review physics and deformation risks.
- LTX-Video prompt guide: write a single flowing paragraph, start with action,
  describe movement, object appearance, environment, camera, lighting, and
  sudden changes, while keeping the prompt under a practical word budget.
- CogVideoX guidance: long English prompts match training distribution better
  than terse user inputs; prompt optimization materially affects quality.
- Open-Sora: prompt refinement and motion-score conditioning show that motion
  intensity should be explicit, not left implicit.
- VPO / RAPO / Prompt-A-Video research: a prompt optimizer should preserve
  intent, improve alignment and safety, and be evaluated with text-level and
  video-level feedback rather than only making prompts longer.
- VBench / Video-Bench style evaluation: useful prompt plans should expose
  dimensions related to motion smoothness, subject/background consistency,
  aesthetic quality, imaging quality, and instruction alignment.

## Stable V2 Rules

1. Preserve director intent first. Do not invent new main subjects, evidence,
   logos, screenshots, or UI.
2. Convert abstract narration into a visual metaphor with a clear scene type:
   workflow, data, product, market, closing, or concept.
3. Use a one-shot video grammar: source idea, scene, temporal arc, motion,
   camera, lighting, composition, style, constraints.
4. Make time explicit. Seedance 1.5 is treated as a 5-12 second generator, so
   actions must complete inside one short continuous shot.
5. Respect camera instructions already written by the director; otherwise pick
   a conservative slow push, pull, orbit, or product-demo move.
6. Keep subtitle responsibility outside Seedance. The generated video should
   leave lower-third space and avoid generated text because Pipi burns subtitles
   later from the TTS timeline.
7. Add risk controls for brand/IP, generated text, human anatomy, and literal
   data/chart requests.
8. Prefer generic physical metaphors to fake screenshots or fake interfaces.
9. If the director already gives a detailed prompt with camera, motion, and
   lighting, append controls instead of rewriting the whole prompt.
10. Keep a traceable `SeedancePromptPlan` so failed or weird generations can be
    debugged from `state.decisions`.

## Why This Fits Pipi

Pipi already separates factual material from conceptual bridge shots. Seedance
should only fill the latter. The prompt module therefore optimizes for silent
B-roll under Chinese podcast narration, while the timeline, TTS, subtitles, and
real source material remain the authority for facts and timing.
