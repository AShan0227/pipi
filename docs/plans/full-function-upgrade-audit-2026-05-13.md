# PIPI 全功能升级审计与路线图

日期：2026-05-13

## 一句话结论

PIPI 现在不是“缺模块”，而是很多模块还停留在“能跑”的阶段，缺少产品化闭环。下一步不要盲目加 AI 生成能力，应该把主线打磨成：

真实资料包 -> 证据链脚本 -> 逐段素材匹配 -> 真实素材混剪/动效 -> 字幕配音精修 -> 质量门 -> 前端可编辑 -> 发布反馈回流。

## 本次检查范围

本次检查覆盖：

- 信息源与选题：`sources/`、`agents/scout.py`、`agents/trend.py`、`kb/`
- 研究与证据：`agents/researcher.py`、`core/story_package.py`、`core/material_contract.py`
- 素材抓取与索引：`agents/material_scout.py`、`agents/material_indexer.py`、`agents/material_curator.py`、`agents/material_backfill.py`
- 写稿与双人口播：`agents/script_planner.py`、`agents/screenwriter.py`、`agents/podcastfy_screenwriter.py`、`prompts/screenwriter/dialogue_duo.md`
- 导演与视觉：`agents/visual_treatment.py`、`agents/director.py`、`core/visual_spec.py`
- 动画与混剪：`expression/visual/`、`rendering/motion_effects.py`、`rendering/timeline.py`
- 配音、字幕与音频：`expression/voice/`、`rendering/subtitle_segmenter.py`、`rendering/subtitle_aligners.py`、`audio/`
- 质检与反馈：`quality/`、`feedback/`
- API 与前端：`ui/api/studio.py`、`ui/web/README.md`
- 产品知识库：`data/product_knowledge/`、`docs/research/`

## 外部参考摘要

### 内容与双人口播

- NotebookLM Audio Overview 的关键不是 TTS，而是两位 host 围绕用户上传来源做 deep dive、连接主题、讨论和 banter，并且已有 Brief、Critique、Debate 等格式。
- Podcastfy 和 Open Notebook 更接近开源路线：多源资料转对话/播客，可配置 speaker/profile/style，适合 PIPI 的双人口播参考。
- PodAgent 的 talk-show 思路适合扩展 PIPI 的双人/圆桌模式：host/guest、观点差异、音效和 BGM 一起调度。

### 素材检索与证据链

- Chroma 这类向量库适合作为本地素材记忆，和 OpenCLIP 的图文向量配合，把每次抓到的视频帧、截图、文本描述沉淀下来。
- RAGAS 的 faithfulness、context precision、response relevancy 思路适合改造成 PIPI 的“观点是否被来源支持”质量门。
- PySceneDetect 的 scene detection / split-video 能把长视频切成可检索小段，这对混剪比直接塞整段素材更关键。

### 动画与混剪

动画 subagent 的结论是：P0 不要上大而全动画软件，先增强 FFmpeg motion effects 和 HTML/Canvas 模板。

推荐路线：

- P0：FFmpeg 本地动效 + D3/ECharts/Anime.js HTML 模板；
- P1：Revideo 优先，Motion Canvas 次之；
- P2：Blender/Grease Pencil、ComfyUI、RIFE/FILM 作为精品化补充。

### 前端工作台

- Dify、ComfyUI、React Flow、LangGraph Studio 的共同启发是：复杂 agent 系统需要可视化节点、运行状态、输入输出、错误和人工介入点。
- PIPI 不适合做普通官网，应该做 PIPI Studio：Evidence Board + Pipeline View + Script/Duo Editor + Storyboard + Timeline + Quality Gate。

## 模块级升级空间

### 1. 选题与信息抓取

现状：

- 已有 HN、arXiv、RSS、GitHub、YouTube、Reddit 等来源。
- 已有 AI 新闻过滤、daily digest、KB briefing。

主要问题：

- 信息源质量和可靠性还没有分层；
- 每条信息和后续脚本/素材/镜头之间的 lineage 不够硬；
- 抖音/B站平台趋势和真实用户反馈还没进入选题层。

升级方向：

- 给每个 source 加可信度、时效性、可视化素材潜力、版权风险评分；
- 建 `source_lineage_id`，贯穿 source -> claim -> script segment -> shot -> final frame；
- 把 KB 从“资料检索”升级成“选题记忆”：记录哪些选题讲过、表现如何、后续能不能追踪；
- 加平台热词/评论反馈回流，形成次日选题候选。

优先级：P0。

### 2. 研究包与证据链

现状：

- 有 `research_pack`、`story_package`、`material_contract`。
- 已经开始避免内部工程词、域名污染、空 URL 进入脚本。

主要问题：

- 还没有强制“每个观点必须能回到证据”；
- 脚本质量受 LLM/fallback 影响大；
- 证据不足时，有时仍会用动画/卡片补过去。

