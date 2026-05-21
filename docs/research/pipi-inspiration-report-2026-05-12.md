# PIPI Inspiration Research Report

Date: 2026-05-12

This report turns the external scan into product and engineering moves for PIPI.
The raw research pool was collected with parallel subagents across papers, open
source projects, mature product/engineering cases, and videos.

## Scope

Collected records so far:

- Papers and technical reports: 100+ usable records, grouped into podcast information access, recommendation/search, speech/audio, LLM agents/RAG, creative writing, video generation, evaluation, and education technology.
- Open source projects: 50+ records across podcast hosting, transcription, diarization, RAG/search, analytics, video generation/editing, subtitles, workflow automation, and publishing.
- Mature product and engineering cases: 50 records across Spotify, YouTube, TikTok, Netflix, Apple Podcasts, Substack, Notion, Figma, Slack, Discord, Duolingo, Stripe, Canva, Adobe, Shopify, GitHub, Pinterest, Airbnb, LinkedIn, Uber, DoorDash, Google SRE, and others.
- Video resources: 360+ public videos, courses, webinars, conference talks, and tutorials collected; a compact high-signal seed list is preserved in `pipi-research-index-2026-05-12.md`.
- Cross-industry fusion: 50 structured ledger records added in `pipi-cross-industry-fusion-2026-05-12.md` and `pipi-inspiration-ledger-2026-05-12.jsonl`, covering healthcare, finance, logistics, commerce, newsroom AI, industrial digital twins, education, observability, semantic metrics, and short-video recommendation systems.

## PIPI Fit

The active project is `/Users/sylvan/Documents/Playground/播客-runtime-refactor`.
It is already a production runtime, not just a script generator:

- `core/studio.py` orchestrates a LangGraph pipeline.
- `core/state.py` is the shared `PipiState`.
- `core/runtime/` records manifests, events, runtime profiles, metrics, gates, and reuse.
- `core/product/` already converts runtime evidence into design, supervision, optimization, experiments, feedback, and human interventions.
- `feedback/platform.py` has the first platform feedback ledger, but real feedback records are still empty.
- `evals/` and `quality/scorecard.py` already provide a place to turn outside lessons into measurable gates.
- `expression/voice/`, `expression/visual/`, `rendering/`, and `agents/director.py` are the right places for audio/video improvements.

This means the best integration path is not a rewrite. PIPI should absorb the
research as runtime-visible mechanisms: artifacts, gates, metrics, experiments,
and playbooks.

## Core Patterns

1. **Move the atomic unit from episode to segment**
   Podcast papers, TREC Podcast Track, PodSumm, grounded podcast summarization,
   YouTube recommendations, ColBERT, SPLADE, CLAP, and CLaMR all point to the
   same thing: long audio becomes useful when it is indexed at segment, claim,
   speaker turn, quote, and highlight level.

2. **Separate recall, ranking, and explanation**
   YouTube, TikTok, Netflix, Spotify, Airbnb, Etsy, Pinterest, and Instacart all
   avoid a single magic recommendation model. They use multi-stage systems:
   candidate generation, ranking, diversity, safety, and explanation. PIPI can
   start with rules plus embeddings and still use this architecture.

3. **Make every AI output evidence-backed**
   Self-RAG, Corrective RAG, RAGAS, grounded summarization, NotebookLM, Adobe
   Content Credentials, and PIPI's existing `decision_trace.json` all argue for
   the same contract: every claim should know which source, quote, audio segment,
   or asset supports it.

4. **Turn the multi-agent pipeline into an artifact factory**
   MetaGPT, AutoGen, ChatDev, DSPy, Agent-as-a-Judge, and PIPI's runtime spine
   all reward stable phase outputs. Each agent should write a typed artifact:
   research pack, material pack, script plan, script, audience predictions,
   hook edits, storyboard, audio report, visual report, eval report.

5. **Treat creators as operators, not button clickers**
   Canva, Shopify Magic, GitHub Copilot, Grammarly, Descript-style workflows,
   Castopod, HarborFM, Podverse, Apple Podcasts Analytics, and Substack show that
   creators need a cockpit: suggestions appear where they edit, publish, inspect
   metrics, and decide what to improve.

6. **Use audio-native quality gates**
   Speech papers such as DiarizationLM, Sortformer, PixIT, DNSMOS, NISQA,
   SpeechBERTScore, and contextual TTS evaluation make a strong case that PIPI's
   quality system should score speaker attribution, timing drift, noise, speech
   naturalness, semantic faithfulness, and dialogue turn-taking.

