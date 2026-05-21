# PIPI Research Index

Date: 2026-05-12

This index is the durable inventory behind
`docs/research/pipi-inspiration-report-2026-05-12.md`. It favors compact
records over long commentary so the list can later be imported into the PIPI KB
or a product OS inspiration ledger.

## Inventory

| Category | Target | Collected | Notes |
| --- | ---: | ---: | --- |
| Papers / technical reports | 100 | 110 collected, 100+ useful after dedupe | Podcast access, search/recommendation, speech/audio, agents/RAG, video generation, evals |
| Open source projects | 50 | 54 collected, 50+ useful after dedupe | Podcast hosting, ASR, diarization, RAG/search, analytics, video, publishing |
| Mature product / engineering cases | 50 | 50 | Product mechanisms and engineering systems |
| Video / course / talk resources | 300 | 360+ | Includes public videos, official courses, webinars, conference pages, and tutorials |
| Cross-industry fusion addendum | ongoing | 50 structured ledger records | Healthcare, finance, logistics, commerce, media, education, industrial AI, observability, semantic metrics, and short-video recsys |

## Cross-Industry Addendum

The latest expansion lives in:

- `docs/research/pipi-cross-industry-fusion-2026-05-12.md`
- `docs/research/pipi-inspiration-ledger-2026-05-12.jsonl`
- `docs/research/pipi-local-animation-effects-2026-05-12.md`

It reframes external sources as importable PIPI mechanisms: artifacts, gates,
metrics, experiments, and playbooks.

## Top PIPI Intake

These are the highest-leverage ideas to turn into code or product backlog first.

| Pattern | Best sources | PIPI module |
| --- | --- | --- |
| Segment-level evidence index | TREC Podcasts, grounded podcast summarization, DPR, ColBERT, SPLADE, CLaMR | `kb/`, `agents/researcher.py`, `agents/material_indexer.py` |
| Research faithfulness gate | Self-RAG, Corrective RAG, RAGAS, NotebookLM grounding | `evals/`, `quality/scorecard.py` |
| Typed phase artifacts | MetaGPT, AutoGen, Agent-as-a-Judge, PIPI runtime spine | `core/runtime/`, `core/assets.py` |
| Audio quality and speaker gates | DiarizationLM, Sortformer, DNSMOS, NISQA, SpeechBERTScore | `expression/voice/`, `rendering/subtitle.py`, `quality/` |
| Programmatic video templates | Remotion, OpenShorts, OpenMontage, VAST, VideoDrafter | `expression/visual/`, `rendering/` |
| Text-driven editing | AutoCut, auto-editor, stable-ts, Descript-style workflows | `rendering/timeline.py`, future UI |
| Product feedback loop | PostHog, DoorDash metrics layer, Airbnb guardrails, LinkedIn dwell time | `feedback/platform.py`, `core/product/experiments.py` |
| Multi-stage discovery | YouTube, TikTok, Netflix, Pinterest, Airbnb, Etsy | future recommendation/search module |
| Creator cockpit | Canva, Shopify Magic, GitHub Copilot, Apple Podcasts Analytics, HarborFM | `ui/api/`, future `ui/web/` |
| Publishing calendar | Postiz, Mixpost, n8n, Spotify for Creators | `publishing/`, `scripts/` |

## Paper Corpus

### Podcast information access and podcast generation