升级方向：

- 引入 claim-level evidence：每一句观点都挂 source span 或 material id；
- scorecard 增加 `unsupported_claim_count`、`source_backed_ratio`；
- 借鉴 RAGAS：做 faithfulness/context precision 本地规则版，后续再接 LLM judge；
- 证据不足时，先触发 backfill，不直接进入导演。

优先级：P0。

### 3. 素材抓取与素材库

现状：

- `material_scout` 已经能抓网页截图、source video、Wikimedia open video。
- `material_indexer` 已有 PySceneDetect、OpenCLIP optional、clip quality score。
- `material_curator` 已有 SentrySearch 风格的段落到素材匹配。

主要问题：

- ready 视频数量和质量仍不稳定；
- OpenCLIP 是 optional，Chroma 本地素材记忆还没真正成为默认能力；
- 抓来的素材没有长期沉淀，下一次还可能重复抓；
- 有些素材和字幕语义匹配仍不够准。

升级方向：

- 打开 `clip` extra 后，把 OpenCLIP embedding 存到本地素材库；
- 接 Chroma 或 Qdrant，把视频帧、截图、OCR、标题、来源、许可一起入库；
- 所有素材生成 `MaterialFingerprint`，避免重复下载/重复使用；
- `material_curator` 从 “lexical + visual score” 升级到 “lexical + CLIP + source trust + scene diversity + license risk”；
- backfill 根据缺口类型补抓：缺人物、缺产品界面、缺论文页面、缺真实视频、缺数据图。

优先级：P0。

### 4. 写稿与双人口播

现状：

- 单人/双人/圆桌 schema 已有；
- `dialogue_duo.md` 已有；
- `ensure_duo_speakers()` 能防止 duo 全变 narrator；
- `expression/voice/duo.py` 有双音色。

主要问题：

- 双人只是 speaker 轮换，还不是节目结构；
- 缺少“观众代理 vs 事实锚点”的对话规划；
- LLM 超时时 fallback 稿质量明显下降。

升级方向：

- 新增 `duo_conversation_planner`，位置在 `script_planner` 之后、`screenwriter` 之前；
- 新增 `ConversationTurn` metadata：intent、stance、evidence_ids、material_ids、emotion、handoff；
- 支持 Deep Dive / Brief / Critique / Debate 四种节目格式；
- 做本地 rule_duo_screenwriter，LLM 掉线时也能按资料包生成可用对话；
- 双人口播质量门：speaker balance、narrator leak、turn length、evidence bound rate、handoff smoothness。

优先级：P0。

### 5. Hook 与观众预测

现状：

- 已有 `audience`、`hook_engineer`、`quality/hook_frame.py`。
- 有人格评论预测，但还没和真实平台反馈闭环。

主要问题：

- 前 3 秒 hook 仍容易变成长句；
- audience prediction 还是生成式模拟，缺真实校准；
- AB test 主要停留在内部变体。

升级方向：

- 建 `hook_lab`：每条视频生成 3 个开头版本，单独渲染 3 秒片段；
- hook 分类：反常识、利益损失、站队冲突、事实纠错、巨大数字、悬念缺口；
- 让观众预测输出“会不会划走”的原因，不只输出评论；
- 反馈模块接真实完播/3 秒留存/评论，校准 persona 权重。

优先级：P1。

### 6. 导演与分镜

现状：

- `director.py` 已经很重，有素材注入、重复控制、opening asset、fallback 控制。
- 已经禁止很多内部卡片文本和低质量素材进入主线。

主要问题：

- 导演层规则太多，容易变成补丁堆；
- 视觉选择解释不够结构化；
- animation/card 和真实素材的边界还需要更硬；
- “字幕说什么，画面是什么”的逐段一致性还要提升。

升级方向：

- 把 director 拆成三个层：`shot_planner`、`material_router`、`motion_director`；
- 每个 shot 输出 `why_this_material`、`evidence_id`、`match_score`、`risk`；
- 不允许 `material_gap_card` 直接进用户画面；
- 增加 `shot_type`：evidence_video、evidence_screenshot、data_explainer、transition、reaction、quote、hook_frame；
- 每个 shot 必须有 `visual_role`：证明、解释、转场、情绪、总结。

优先级：P0。

### 7. 动画与混剪

现状：

- 已有 `motion_effects.py`，能做真实素材上的 punch、highlight、scan、split compare。
- 已有 `html_anim.py` 和 `animation.py`。

主要问题：

- 动画语言还不够像成熟科普短视频；
- 有些动画仍像卡片，不像在真实素材上做解释；
- 缺少统一 MotionSpec，导演不好稳定调用。

升级方向：