7. **Programmatic video should become the default template layer**
   Remotion, OpenShorts, OpenMontage, MoneyPrinterTurbo, react-video-editor,
   VAST, VideoDrafter, StoryDiffusion, and VC-LLM all support a two-layer model:
   first create a structured storyboard/layout/timeline, then render with
   generated or retrieved assets.

8. **Close the loop with product metrics**
   Duolingo, LinkedIn, Airbnb, DoorDash, Uber Michelangelo, PostHog, and Google
   SRE all reinforce the same discipline: experiments need metrics and
   guardrails. PIPI already has the product OS; it needs more real feedback
   events and stable metric definitions.

9. **Do not optimize only for views**
   Long-form audio and knowledge products need different objectives:
   completion, meaningful dwell time, re-listen, saves, shares, comment quality,
   source trust, learning progress, and creator reuse.

10. **A content platform needs network mechanics**
    Substack Recommendations, Patreon discovery, Discord/Slack communities,
    Ghost, Discourse, Medium Partner Program, and Spotify creator programs show
    that discovery must include creator-to-creator and topic-to-topic paths, not
    only algorithmic feeds.

## Integration Map

| External lesson | PIPI entry point | Integration idea | Priority |
| --- | --- | --- | --- |
| TREC Podcasts, grounded summarization, ColBERT, SPLADE | `kb/`, `core/state.py`, `agents/material_indexer.py` | Add a segment/claim index with timestamps, speakers, sources, and embeddings. | P0 |
| Self-RAG, Corrective RAG, RAGAS | `agents/researcher.py`, `evals/`, `quality/scorecard.py` | Add research-pack faithfulness and coverage checks before script writing. | P0 |
| MetaGPT, AutoGen, Agent-as-a-Judge | `core/runtime/pipeline.py`, `core/assets.py` | Treat every phase output as a typed artifact and evaluate the full agent trace. | P0 |
| DNSMOS, NISQA, DiarizationLM, Sortformer | `expression/voice/`, `rendering/subtitle.py`, `quality/` | Add audio quality and speaker-turn gates. | P0 |
| Remotion, react-video-editor, OpenShorts | `expression/visual/`, `rendering/`, `ui/web/` | Move toward structured timeline + programmatic render + optional visual editor. | P0 |
| PostHog, DoorDash metrics layer, Airbnb guardrails | `feedback/platform.py`, `core/product/experiments.py` | Define metric semantics and experiment guardrails for every content change. | P0 |
| YouTube, TikTok, Netflix, Pinterest, Airbnb | New recommendation module, `feedback/` | Use multi-stage recommendation: recall, rank, diversity, explanation. | P1 |
| Adobe Content Credentials, NotebookLM grounding | `core/assets.py`, `publishing/`, `decision_trace.json` | Add source and AI-generation provenance to publish records. | P1 |
| Castopod, HarborFM, Podverse | `ui/api/`, future creator dashboard | Support RSS/episode pages, clips, highlights, and creator workflow. | P1 |
| Postiz, n8n, Activepieces | `publishing/`, `scripts/` | Add publishing calendar, approval queue, and workflow automation adapters. | P1 |
| Substack, Patreon, Ghost, Discourse | Future community/product layer | Add creator recommendations, show notes, newsletters, and discussion threads. | P2 |

## Recommended Roadmap

### Phase 0: Make the research useful

1. Keep this report and the research index under `docs/research/`.
2. Add an `inspiration` import path later so product OS can turn selected lessons
   into `ProductAction` records.
3. Use the index as a PIPI KB seed, not as static reading material.

### Phase 1: Trust and segment infrastructure

1. Add a segment-level evidence model:
   `source_url`, `speaker`, `start`, `end`, `claim`, `quote`, `topic`, `asset_id`.
2. Add research-pack evals:
   source coverage, unsupported claim count, citation precision, and stale source risk.
3. Add audio gates:
   noise/quality score, speaker-turn consistency, timestamp drift, semantic fidelity.
4. Add content credentials:
   AI-generated asset marker, license, attribution, and source chain.

### Phase 2: Creator cockpit and video pipeline

1. Build a creator cockpit around existing API endpoints:
   run status, script, storyboard, assets, evals, cost, publish readiness.
