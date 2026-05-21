# PIPI 工程记忆：2026-05-21 字幕/语音/对齐专项与当前完成状态

这份文件保存 2026-05-21 当前上下文，避免后续项目周期过长、窗口折叠后丢失。上一份工程记忆是 `data/product_knowledge/engineering_memory_2026-05-20.md`。

## 当前产品方向

PIPI 继续按“可信知识内容的 Evidence-to-Clip 系统”推进。

核心路线不变：

```text
主题 -> 真实资料/素材抓取 -> source-grounded 写稿 -> 每句脚本绑定素材 -> 分段剪辑方案 -> 口播 -> 字幕 -> 包装合成 -> 质量门 -> 发布反馈学习
```

当前判断：

- PIPI 不应该主要依赖“凭空 AI 生成视频”。
- 真实网页、论文、新闻、开源项目、视频素材和截图仍然是主线。
- 动画、动效、空镜和 AI 补图只做补充，不能伪装成真实来源。
- 后续发布到抖音后，点赞、完播、评论、转发等平台反馈要反哺剪辑策略。

## 当前已经落地的关键能力

### 资料和素材层

- `material_scout` 已从“信息抓取”升级为“资料 + 素材一体化”入口。
- 已接入 source page video discovery，能从来源页 `media_urls`、`og:video`、`video source`、JSON-LD `contentUrl` 提取直链视频。
- 已建立 `material_backfill` 闭环：初抓素材不足时，可根据 story package / material gap 生成二次补抓请求。
- 已引入 SentrySearch 思路：素材先入库、切片、检索，再交给导演层，不在 director 层硬塞视频。
- OpenCLIP / Chroma / material memory 方向已有骨架，默认生产模式仍需继续稳定化。
- PySceneDetect 已接入源视频切片路线，用于后续把完整视频拆成更适合混剪的动作片段。

### 写稿和脚本层

- 当前写稿思路是 source-grounded，不让模型凭空编稿。
- 已有 rule screenwriter / Podcastfy-inspired fallback，DeepSeek 或 Codex CLI 不稳定时仍能出稿。
- 已建立 story package / claim lineage 的方向：每段口播要能追溯来源和素材。
- 仍需继续加强：每一句脚本和素材的绑定必须成为硬门槛，否则会出现“字幕说论文、画面不是论文”的错位。

### 导演和剪辑层

- 目标从“素材堆叠”升级为“逐段素材匹配 + 完整动作片段 + 混剪节奏”。
- 已强调：不要切半个动作，如推门、转身、演示步骤等要保留完整镜头。
- 已加 quality repair / scorecard / no fallback mode 的方向，避免失败时悄悄生成低质量保底片。
- 仍需继续加强：素材重复、后半段同一素材过长、截图过多、真实视频比例不足。

### 动效和动画层

- `motion_prompt_planner` 已成为动画提示词/动效规格撰写层。
- 它负责把口播、素材、画面类型、节奏点翻译成结构化 `pipi.motion_prompt.v1`，不是把整句文案搬上屏。
- `motion_designer` 消费 planner 输出，生成 `pipi.motion.v1` MotionSpec。
- native FFmpeg renderer 是当前稳定默认。
- Remotion backend 已能真实 smoke 输出 MP4。
- Revideo backend 已能真实 smoke 输出 MP4。
- Motion Canvas 依赖已装，但还未成为 headless production renderer。
- 旧的丑资料卡/保底卡片应持续删除，不能在无素材时随便生成“背景补充/资料缺口”字样卡片。

### 语音、字幕和对齐层

本轮 2026-05-21 重点完成字幕断句、语音断句、语音字幕对齐专项。

已做：

- 继续使用独立 `rendering/subtitle_segmenter.py` 作为“字幕导演”。
- 词级时间戳路径继续支持 faster-whisper / stable-ts / WhisperX 后端入口。
- `expression/voice/preprocess.py` 修复 TTS 自然断句：
  - `不是...而是...` 不再被读成 `而，是`。
  - `真不是`、`重点不是` 不再被硬插停顿。
  - `放到但是前面/后面` 不再被误断成 `放到，但是前面/后面`。
  - `但是这个词` 不再被误断成 `但是，这个词`。
  - `在这里` 不再被误断成 `在，这里`。
- 英文 TTS 模式修复：
  - `Google`、`Microsoft` 等英文词在英文 voice 下不再被中文化。
  - 英文目标语音会尽量翻译/清理残留中文片段，避免 en-US voice 跳词。