- 新增 `MotionSpec`：preset、source_asset、focus_rect、callouts、transition_in/out、beats；
- P0 扩 FFmpeg presets：
  - spotlight_rect
  - scroll_reveal
  - freeze_callout
  - split_compare
  - sticker_pop
  - flash_cut
  - kinetic_keyword
  - evidence_zoom_path
- P0 扩 HTML/Canvas 模板：D3/ECharts/Anime.js；
- P1 接 Revideo 模板服务；
- P1/P2 接 Motion Canvas 做高质量解释动画；
- ComfyUI 只做概念补图和风格底图，不作为证据画面。

优先级：P0。

### 8. 配音、音频与原素材声音

现状：

- 默认 edge-tts；
- CosyVoice 已接入但默认关闭；
- `audio/mixer.py` 有 BGM/SFX/duck 基础；
- duo 有双音色。

主要问题：

- TTS 节奏、情绪和断句还不够稳定；
- 双人口播没有自然 turn-taking；
- 原素材音频如何保留/duck/静音还需要规则；
- 音频质量没有独立 scorecard。

升级方向：

- edge-tts 保持默认稳定路线；
- CosyVoice / IndexTTS / F5-TTS / GPT-SoVITS 作为可选 voice backend；
- 建 `voice_director`：按 purpose 控制语速、停顿、情绪；
- 原素材音频默认 duck，只有发布会/采访/关键原声片段才 feature；
- 质量门加入：静音段、响度、峰值、语速、TTS failure、speaker distinction。

优先级：P1。

### 9. 字幕与对齐

现状：

- 已有 `subtitle_segmenter`；
- 已有 faster-whisper 默认、stable-ts/WhisperX optional；
- scorecard 有字幕越界、孤儿字幕、CPS 指标。

主要问题：

- 中文夹英文、品牌名、模型名仍容易断句不自然；
- 字幕和配音/画面有时感觉没贴住；
- 双人口播字幕样式还没完整产品化。

升级方向：

- 继续强化保护词表：OpenAI、Claude、GPT-5.5、Cyber、GitHub、arXiv、公司名、模型名；
- screenshot 密集画面自动缩短字幕，避免挡证据；
- stable-ts 作为“字幕打磨模式”；
- WhisperX 作为“正式精修模式”；
- duo 模式字幕加 speaker chip，不做聊天框大段堆叠。

优先级：P0/P1。

### 10. 渲染与时间线

现状：

- 有 `rendering/timeline.py`、`montage.py`、`reframe.py`、`motion_effects.py`。
- 已有 1080x1920、包装 UI、字幕烧录。

主要问题：

- 局部重渲染能力弱；
- 混剪节奏仍依赖 director 一次性生成；
- 片段之间转场语言需要统一；
- 视频时长和脚本/素材时长控制还需更透明。

升级方向：

- 生成 `timeline_manifest.json`，把 voice、shot、subtitle、motion、source audio 全部列清；
- 支持单 shot rerender；
- 使用 PySceneDetect 结果做源视频内部混剪；
- 加 transition dictionary：cut、flash、slide、zoom、match_cut、source_to_takeaway；
- 做 beat-aware edit：关键转折、数字、反问处加轻微 SFX 和转场。

优先级：P1。

### 11. 质检与自动修复

现状：

- `quality/scorecard.py` 已经检查分辨率、字幕、素材重复、真实素材比例等。
- 有 `critic` 和 `vision_critic`。

主要问题：

- 质量门还偏“发现问题”，自动修复能力不足；
- LLM fallback 被算成失败，但有时出片是可接受的；
- 缺少黄金样片集和回归标准。

升级方向：

- 建 `quality_repair_loop`：每个 scorecard issue 对应自动 repair action；
- 区分 `fallback_degraded` 和 `render_failed`；
- 建 golden set：5 个主题、每个主题 3 条参考视频；
- 质量门增加：证据链、画面语义匹配、动画边界、音画同步、原声 duck、版权风险；
- 引入 RAGAS 思路做 research/script faithfulness。

优先级：P0/P1。

### 12. 反馈与发布

现状：

- `publishing/` 有占位；
- `feedback/metrics.py` 和 `feedback/reweight.py` 仍是占位。

主要问题：

- 还没有真实平台数据回流；
- audience prediction 无法校准；
- A/B test 没有真实 outcome。

升级方向：

- 先做人工导入反馈：播放量、完播率、3 秒留存、评论样本；
- 再接平台抓取；
- 借鉴 PostHog：event、funnel、experiment、feature flag；
- 建 `ExperimentResult`：版本、假设、指标、结果、下一步；
- 把人工观看反馈写进 product knowledge。

优先级：P1/P2。

### 13. 前端 PIPI Studio

现状：

- FastAPI 已有 `/api/runs`、`/api/runs/stream`、历史 run、config 接口。
- `ui/web` 只有 README。

主要问题：

- 用户现在只能通过命令行和文件看结果；
- 无法人工快速改稿、换素材、重渲染单段；
- 无法看到每个 agent 的输入输出和失败原因。