| Paper | Year | PIPI leverage |
| --- | ---: | --- |
| [Current Challenges and Future Directions in Podcast Information Access](https://arxiv.org/abs/2106.09227) | 2021 | Product roadmap for search, recommendation, summaries, and user interaction |
| [The Spotify Podcast Dataset](https://arxiv.org/abs/2004.04270) | 2020 | Build PIPI's own audio-transcript-topic-interaction data layer |
| [TREC 2020 Podcasts Track Overview](https://arxiv.org/abs/2103.15953) | 2021 | Evaluate segment retrieval rather than only episode retrieval |
| [Podcast Metadata and Content: Episode Relevance and Attractiveness in Ad Hoc Search](https://arxiv.org/abs/2108.11460) | 2021 | Separate true relevance from click attractiveness |
| [Trajectory Based Podcast Recommendation](https://arxiv.org/abs/2009.03859) | 2020 | Model listening sequences and skip depth |
| [Modeling Language Usage and Listener Engagement in Podcasts](https://arxiv.org/abs/2106.06605) | 2021 | Give creators language-style diagnostics |
| [Detecting Extraneous Content in Podcasts](https://arxiv.org/abs/2103.02585) | 2021 | Detect ads, intros, and low-value segments before summarization |
| [PodSumm: Podcast Audio Summarization](https://arxiv.org/abs/2009.10315) | 2020 | Generate preview summaries and audio highlights |
| [A Two-Phase Approach for Abstractive Podcast Summarization](https://arxiv.org/abs/2011.08291) | 2020 | Extract important spans before abstractive rewriting |
| [Towards Abstractive Grounded Summarization of Podcast Transcripts](https://arxiv.org/abs/2203.11425) | 2022 | Attach every summary claim to source audio evidence |
| [Identifying Introductions in Podcast Episodes from Automatically Generated Transcripts](https://arxiv.org/abs/2110.07096) | 2021 | Detect intro, guest setup, and topic transitions |
| [Rhapsody: A Dataset for Highlight Detection in Podcasts](https://huggingface.co/papers/2505.19429) | 2025 | Use replay/share/comment timestamps to learn highlights |
| [PodcastMix: A Dataset for Separating Music and Speech in Podcasts](https://arxiv.org/abs/2207.07403) | 2022 | Improve ASR and editing under background music |
| [NewsPod: Automatic and Interactive News Podcasts](https://arxiv.org/abs/2202.07146) | 2022 | Turn news/source packs into interactive Q&A podcasts |
| [PodAgent](https://arxiv.org/abs/2503.00455) | 2025 | Reference architecture for multi-agent podcast generation |

### Recommendation, search, and personalization

| Paper | Year | PIPI leverage |
| --- | ---: | --- |
| [Deep Neural Networks for YouTube Recommendations](https://research.google/pubs/deep-neural-networks-for-youtube-recommendations/) | 2016 | Use candidate generation plus ranking |
| [Recommending What Video to Watch Next: A Multitask Ranking System](https://research.google/pubs/recommending-what-video-to-watch-next-a-multitask-ranking-system/) | 2019 | Optimize multiple objectives beyond click |
| [Wide & Deep Learning for Recommender Systems](https://arxiv.org/abs/1606.07792) | 2016 | Combine memorized explicit rules and generalized embeddings |
| [Bootstrapping Recommendations at Chrome Web Store](https://research.google/pubs/bootstrapping-recommendations-at-chrome-web-store/) | 2021 | Start simple and interpretable for cold start |
| [Neural Collaborative Filtering](https://arxiv.org/abs/1708.05031) | 2017 | Use implicit feedback: play, save, skip, finish |
| [Self-Attentive Sequential Recommendation / SASRec](https://arxiv.org/abs/1808.09781) | 2018 | Model recent listening sequence |
| [BERT4Rec](https://arxiv.org/abs/1904.06690) | 2019 | Use masked sequence modeling on listening history |
| [Towards Conversational Recommender Systems](https://research.google/pubs/towards-conversational-recommender-systems/) | 2016 | Ask a few intent questions during onboarding |
| [Q&R: A Two-Stage Approach toward Interactive Recommendation](https://research.google/pubs/qr-a-two-stage-approach-toward-interactive-recommendation/) | 2018 | Ask preference questions and immediately rerank |
| [Explore, Exploit, Explain](https://research.atspotify.com/publications/explore-exploit-explain-personalizing-explainable-recommendations-with-bandits) | 2018 | Learn recommendation and explanation preferences together |
| [Improving Sequential Query Recommendation with Immediate User Feedback](https://arxiv.org/abs/2205.06297) | 2022 | Adapt search suggestions from immediate feedback |
| [Knowledge Enhanced Personalized Search](https://www.microsoft.com/en-us/research/publication/knowledge-enhanced-personalized-search/) | 2020 | Build user interest graphs from entities |
| [Conversational Recommendation as Retrieval](https://research.google/pubs/conversational-recommendation-as-retrieval-a-simple-strong-baseline/) | 2023 | Treat the conversation as a retrieval query |
| [REGEN / LUMEN](https://research.google/pubs/regen-a-dataset-and-benchmarks-with-natural-language-critiques-and-narratives/) | 2025 | Learn from natural-language critique such as "less macro, more practical" |
| [Generative Explore-Exploit](https://aclanthology.org/2024.acl-long.295/) | 2024 | Use LLMs for online exploration without full retraining |
| [CALRec](https://research.google/pubs/calrec-contrastive-alignment-of-generative-llms-for-sequential-recommendation/) | 2024 | Align LLM-generated text with sequential recommendation |
| [P5: Recommendation as Language Processing](https://arxiv.org/abs/2203.13366) | 2022 | Unify recommendation, explanation, rating, and feedback as text tasks |
| [GPTRec](https://eprints.gla.ac.uk/300534/) | 2023 | Generate coherent listening queues, not isolated top-k |
| [LLM-Rec](https://arxiv.org/abs/2307.15780) | 2023 | Use LLMs for item text augmentation and cold start |
| [LLMRec with Graph Augmentation](https://arxiv.org/abs/2311.00423) | 2023 | Use LLMs to enrich sparse user-item graphs |
| [Dense Passage Retrieval](https://arxiv.org/abs/2004.04906) | 2020 | Build query-chunk retrieval for transcripts |
| [ColBERT](https://arxiv.org/abs/2004.12832) | 2020 | Improve fine-grained segment matching |
| [SPLADE](https://arxiv.org/abs/2107.05720) | 2021 | Hybrid sparse semantic retrieval |
| [CLAP](https://arxiv.org/abs/2206.04769) | 2022 | Search audio by sound concepts beyond transcript text |
| [CLaMR](https://huggingface.co/papers/2506.06144) | 2025 | Retrieve across transcript, image frames, OCR, and metadata |
| [RecSim](https://arxiv.org/abs/1909.04847) | 2019 | Simulate long-term recommender effects |
| [Slate-based Recommender RL](https://arxiv.org/abs/1905.12767) | 2019 | Optimize a whole recommendation slate |
| [Serendipity in Recommender Systems](https://doi.org/10.1016/j.knosys.2016.08.014) | 2016 | Add useful surprise and cross-domain discovery |

### Speech, audio, TTS, and audio quality

| Paper | Year | PIPI leverage |
| --- | ---: | --- |
| [Robust Speech Recognition via Large-Scale Weak Supervision](https://arxiv.org/abs/2212.04356) | 2022 | Whisper as ASR baseline |
| [wav2vec 2.0](https://arxiv.org/abs/2006.11477) | 2020 | Adapt to domain audio with less labeling |
| [Reverb: Open-Source ASR and Diarization from Rev](https://arxiv.org/abs/2410.03930) | 2024 | Long-form ASR + diarization benchmark |
| [Canary-1B-v2 & Parakeet-TDT-0.6B-v3](https://arxiv.org/abs/2509.14128) | 2025 | High-throughput multilingual ASR |
| [Efficient Long-Form Speech Recognition for General Speech In-Context Learning](https://arxiv.org/abs/2409.19757) | 2024 | Bias ASR with guest names and topic terms |
| [DiarizationLM](https://arxiv.org/abs/2401.03506) | 2024 | LLM correction for speaker attribution |
| [LLM-based speaker diarization correction](https://arxiv.org/abs/2406.04927) | 2024 | Repair short-turn and interruption errors |
| [Sortformer](https://huggingface.co/papers/2409.06656) | 2024 | Predict ordered speaker labels |
| [Streaming Sortformer](https://www.isca-archive.org/interspeech_2025/medennikov25_interspeech.pdf) | 2025 | Real-time diarization |
| [PixIT](https://huggingface.co/papers/2403.02288) | 2024 | Joint separation and diarization for overlap |
| [FlowTSE](https://arxiv.org/abs/2505.14465) | 2025 | Target speaker extraction |
| [Seed-TTS](https://arxiv.org/abs/2406.02430) | 2024 | High-quality speech generation |
| [CosyVoice 2](https://arxiv.org/abs/2412.10117) | 2024 | Streaming TTS with low first-packet latency |
| [F5-TTS](https://arxiv.org/abs/2410.06885) | 2024 | Open controllable TTS route |
| [MaskGCT](https://arxiv.org/abs/2409.00750) | 2024 | Non-autoregressive controllable speech generation |
| [BASE TTS](https://arxiv.org/abs/2402.08093) | 2024 | Build hard text-reading evaluation cases |
| [SpeechAlign](https://arxiv.org/abs/2404.05600) | 2024 | Preference-align generated speech |
| [Contextual Interactive Evaluation of TTS Models in Dialogue Systems](https://www.isca-archive.org/interspeech_2024/wang24t_interspeech.html) | 2024 | Evaluate TTS in dialogue context |
| [SpeechJudge](https://arxiv.org/abs/2511.07931) | 2025 | Calibrate automatic speech judging |
| [Long-Form Speech Generation with Spoken Language Models](https://arxiv.org/abs/2412.18603) | 2024 | Evaluate drift in full-episode generation |
| [DialoSpeech](https://arxiv.org/abs/2510.08373) | 2025 | Two-speaker turn-taking generation |
| [SoulX-Podcast](https://arxiv.org/abs/2510.23541) | 2025 | Control laughter, pauses, dialect, and paralinguistics |
| [DNSMOS P.835](https://huggingface.co/papers/2110.01763) | 2021 | Non-intrusive speech quality gate |
| [NISQA](https://huggingface.co/papers/2104.09494) | 2021 | Multi-dimensional speech quality diagnostics |
| [SpeechBERTScore](https://arxiv.org/abs/2401.16812) | 2024 | Check semantic faithfulness of generated speech |
| [MMMOS](https://arxiv.org/abs/2507.04094) | 2025 | Multi-axis audio quality for speech/music/environment |

### Agents, RAG, creative generation, video, and evaluation

| Paper | Year | PIPI leverage |
| --- | ---: | --- |
| [Retrieval-Augmented Generation](https://arxiv.org/abs/2005.11401) | 2020 | Ground generated content in external evidence |
| [Graph Retrieval-Augmented Generation: A Survey](https://arxiv.org/abs/2408.08921) | 2024 | Multi-hop reasoning across guests, topics, and claims |
| [MemGPT](https://arxiv.org/abs/2310.08560) | 2023 | Separate short-term context, long-term memory, and external archive |
| [AutoGen](https://arxiv.org/abs/2308.08155) | 2023 | Multi-agent conversation protocol |
| [MetaGPT](https://arxiv.org/abs/2308.00352) | 2023 | Encode SOP into multi-agent workflows |
| [ChatDev](https://arxiv.org/abs/2307.07924) | 2023 | Stage chain plus dehallucination |
| [ReAct](https://arxiv.org/abs/2210.03629) | 2022 | Reason-act-observe traces |
| [Reflexion](https://arxiv.org/abs/2303.11366) | 2023 | Reflection logs and retry policy |
| [Voyager](https://arxiv.org/abs/2305.16291) | 2023 | Reusable skill library |
| [DSPy](https://arxiv.org/abs/2310.03714) | 2023 | Optimize prompts and pipelines against metrics |
| [LLM Compiler](https://arxiv.org/abs/2312.04511) | 2023 | Parallel function/tool calling |
| [Self-RAG](https://arxiv.org/abs/2310.11511) | 2023 | Retrieve, generate, and critique |
| [Corrective RAG](https://arxiv.org/abs/2401.15884) | 2024 | Detect bad retrieval and recover |
| [RAGAS](https://arxiv.org/abs/2309.15217) | 2023 | Evaluate faithfulness, context precision, and answer quality |
| [BooookScore](https://arxiv.org/abs/2310.00785) | 2023 | Evaluate long-context summarization |
| [LongWriter](https://arxiv.org/abs/2408.07055) | 2024 | Divide long scripts into subtask writing |
| [Kurosawa](https://arxiv.org/abs/2308.03122) | 2023 | Script assistant with story structure |
| [SWAG](https://arxiv.org/abs/2402.03483) | 2024 | Story generation with action guidance |
| [SARD](https://arxiv.org/abs/2403.01575) | 2024 | Human-editable multi-chapter story generation |
| [CoAuthor](https://arxiv.org/abs/2201.06796) | 2022 | Capture accept/reject/edit interactions |
| [Human-In-the-Loop Software Development Agents](https://arxiv.org/abs/2411.12924) | 2024 | Place human feedback at high-risk planning stages |
| [StoryBench](https://arxiv.org/abs/2308.11606) | 2023 | Benchmark continuous story visualization |
| [VAST 1.0](https://arxiv.org/abs/2412.16677) | 2024 | Text -> storyboard -> video |
| [VideoDrafter](https://arxiv.org/abs/2401.01256) | 2024 | LLM-planned multi-scene videos |
| [StoryDiffusion](https://arxiv.org/abs/2405.01434) | 2024 | Character consistency across long visuals |
| [VC-LLM](https://arxiv.org/abs/2504.05673) | 2025 | Raw footage -> script -> clip selection -> timeline |
| [Agent-as-a-Judge](https://arxiv.org/abs/2410.10934) | 2024 | Evaluate full agent trajectories |
| [Agent-SafetyBench](https://arxiv.org/abs/2412.14470) | 2024 | Safety gates for tool-using agents |
| [Designing Creative AI Partners with COFI](https://arxiv.org/abs/2204.07666) | 2022 | Model collaboration roles and control |
| [Human-AI Co-creativity in Prewriting](https://arxiv.org/abs/2307.10811) | 2023 | Use AI for ideation, counterpoints, and outlines |

### Learning and education technology

| Paper | Year | PIPI leverage |
| --- | ---: | --- |
| [Multi-Armed Bandits for Intelligent Tutoring Systems](https://arxiv.org/abs/1310.3174) | 2015 | Explore/exploit personalized learning paths |
| [Deep Knowledge Tracing](https://papers.nips.cc/paper/5654-deep-knowledge-tracing) | 2015 | Track what users understand, not only what they heard |
| [Tutor CoPilot](https://arxiv.org/abs/2410.03017) | 2024 | Use AI as a coach for better human tutoring |

## Open Source Corpus

| Project | Link | PIPI leverage | Priority |
| --- | --- | --- | --- |
| Castopod | https://github.com/ad-aures/castopod | Podcast hosting, RSS, Podcasting 2.0, analytics, federation | P0 |
| HarborFM | https://github.com/LoganRickert/HarborFM | Creator studio with recording, snippets, RSS, Whisper/LLM | P0 |
| Podverse | https://github.com/podverse/podverse-rn | Clip sharing and highlight-based podcast discovery | P0 |
| WhisperX | https://github.com/m-bain/whisperX | Word timestamps and diarization for transcript-driven editing | P0 |
| faster-whisper | https://github.com/SYSTRAN/faster-whisper | Low-cost batch transcription | P0 |
| pyannote-audio | https://github.com/pyannote/pyannote-audio | Speaker diarization and VAD | P0 |
| Haystack | https://github.com/deepset-ai/haystack | Modular RAG and search pipeline | P0 |
| Dify | https://github.com/langgenius/dify | Workflow and AI app orchestration | P0 |
| LlamaIndex | https://github.com/run-llama/llama_index | Data connectors, indexing, RAG, agents | P0 |
| Qdrant | https://github.com/qdrant/qdrant | Vector search and filtered retrieval | P0 |
| Meilisearch | https://github.com/meilisearch/meilisearch | Fast full-text and hybrid search | P0 |
| PostHog | https://github.com/PostHog/posthog | Product analytics, funnels, experiments, flags | P0 |
| MoneyPrinterTurbo | https://github.com/harry0703/MoneyPrinterTurbo | Topic-to-short-video generation loop | P0 |
| OpenShorts | https://github.com/mutonby/openshorts | AI Shorts, Remotion, Studio workflow | P0 |
| OpenMontage | https://github.com/calesthio/OpenMontage | Agentic video production tools | P0 |
| Remotion | https://github.com/remotion-dev/remotion | React-based programmatic video rendering | P0 |
| react-video-editor | https://github.com/designcombo/react-video-editor | Web timeline editor on Remotion | P0 |
| ComfyUI | https://github.com/Comfy-Org/ComfyUI | Node-based generative media workflow | P0 |
| auto-editor | https://github.com/WyattBlue/auto-editor | Remove silence and rough-cut automatically | P0 |
| AutoCut | https://github.com/mli/autocut | Text-driven video editing via transcript | P0 |
| whisper.cpp | https://github.com/ggerganov/whisper.cpp | Local/private ASR and subtitles | P0 |
| stable-ts | https://github.com/jianfch/stable-ts | Stable Whisper timestamps and alignment | P0 |
| n8n | https://github.com/n8n-io/n8n | Workflow automation for publishing and ops | P0 |
| Postiz | https://github.com/gitroomhq/postiz-app | Social scheduling and publishing calendar | P0 |
| Audiobookshelf | https://github.com/advplyr/audiobookshelf | Audio library, playback progress, multi-device sync | P1 |
| Podlove Publisher | https://github.com/podlove/podlove-publisher | Podcast publishing and web player patterns | P1 |
| AntennaPod | https://github.com/AntennaPod/AntennaPod | Podcast client UX, queue, downloads | P1 |
| Pocket Casts Android | https://github.com/Automattic/pocket-casts-android | Commercial-grade podcast client patterns | P1 |
| PodFetch | https://github.com/SamTV12345/PodFetch | Podcast sync/download server | P1 |
| PigeonPod | https://github.com/aizhimou/pigeon-pod | YouTube/Bilibili to podcast feeds | P1 |
| insanely-fast-whisper | https://github.com/Vaibhavs10/insanely-fast-whisper | GPU batch ASR benchmark ideas | P1 |
| Audacity | https://github.com/audacity/audacity | Waveform editing and effects UX | P1 |
| Microsoft Recommenders | https://github.com/recommenders-team/recommenders | Recommendation baselines and evaluation | P1 |
| Plausible | https://github.com/plausible/analytics | Privacy-friendly web analytics | P1 |
| Umami | https://github.com/umami-software/umami | Lightweight analytics | P1 |
| Discourse | https://github.com/discourse/discourse | Topic/community discussion | P1 |
| Ghost | https://github.com/TryGhost/Ghost | Newsletter, membership, publishing | P1 |
| LTX-Video | https://github.com/Lightricks/LTX-Video | Local/open video generation candidate | P1 |
| HunyuanVideo | https://github.com/Tencent/HunyuanVideo | High-quality open video generation route | P1 |
| CogVideo | https://github.com/THUDM/CogVideo | Storyboard-to-video backend candidate | P1 |
| Open-Sora | https://github.com/hpcaitech/Open-Sora | Video generation training/inference reference | P1 |
| LosslessCut | https://github.com/mifi/lossless-cut | Lossless slicing and asset preprocessing | P1 |
| MoviePy | https://github.com/Zulko/moviepy | Lightweight Python composition | P1 |
| Subtitle Edit | https://github.com/SubtitleEdit/subtitleedit | Subtitle formats, correction, waveform alignment | P1 |
| Activepieces | https://github.com/activepieces/activepieces | Workflow automation with lighter UX | P1 |
| Mixpost | https://github.com/inovector/mixpost | Social content queue and calendar | P1 |
| gPodder | https://github.com/gpodder/gpodder | OPML import/export and sync ideas | P2 |
| Astropod | https://github.com/manuelernestog/astropod | Static/serverless podcast hosting | P2 |
| Spleeter | https://github.com/deezer/spleeter | Stem separation and audio cleanup | P2 |
| Vanta | https://github.com/itsjwill/vanta | Remotion AI editor shape reference | P2 |
| Kdenlive | https://github.com/KDE/kdenlive | NLE timeline and proxy-media ideas | P2 |
| Shotcut | https://github.com/mltframework/shotcut | Export presets and filter stack ideas | P2 |
| Aegisub | https://github.com/Aegisub/Aegisub | ASS subtitle style and timing ideas | P2 |

## Product and Engineering Case Corpus

| Case | Source | Mechanism to borrow |
| --- | --- | --- |
| Spotify Discover Weekly | https://newsroom.spotify.com/2025-06-30/discover-weekly-turns-10-celebrating-100-billion-tracks-streamed-and-a-decade-of-personalized-discovery/ | Ritualized personalized discovery |
| Spotify Squad Health Check | https://engineering.atspotify.com/squad-health-check-model | Team health as low-friction operating signal |
| YouTube recommendations | https://research.google/pubs/deep-neural-networks-for-youtube-recommendations/ | Two-stage candidate and ranking system |
| TikTok For You | https://newsroom.tiktok.com/en-us/how-tiktok-recommends-videos-for-you | Fast behavior feedback loop |
| TikTok recommendation diversity | https://support.tiktok.com/en/using-tiktok/exploring-videos/how-tiktok-recommends-content | Exploration and anti-monotony slots |
| Netflix personalization | https://about.netflix.com/news/a-global-approach-to-recommendations | Personalized home surface |
| Netflix Open Connect | https://openconnect.netflix.com/en/ | Playback experience is infrastructure |
| Netflix chaos engineering | https://www.engineering.fyi/article/the-netflix-simian-army | Failure injection and resilience practice |
| Apple Podcasts Analytics | https://podcasters.apple.com/support/5392-listener-analytics | Creator-facing retention and episode analytics |
| Apple Podcasts Subscriptions | https://podcasters.apple.com/support/5311-understanding-subscription-analytics | Subscription funnel and revenue analytics |
| Substack Recommendations | https://support.substack.com/hc/en-us/articles/5036794583828-How-can-I-recommend-other-publications-on-Substack | Creator-to-creator network growth |
| Substack Notes | https://support.substack.com/hc/en-us/articles/14564821756308-Getting-started-on-Substack-Notes | Lightweight social layer around long content |
| Notion block model | https://www.notion.com/blog/data-model-behind-notion | Atomic reusable content blocks |
| Notion Blocks API | https://developers.notion.com/reference/block | API around structured content |
| Linear Method | https://linear.app/method | Focused product cycles and issue flow |
| Figma multiplayer | https://www.figma.com/blog/how-figmas-multiplayer-technology-works/ | Real-time collaboration protocol |
| Figma reliability/WAL | https://www.figma.com/blog/making-multiplayer-more-reliable/ | Durable operation logs |
| Slack search | https://slack.engineering/search-at-slack/ | Workspace memory search |
| Slack channels | https://slack.com/scale | Contextual community spaces |
| Discord trillion-message storage | https://pax.discord.com/blog/how-discord-stores-trillions-of-messages | Hot partition and large-scale discussion storage |
| Discord early message storage | https://pax.discord.com/blog/how-discord-stores-billions-of-messages | Simple start with migration boundaries |
| Duolingo experimentation | https://blog.duolingo.com/improving-duolingo-one-experiment-at-a-time/ | Experiment culture and metric-backed iteration |
| Duolingo streak | https://blog.duolingo.com/improving-the-streak/ | Habit and recovery loops |
| Coursera Course Builder | https://blog.coursera.org/coursera-launches-course-builder/ | AI-assisted course production |
| Stripe idempotency | https://stripe.com/blog/idempotency | Retry-safe operations |
| Canva Magic Studio | https://www.canva.com/newsroom/news/magic-studio/ | AI inside the creative workflow |
| Adobe Firefly Content Credentials | https://helpx.adobe.com/firefly/using/content-credentials.html | Provenance and trust for generated assets |
| eBay Magical Listing | https://innovation.ebayinc.com/tech/features/magical-listing-tool-harnesses-the-power-of-ai-to-make-selling-on-ebay-faster-easier-and-more-accurate/ | Cold-start content generation |
| Shopify Magic | https://www.shopify.com/blog/ai-product-descriptions | Brand-voice generation in existing workflow |
| GitHub Copilot | https://github.blog/news-insights/research/research-quantifying-github-copilots-impact-on-developer-productivity-and-happiness/ | Contextual assistant in the work surface |
| Grammarly generative AI | https://support.grammarly.com/hc/en-us/articles/14528857014285-Introducing-generative-AI-assistance | Cross-surface style and tone assistant |
| Amazon Rufus | https://www.aboutamazon.com/news/retail/amazon-rufus | Conversational search and decision support |
| Google Photos Ask Photos | https://support.google.com/photos/answer/15318661?hl=en-uk | Natural-language search over personal media |
| Dropbox Dash | https://dropbox.gcs-web.com/news-releases/news-release-details/dropbox-introduces-dropbox-dash-ai-powered-universal-search-and | Universal knowledge search |
| Instacart embeddings search | https://www.instacart.com/company/tech-innovation/how-instacart-uses-embeddings-to-improve-search-relevance | Query-item semantic matching |
| Instacart intent engine | https://www.instacart.com/company/tech-innovation/building-the-intent-engine-how-instacart-is-revamping-query-understanding-with-llms | LLM intent parsing with guardrails |
| Pinterest TransAct | https://medium.com/pinterest-engineering/how-pinterest-leverages-realtime-user-actions-in-recommendation-to-boost-homefeed-engagement-volume-165ae2e8cde8 | Realtime behavior injection into feed ranking |
| Pinterest visual search | https://arxiv.org/abs/1908.01707 | Unified visual embedding |
| Etsy search ranking | https://www.etsy.com/uk/codeascraft/deep-learning-for-search-ranking-at-etsy | Gradual deep ranking migration |
| Airbnb listing embeddings | https://www.engineering.fyi/article/listing-embeddings-in-search-ranking | Behavior-trained item embeddings |
| LinkedIn dwell time | https://www.linkedin.com/blog/engineering/feed/understanding-feed-dwell-time | Dwell as quality signal |
| Roblox recommendations | https://en.help.roblox.com/hc/en-us/articles/21416941036564-Recommendations-and-Ranking-on-Roblox | Different ranking goals per object type |
| Patreon discovery network | https://www.axios.com/2026/04/28/patreon-discovery-network-creator-growth | Platform-native creator discovery |
| Medium Partner Program | https://help.medium.com/hc/en-us/articles/25267383906711-Partner-Program-Guide | Reward quality consumption, not only clicks |
| Uber Michelangelo | https://www.uber.com/en-GB/blog/michelangelo-machine-learning-platform/ | Feature/training/deployment/monitoring platform |
| LinkedIn T-REX / XLNT | https://engineering.linkedin.com/content/engineering/en-us/blog/2020/our-evolution-towards-t-rex--the-prehistory-of-experimentation-i | Experimentation platform |
| Airbnb experimentation guardrails | https://www.engineering.fyi/article/designing-experimentation-guardrails | Guardrail metrics for experiments |
| DoorDash metrics layer | https://careersatdoordash.com/blog/using-metrics-layer-to-standardize-and-scale-experimentation-at-doordash | Standardized metric semantics |
| Google SRE error budgets | https://sre.google/workbook/error-budget-policy/ | SLO and error-budget release control |
| Cloudflare Durable Objects | https://blog.cloudflare.com/durable-objects-easy-fast-correct-choose-three/ | Per-entity state and consistency |

## Video / Course / Talk Corpus

This corpus now exceeds 360 resources. Some records are official courses,
webinars, conference pages, or documentation with tutorial/video material, so
the durable product label should be `video_resource`, not only `video`.

### Video patterns to extract

| Theme | Count | PIPI reusable idea |
| --- | ---: | --- |
| Podcast growth and YouTube creator strategy | 60+ | Growth checklist, channel health score, publishing optimizer |
| Audio storytelling and interview craft | 25+ | Story arc, emotional cadence, interview-mode templates |
| Creator economy and subscriptions | 40+ | Owned audience, membership, pricing, creator business cockpit |
| Recommendation/search/experimentation/data | 60+ | Discovery system, metrics layer, experiment workbench |
| AI agent/RAG/LLM/video/audio tutorials | 60+ | Agent workflow, RAG quality, voice/video generation playbooks |
| Engineering/SRE/platform/observability | 60+ | Runtime observability, incident learning, SLOs, platform-as-product |
| Knowledge management/education/community | 60+ | Topic trails, learning memory, course/community conversion |

### High-value video seed list

Use this list as the first import batch. The full subagent capture has 360+
records; this seed list keeps the persistent index readable while preserving the
highest-signal links.

| Title | Link | PIPI leverage |
| --- | --- | --- |
| 10 Proven Podcast Growth Strategies | https://www.youtube.com/watch?v=eN_sevnDpkk | Growth checklist |
| 3 Podcast Growth Strategies Used By Top 1% Podcasts | https://www.youtube.com/watch?v=__eiuuYNhfM | Top-show teardown template |
| How to Grow a Podcast from Zero in 2026 | https://www.youtube.com/watch?v=CnGIWNHeFDE | Cold-start SOP |
| No One's Looking for Your Podcast | https://www.youtube.com/watch?v=YsEjsZuzCzg | Discoverability diagnosis |
| The NEW Way to Grow a Podcast in 2025 | https://www.youtube.com/watch?v=kqd2z-ZO4G0 | Repurposing and automation |
| How to Grow a Podcast on YouTube in 2025 | https://www.youtube.com/watch?v=4wTQ5HtPfQo | YouTube upload optimizer |
| 20 Rules of Podcasting | https://www.youtube.com/watch?v=w6Qg-fQmqhM | Podcast rulebook |
| How To Start A Podcast On YouTube | https://www.youtube.com/watch?v=plothTBL1AA | Publishing guide |
| Create a Podcast in YouTube Studio | https://www.youtube.com/watch?v=feMd_GvZSf4 | YouTube Studio checks |
| The Ultimate Guide to Publishing Your Podcast on YouTube | https://www.youtube.com/watch?v=jJ95STERlDU | Publish readiness score |
| Audio Storytelling at Home | https://www.youtube.com/watch?v=WTjkJKCLigQ | Sound design ideas |
| Narrative podcasts & telling stories with sound | https://www.youtube.com/watch?v=KJRo3ByCbAE | Audio story structure |
| Your 5 Step Guide to Writing a Podcast Script | https://www.youtube.com/watch?v=rvkmVENzz7Q | Script templates |
| Ira Glass on Storytelling Part 1 | https://youtu.be/f6ezU57J8YI | Anecdote plus reflection |
| Johnny Harris Reveals How He Writes YouTube Videos | https://www.youtube.com/watch?v=zq4b96m1AvM | Evidence-driven video script |
| 13 Years of YouTube Knowledge in 46 Minutes | https://www.youtube.com/watch?v=7MWNGqmukmE | Channel health model |
| The YouTube Playbook in 37 Minutes | https://www.youtube.com/watch?v=8XSssH3B_Dk | Title/packaging/retention |
| We interviewed the CEO of YouTube | https://www.youtube.com/watch?v=vqM8hKlnhRY | Platform strategy summary |
| How Cleo Abram Dominated YouTube in Under 1 Year | https://www.youtube.com/watch?v=a9sdUTsnFnE | Knowledge creator benchmark |
| How to Make it on YouTube in 2025 | https://www.youtube.com/watch?v=cNYw32X-WAU | Creator business route |
| Creator Roundtable | https://www.youtube.com/watch?v=kQRBnC3_AvE | Cross-vertical creator lessons |
| How the Creator Economy Really Works | https://www.youtube.com/watch?v=9_QQyxwBhqg | Owned-audience risk |
| Trends in Recommendation & Personalization at Netflix | https://www.youtube.com/watch?v=IByC2keY3vo | Multi-objective recommendation |
| RecSys 2016: YouTube Recommendations | https://www.youtube.com/watch?v=WK_Nr4tUtl8 | Candidate/ranking architecture |
| Knowledge Graphs & Deep Learning at YouTube | https://www.youtube.com/watch?v=zzTbptEdKhY | Entity graph for content |
| PinnerSage | https://www.youtube.com/watch?v=UUjBX7NKE88 | Multi-modal user embedding |
| System Design for Recommendations and Search | https://www.youtube.com/watch?v=lh9CNRDqKBk | Discovery architecture |
| Practical Learning-to-Rank | https://www.youtube.com/watch?v=oXfFqAKf4Ac | Ranking data pipeline |
| Lexical, Vector & Hybrid Search with Elasticsearch | https://www.youtube.com/watch?v=DeEkA9cunB4 | Hybrid search experiments |
| Online Controlled Experiments: Lessons from 12 Years | https://www.youtube.com/watch?v=qtboCGd_hTA | Experiment discipline |
| The ultimate guide to A/B testing | https://www.youtube.com/watch?v=hEzpiDuYFoE | Experiment knowledge base |
| Building an Experimentation Platform at Uber | https://www.youtube.com/watch?v=9bl7SPSqbX0 | Experiment workbench |
| Startup Metrics for Pirates | https://www.youtube.com/watch?v=irjgfW0BIrw | AARRR funnel |
| How To Keep Your Users | https://www.youtube.com/watch?v=VNxBZ7ka5J0 | Retention first |
| Activation Masterclass | https://www.youtube.com/watch?v=SKVdp0-n4KY | Aha moment discovery |
| Building the Minerva Metrics Store at Airbnb | https://www.youtube.com/watch?v=-cx0wwozprE | Metrics semantics |
| Maestro: Netflix's Data/ML Workflow Orchestrator | https://www.youtube.com/watch?v=iXFO5uxSOmk | Workflow orchestration |
| Agentic AI | https://www.deeplearning.ai/alpha/courses/agentic-ai/ | Agent patterns |
| AI Agents in LangGraph | https://www.deeplearning.ai/short-courses/ai-agents-in-langgraph/ | Graph-controlled agents |
| Multi AI Agent Systems with crewAI | https://www.deeplearning.ai/short-courses/multi-ai-agent-systems-with-crewai/ | Agent roles and collaboration |
| AI Agentic Design Patterns with AutoGen | https://www.deeplearning.ai/short-courses/ai-agentic-design-patterns-with-autogen/ | Multi-agent conversation |
| Evaluating AI Agents | https://www.deeplearning.ai/courses/evaluating-ai-agents | Agent evals |
| Retrieval Augmented Generation | https://www.deeplearning.ai/courses/retrieval-augmented-generation-rag | RAG baseline |
| Building and Evaluating Advanced RAG | https://www.deeplearning.ai/short-courses/building-evaluating-advanced-rag/ | RAG quality gates |
| Building Multimodal Search and RAG | https://corporate.deeplearning.ai/courses/building-multimodal-search-and-rag/information | Multi-modal search |
| Building Systems with the ChatGPT API | https://www.deeplearning.ai/short-courses/building-systems-with-chatgpt/ | Modular LLM chain |
| Pydantic for LLM Workflows | https://www.deeplearning.ai/alpha/short-courses/pydantic-for-llm-workflows/ | Structured output |
| Evaluating and Debugging Generative AI | https://www.deeplearning.ai/short-courses/evaluating-debugging-generative-ai/ | Prompt/eval tracking |
| Orchestrating Workflows for GenAI Applications | https://learn.deeplearning.ai/courses/orchestrating-workflows-for-genai-applications/information | Scheduled GenAI workflows |
| Build a complete AI content engine | https://www.make.com/en/webinars/how-to-build-a-complete-ai-content-engine-that-scales-with-you | AI content automation |
| Runway Academy | https://academy.runwayml.com/gen3-alpha | AI video workflow |
| Luma Dream Machine tutorial | https://lumaai-help.freshdesk.com/support/solutions/articles/151000222560-start-generating-with-dream-machine-video-tutorial | Video model onboarding |
| Building AI Voice Agents for Production | https://learn.deeplearning.ai/courses/building-ai-voice-agents-for-production/information | Production voice agents |
| OpenAI Realtime API tutorial | https://www.datacamp.com/tutorial/realtime-api-openai | Realtime voice assistant |
| Learning from Mistakes and Outages at Facebook | https://www.usenix.org/conference/srecon15/program/presentation/nishtala | Incident learning |
| Tales from the VOID | https://www.usenix.org/conference/srecon22americas/presentation/nash | Better incident metrics |
| How Spotify Accidentally Deleted All its Kube Clusters | https://www.youtube.com/watch?v=ix0Tw8uinWs | Recovery and blast-radius control |
| Timeouts, Retries and Idempotency in Distributed Systems | https://www.infoq.com/presentations/distributed-systems-resiliency | Resilient API standards |
| From Confusion to Clarity: Netflix Media Workflow Observability | https://www.infoq.com/presentations/stream-pipeline-observability/ | Trace-heavy media workflows |
| Observability 2.0 | https://gotopia.tech/articles/336/observability-2-transforming-logging-and-metrics-in-software | Wide event logging |
| Netflix Play API | https://www.infoq.com/presentations/netflix-play-api/ | Evolvable playback API |
| Improving Video Encoding System Efficiency at Netflix | https://www.infoq.com/presentations/video-encoding-netflix/ | Media pipeline latency/throughput |
| Building a Second Brain with Tiago Forte | https://www.youtube.com/watch?v=DZVaVav8lGo | Knowledge asset workflow |
| The PARA Method | https://www.youtube.com/watch?v=T6Mfl1OywM8 | Default knowledge structure |
| Zettelkasten Note-Taking Method Explained | https://www.youtube.com/watch?v=rOSZOCoqOo8 | Atomic idea graph |
| How AI Could Save Education | https://www.youtube.com/watch?v=hJP5GqnTrNo | AI tutor model |
| Learning How to Learn | https://www.coursera.org/learn/learning-how-to-learn | Learning science |
| Luis von Ahn: Make Learning Addictive as Social Media | https://www.youtube.com/watch?v=P6FORpg0KVo | Learning streaks and habit loops |
| Instructional Design Foundations and Applications | https://www.coursera.org/learn/instructional-design-foundations-applications | Course production SOP |
| Community-Led Growth: Olivia Nottebohm | https://www.youtube.com/watch?v=FjavQiln7J0 | Community-led growth |
| How Figma Nurtures Community-Led Growth | https://www.youtube.com/watch?v=vRXV32un8uc | Work-sharing network effects |
| How Lenny Got 531,000 Substack Subscribers | https://www.youtube.com/watch?v=DMZem1NYfpM | Newsletter growth |
| Leaving Big Tech to Build The Pragmatic Engineer | https://www.youtube.com/watch?v=CtB0O0M7YS0 | Expert subscription media |
| Product-Led Growth: Elena Verna | https://www.youtube.com/watch?v=PzTTum1gkGs | Activation and retention |
| Continuous Product Discovery | https://www.youtube.com/watch?v=9RFaz9ZBXpk | Opportunity tree |

## Next Import Shape

For a future code integration, import each row into a JSONL ledger with this
schema:

```json
{
  "source_id": "video.recsys.youtube.2016",
  "category": "video_resource",
  "title": "RecSys 2016: Deep Neural Networks for YouTube Recommendations",
  "url": "https://www.youtube.com/watch?v=WK_Nr4tUtl8",
  "pattern": "two_stage_recommendation",
  "target_module": "recommendation",
  "pipi_experiment": "Build recall-rank-diversity prototype",
  "priority": "P1"
}
```