- 字幕断句修复：
  - `断在`、`奇怪的位置`、`反复调用`、`影响口播和字幕对齐` 等不再拆坏。
  - `为什么` 不再被切成 `为什/么`。
  - `37,671次` 这类千分位数字不再切成 `37 / 671次`。
  - `判断框架`、`立刻出戏`、`画面对上`、`迁移到主窗口` 不再被误拆。
  - `Google和Microsoft`、`GCP Vertex AI` 等品牌并列/产品名不再被切碎。
  - `几毛钱` 这类完整短口语金额不再被当成孤儿字幕。
- 对齐修复：
  - `_cap_overlong_cues()` 不再为了满足最小时长越过下一条字幕起点。
  - 增加最终 no-overlap 保护，避免 ASS 渲染时字幕轻微叠帧。

验证：

```text
./.venv/bin/python -m pytest tests/test_voice_preprocess.py tests/test_subtitle_segmenter.py tests/test_subtitle_timeline.py tests/test_subtitle_aligners.py tests/test_voice_subtitle_stress.py -q

65 passed, 30 warnings
```

专项压力测试：

```text
rounds: 300
voice_issues: 0
chunk_issues: 0
alignment_issues: 0
bridged_cues: 28
```

注意：

- 这次只跑了字幕/语音/对齐专项，没有生成视频。
- 当时机器上已有重 `ffmpeg` 合成任务运行，所以没有额外抢全链路资源。
- `bridged_cues` 是字幕空窗桥接修复次数，不是错误。

## 当前测试基准

字幕/语音/对齐专项当前基准：

- 语音断句坏模式为 0。
- 字幕切块坏模式为 0。
- 字幕时间窗 overlap / large gap / coverage 问题为 0。
- 品牌名、中英混合、金额、数字、转折句、介词短语已有回归测试覆盖。

核心测试文件：

- `tests/test_voice_preprocess.py`
- `tests/test_subtitle_segmenter.py`
- `tests/test_subtitle_timeline.py`
- `tests/test_subtitle_aligners.py`
- `tests/test_voice_subtitle_stress.py`

## 当前未完成/下一步

### P0

1. 全链路再跑 5-10 条不同主题，检查字幕专项修复是否稳定进入最终视频。
2. 将素材和脚本绑定设为硬门槛：没有对应素材的句子要回到补抓或改稿，不直接交给 director。
3. 提升真实视频素材比例和多样性，不在 director 层硬塞视频。
4. 把 PySceneDetect 切片结果正式纳入 material_curator，按每句口播选完整动作片段。
5. 删除残留丑卡片/资料卡路径，空素材宁愿留黑或回补抓，也不要生成假来源卡片。

### P1

1. 打开 OpenCLIP + Chroma 的默认素材记忆库实验。
2. 建立成片 timeline manifest：每个片段记录素材、口播、字幕、动效、质量分。
3. 发布后记录抖音点赞/完播/评论，把反馈写回 product experiments。
4. 给 Remotion/Revideo 模板增加更高级的截图 callout、倾斜滚动、轻推拉、遮罩转场。
5. CosyVoice / IndexTTS2 继续作为中英混合和情绪 TTS 候选，Edge TTS 仍是当前稳定默认。

### 暂停项

- 电影解说/电影混剪模式暂停，不污染 AI 新闻主线。
- 氛围情感视频模式暂停，后续单独开 `content_mode=mood_video`。
- ComfyUI 只保留为概念补图/风格底图能力，不作为新闻真实证据。

## 给下一个窗口的接手提示

如果上下文折叠或换窗口，先读：

1. `data/product_knowledge/engineering_memory_2026-05-21.md`
2. `data/product_knowledge/engineering_memory_2026-05-20.md`
3. `data/product_knowledge/product_backlog.md`
4. `docs/product-knowledge-operating-loop.md`

接手后不要先生成视频，先跑：

```bash
./.venv/bin/python -m pytest tests/test_voice_preprocess.py tests/test_subtitle_segmenter.py tests/test_subtitle_timeline.py tests/test_subtitle_aligners.py tests/test_voice_subtitle_stress.py -q
```

如果通过，再跑一条完整链路视频，并重点检查：

- 字幕是否断在奇怪位置；
- 英文品牌名是否漏读；
- 口播和字幕是否对齐；
- 画面是否和每句口播对应；
- 是否还有丑资料卡/背景补充卡片；
- 后半段是否素材重复。