升级方向：

- Vite + React + TypeScript；
- React Flow 做 Pipeline View；
- Evidence Board 展示 source/claim/material/shot；
- Script/Duo Editor 修改台词、speaker、intent、evidence；
- Storyboard Board 调整素材和 motion；
- Timeline Editor 第一版只做预览、片段时长、字幕/动效开关、局部重渲染；
- Quality Gate 页面展示问题和“一键修复”。

优先级：P0/P1。

### 14. 运行、追踪与产品记忆

现状：

- 有 `decision_trace`、cost tracker、phase snapshot、product knowledge。
- 本轮已经补了工程记忆文件。

主要问题：

- agent output 不是全部版本化 artifact；
- prompt 版本、模型、成本、latency、输入输出 hash 没有统一事件表；
- scorecard 还没自动进入 product knowledge。

升级方向：

- 建 `ArtifactRecord`：每个阶段产物都有 id、schema、hash、path、eval_state；
- 建 `RunEvent`：phase、agent、latency、model、cost、fallback、error；
- 每次跑完把 scorecard + 人工反馈写入 `product_experiments.jsonl`；
- 前端直接读这些 artifact 和 event。

优先级：P0。

## P0 可执行升级包

我建议下一轮直接做下面 6 件事：

1. `duo_conversation_planner`：把双人口播做成节目结构，而不是 speaker 轮换。
2. `MotionSpec`：把动效变成结构化指令，先驱动 FFmpeg/HTML 模板。
3. `material_memory`：OpenCLIP + Chroma/Qdrant，把素材变成本地长期记忆。
4. `claim_lineage`：每句脚本绑定 source/material，scorecard 检查 unsupported claim。
5. `quality_repair_loop`：scorecard issue 自动触发修复，不只是报告。
6. `PIPI Studio MVP`：Pipeline View + Evidence Board + Script Editor。

## 动画制作专项结论

用户给的抖音科普动画风格，不应该用“全 AI 生成视频”复刻。PIPI 最适合做的是：

真实素材主线 + 证据区域动效 + 数据解释动画 + 贴纸/字幕重锤 + 快速转场。

### P0

- 扩 `rendering/motion_effects.py`；
- 扩 `expression/visual/html_anim.py`；
- 引入 D3/ECharts/Anime.js 模板；
- 不新增重依赖。

### P1

- 建 `tools/motion-renderer/`；
- 接 Revideo；
- 可选接 Motion Canvas；
- Python 输出 `motion_spec.json`，Node 渲染 MP4，再回 PIPI 时间线。

### P2

- Blender/Grease Pencil 做栏目包装；
- ComfyUI 做概念图，不做证据图；
- RIFE/FILM 做转场补帧；
- Remotion 先不作为核心依赖，等授权边界确认。

## 风险边界

1. 不要让动画替代真实证据。
2. 不要让 ComfyUI 生成的图伪装成新闻素材。
3. 不要让 director 继续堆补丁，应该拆出更清晰的 planner/router/motion 层。
4. 不要先做漂亮前端再补数据结构，前端必须直接编辑结构化 artifact。
5. 不要把所有问题都交给 LLM，PIPI 应该尽量本地规则 + 可选大模型增强。

## 推荐执行顺序

```mermaid
flowchart TD
  A["claim_lineage / source-backed script"] --> B["material_memory / CLIP + vector DB"]
  B --> C["duo_conversation_planner"]
  B --> D["MotionSpec + FFmpeg/HTML effects"]
  C --> E["director split: planner/router/motion"]
  D --> E
  E --> F["quality_repair_loop"]
  F --> G["PIPI Studio MVP"]
  G --> H["feedback + product knowledge learning"]
```

## 参考来源

- NotebookLM Audio Overview: https://support.google.com/notebooklm/answer/16212820
- Google NotebookLM Audio Overview blog: https://blog.google/technology/ai/notebooklm-audio-overviews/
- Podcastfy: https://github.com/souzatharsis/podcastfy
- Open Notebook: https://github.com/lfnovo/open-notebook
- PodAgent: https://github.com/yujxx/PodAgent
- Motion Canvas: https://motioncanvas.io/docs/
- Revideo: https://docs.revideo.xyz/
- Revideo transitions: https://docs.re.video/api/core/transitions
- PySceneDetect: https://www.scenedetect.com/docs/latest/
- WhisperX paper: https://arxiv.org/abs/2303.00747
- Chroma docs: https://docs.trychroma.com/docs/overview/introduction
- RAGAS metrics: https://docs.ragas.io/en/latest/concepts/metrics/available_metrics/
- Dify: https://github.com/langgenius/dify
- React Flow: https://reactflow.dev/
- ComfyUI workflows: https://docs.comfy.org/development/core-concepts/workflow