2. Add text-driven editing:
   transcript -> delete sentence -> update audio/video/subtitle timeline.
3. Start a Remotion experiment for structured visual templates:
   opening card, source card, quote card, chart card, comparison card, CTA card.
4. Add publish queue:
   draft, review, approved, scheduled, posted, metrics imported.

### Phase 3: Feedback and recommendation loop

1. Expand platform feedback events:
   impressions, views, completion, average watch time, skip points, replay points,
   saves, shares, comments, comment topics, negative feedback.
2. Build a simple two-stage recommender:
   semantic/topic/recency recall, then rank by predicted completion and usefulness.
3. Add recommendation explanations:
   "because you watched", "same guest", "same concept", "new counterpoint".
4. Add experiment guardrails:
   content quality score, source-backed ratio, completion, complaint rate, cost.

### Phase 4: Network and learning mechanics

1. Add topic trails:
   a user can follow a concept across episodes, clips, sources, and creators.
2. Add creator-to-creator recommendations:
   similar audiences, complementary topics, mutual recommendation slots.
3. Add learning memory:
   concepts heard, concepts understood, concepts due for review, next best clip.

## Experiment Backlog

| Experiment | Source inspiration | Hypothesis | Primary metric | Implementation entry |
| --- | --- | --- | --- | --- |
| Segment evidence index | TREC Podcasts, grounded summarization | Segment-level evidence improves script trust and source-backed ratio. | `metrics.source_backed_ratio` | `kb/`, `agents/researcher.py`, `core/state.py` |
| Research faithfulness gate | Self-RAG, RAGAS | Blocking unsupported claims reduces hallucinated scripts. | unsupported claim count | `evals/`, `quality/scorecard.py` |
| Audio quality gate | DNSMOS, NISQA | Audio gates catch bad voice/render output before publish. | audio gate pass rate | `quality/`, `expression/voice/` |
| Diarization correction | DiarizationLM, Sortformer | LLM speaker-turn correction improves duo readability. | speaker attribution error proxy | `rendering/subtitle.py`, `expression/voice/duo.py` |
| Remotion source-card template | Remotion, OpenShorts | Structured templates improve information density and trust. | content eval score | `expression/visual/`, `rendering/` |
| Text-driven rough cut | AutoCut, auto-editor | Transcript edits reduce production iteration time. | edit lead time | `rendering/timeline.py`, future UI |
| Publish calendar | Postiz, Spotify for Creators | Scheduling and approval states reduce missed publishing windows. | publish success rate | `publishing/`, `ui/api/` |
| Metric semantics layer | DoorDash Curie, PostHog | Unified metric names make experiments comparable. | experiment reporting completeness | `feedback/`, `core/product/experiments.py` |
| Multi-stage recommendation | YouTube, TikTok, Netflix | Recall + rank + diversity beats a single topic score. | completion and saves | new `recommendation/` module |
| Recommendation explanation bandit | Spotify explainable bandits | Personalized reasons increase click-through and trust. | recommendation CTR | `feedback/`, future UI |
| Creator style engine | Grammarly, Shopify Magic, Canva | Reusable voice/style templates improve creator satisfaction. | suggestion acceptance rate | `prompts/`, creator cockpit |
| Content credentials | Adobe Firefly, NotebookLM | Provenance reduces publish risk and improves trust. | human review pass rate | `core/assets.py`, `publishing/` |

## What To Avoid

- Do not turn PIPI into a link dump. Every external idea should become an
  artifact, gate, metric, experiment, or playbook.
- Do not build a heavy recommendation model before collecting feedback events.
  Start with semantic recall, rules, and explicit feedback.
- Do not optimize for short-term views alone. For knowledge/audio content,
  completion, saves, replays, trust, and learning value matter more.
- Do not add a complex front-end editor before the timeline/artifact model is
  stable. The editor should visualize durable PIPI artifacts, not invent a
  separate state system.
- Do not auto-publish generated content without provenance, review state, and
  failure rollback.

## Most Leverage Next Step

The highest-confidence move is to add a **PIPI Inspiration Ledger** to the
product OS:

- Record external source, pattern, target module, proposed experiment, metric,
  effort, and risk.
- Expose it through `python cli.py product report`.
- Convert selected entries into `ProductAction` and `ProductExperiment`.

This makes future research executable: every paper, project, product case, or
video can either become an experiment or be intentionally ignored.
