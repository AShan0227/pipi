# PIPI 产品手册

更新日期：2026-05-21

这份手册是 PIPI 的长期产品记忆入口。后续如果换窗口、上下文折叠，先读这份，再读最新 `engineering_memory_YYYY-MM-DD.md`。

## 一句话定位

PIPI 是一个面向短视频平台的可信知识内容生产系统。

它不是“凭空生成视频”的工具，而是把真实来源资料、网页、论文、新闻、开源项目、截图、视频素材，变成一条有观点、有节奏、能追溯来源的短视频。

核心路线：

```text
主题 -> 抓资料和素材 -> 基于素材写稿 -> 每句绑定来源和素材
-> 生成分段剪辑方案 -> 按段剪辑视频 -> 生成口播 -> 生成字幕
-> 合成包装 -> 质量检查 -> 发布 -> 用发布数据反哺下一次剪辑
```

## 北极星指标

PIPI 最终服务的是抖音/B站/小红书等平台发布效果。

北极星指标：

- 发布后点赞数。

辅助指标：

- 完播率。
- 3 秒留存率。
- 平均观看时长。
- 评论率。
- 转发/收藏率。
- 成片质量门通过率。
- 每句脚本有素材支撑的比例。
- 字幕、口播、画面一致率。

## 产品原则

1. 真实素材优先。
   网页截图、新闻页、论文页、GitHub 页面、官方博客、公开视频素材是主线。

2. 动画只做补充。
   没有真实素材时，可以用动画解释概念、数据、结构，但不能伪装成真实来源。

3. 不再生成丑资料卡。
   旧的“背景补充”“资料缺口”“Pipi 背景补充”类卡片要删除。宁愿补抓、改稿、留黑，也不要用假卡片糊弄。

4. 每句话必须能解释画面为什么出现。
   口播、字幕、画面必须按段绑定，不能字幕说论文，画面却是无关动画。

5. 视频素材要保留完整动作。
   不能把一个推门、操作、演示、人脸动作切一半。先做镜头切分，再选完整片段。

6. 本地优先。
   优先使用可本地部署、开源、可控的方案。付费 API 只作为能力不足时的增强。

7. 质量门必须暴露问题。
   正式测试时不要悄悄 fallback 成低质量视频。素材不足、文案无来源、字幕漂移，都应该被显式报出。

## 核心功能模块

### 1. 选题和信息抓取

作用：

- 根据主题抓取当天相关信息。
- 获取新闻、论文、GitHub、Hacker News、RSS、官方博客、视频来源等。

关键模块：

- `sources/`
- `agents/scout.py`
- `agents/material_scout.py`
- `agents/material_backfill.py`

成熟技术支持：

- RSS / HTTP 抓取。
- GitHub API / Trending。
- arXiv API。
- Hacker News API。
- yt-dlp / gallery-dl 作为后续视频源解析方向。
- browser harness / Playwright 作为网页截图和动态页面补充方向。

当前状态：

- 已经从“只抓信息”升级为“资料 + 素材一体化”。
- 已有来源页视频发现能力，可解析 `og:video`、`video source`、JSON-LD `contentUrl`。
- 还需要继续提高真实视频素材数量、多样性和稳定性。

### 2. 素材记忆和检索

作用：

- 把抓到的视频、截图、网页、图片沉淀成本地素材库。
- 后续同类主题可以复用。
- 给每句口播找最相关素材。

关键模块：

- `core/material_memory.py`
- `data/material_memory/`
- `agents/material_curator.py`

成熟技术支持：

- OpenCLIP：图文语义匹配。
- Chroma / Qdrant / LanceDB：本地向量库。
- PySceneDetect：把源视频切成镜头片段。
- FFmpeg：切片、抽帧、转码。

当前状态：

- SentrySearch 的“视频切片 + 向量库检索”思路已作为主方向。
- OpenCLIP + Chroma 有骨架，但还未完全打开成默认生产模式。
- PySceneDetect 已接入方向，但还要更深接入 material_curator。

### 3. 写稿和观点生成

作用：

- 根据抓到的真实资料写稿。
- 每一句都要对应来源和素材。
- 不应该先凭空写稿，再硬找素材。

关键模块：

- `agents/researcher.py`
- `agents/screenwriter.py`
- `agents/script_planner.py`
- `core/story_package.py`

成熟技术支持：

- 多模态大模型：根据素材和来源写稿。
- Podcastfy / NotebookLM 思路：source-grounded audio overview。
- 规则 fallback：LLM 不稳定时生成基础稿，但质量低于模型稿。

当前状态：

- 已经形成 source-grounded 写稿方向。
- 还需要把 claim lineage 做成硬门槛：每句脚本必须绑定来源、素材、证据。

### 4. 分段剪辑方案

作用：

- 把稿子拆成一段一段。
- 每段都有口播、字幕、素材、动效、时长、转场。
- 这是保证声音、字幕、画面一致的核心结构。

推荐数据结构：

```json
{
  "segment_id": "s03",
  "voice_text": "这次真正的信号不是模型变强，而是企业开始买单。",
  "subtitle_text": "企业开始买单",
  "source_ids": ["src_openai_blog_01"],
  "material_ids": ["shot_openai_page_03"],
  "visual_plan": "screenshot_callout",
  "motion_spec_id": "motion_s03",
  "start_ms": 8200,
  "end_ms": 12400
}
```

关键模块：

- `agents/director.py`
- `agents/material_curator.py`
- `quality/scorecard.py`

成熟技术支持：

- LLM 生成剪辑方案。
- RAG / claim lineage 检查。
- FFmpeg 执行剪辑。
- PySceneDetect 保证完整镜头。

当前状态：

- 已有分段导演层，但仍需继续防止素材重复、素材错配、后半段同素材过长。

### 5. 视频剪辑和混剪

作用：

- 根据分段剪辑方案，剪出每段画面。
- 使用真实视频、截图、滚动网页、轻动效、转场。
- 不把完整动作切坏。

关键模块：

- `rendering/`
- `expression/visual/`
- `style/transitions/`

成熟技术支持：

- FFmpeg：核心剪辑、缩放、裁切、合成。
- PySceneDetect：镜头切分。
- Revideo / Remotion / Motion Canvas：高级模板和程序化动画。

当前状态：

- FFmpeg 是当前稳定主线。
- Remotion/Revideo 已有 smoke 输出方向。
- Motion Canvas 还未成为正式 headless renderer。
- 需要继续把真实素材上的 punch-in、callout、tilt scroll、freeze-frame 标注做好。

### 6. 动画和动效

作用：

- 把文案、素材、节奏点转成可执行动效规格。
- 动效服务真实素材，而不是用丑卡片替代素材。

关键模块：

- `agents/motion_prompt_planner.py`
- `agents/motion_designer.py`
- `rendering/motion_effects.py`
- `style/motion_renderer/`

成熟技术支持：

- FFmpeg 本地动效：punch-in、pan、zoom、highlight、split compare。
- Remotion：React 生成 MP4，适合包装框、标题、字幕区、模板化视觉。
- Revideo：程序化模板渲染。
- Motion Canvas：解释型动画和口播同步。

当前状态：

- 已经从“直接拿稿子做动画”升级为“motion prompt planner -> MotionSpec”。
- 仍需继续提高动画审美，删除旧资料卡路径。

### 7. 口播

作用：

- 根据分段稿生成口播音频。
- 中英混合、全英文、全中文都要可用。

关键模块：

- `expression/voice/`
- `expression/voice/preprocess.py`

成熟技术支持：

- Edge TTS：当前稳定默认。
- CosyVoice：本地中文/中英混合候选。
- IndexTTS2：情绪和时长控制候选。
- Fish Speech：多语种候选。
- OpenAI TTS：云端高质量候选。

当前状态：

- 默认先用 Edge TTS。
- 已修复英文 voice 下 `Google/Microsoft` 被中文化导致漏读的问题。
- CosyVoice 已作为候选路线，但生产默认仍需谨慎。

### 8. 字幕

作用：

- 字幕来自口播内容，不是单独乱写。
- 字幕位置固定，避免遮挡主体视频。
- 字幕要跟口播时间点一致。

关键模块：

- `rendering/subtitle_segmenter.py`
- `tests/test_subtitle_segmenter.py`
- `tests/test_voice_subtitle_stress.py`

成熟技术支持：

- faster-whisper：默认词级时间戳。
- stable-ts：字幕精修、静音边界处理。
- WhisperX：强制对齐，高质量但较重。
- ASS 字幕渲染。

当前状态：

- 已经独立出 subtitle_segmenter。
- 2026-05-21 做过 300 轮字幕/语音/对齐压力测试，voice/chunk/alignment issues 均为 0。
- 仍需在完整视频链路中继续验证最终 ASS 是否溢出。

### 9. 包装框和 UI

作用：

- 保持固定 PIPI 播客外框风格。
- 主视频区域、字幕区、底部总标题分开。
- 底部总标题是整条视频核心总结，不是逐句字幕。

当前约束：

- 顶部固定：`PIPI 播客`。
- 外框暂时固定，不要随意改风格。
- 字幕和底部大标题不能混用。
- 视频内容不能被外框裁掉关键信息。

### 10. 质量门和反馈学习

作用：

- 发布前检查问题。
- 发布后记录点赞等数据，让系统知道哪种剪辑更受欢迎。

关键模块：

- `quality/scorecard.py`
- `data/product_knowledge/product_experiments.jsonl`
- `data/product_knowledge/product_actions.jsonl`

成熟技术支持：

- Ragas 思路：faithfulness / context precision。
- 自定义 scorecard。
- timeline manifest。
- 发布后手动或自动录入抖音指标。

当前状态：

- 质量门方向已明确。
- 还需要建立发布后反馈字段：视频版本、剪辑策略、主题、发布时间、点赞数、完播率等。

## 推荐正式生产流程

1. 输入主题。
2. `producer` 明确选题角度和受众。
3. `scout/material_scout` 抓资料和素材。
4. 若 ready 素材不足，先 `material_backfill` 二次补抓。
5. `researcher` 整理来源和证据。
6. `screenwriter/script_planner` 根据素材写稿。
7. `claim_lineage` 检查每句是否有来源和素材。
8. `director/material_curator` 生成逐段剪辑方案。
9. `PySceneDetect` 切分源视频，保证完整镜头。
10. `editor/renderer` 生成无字幕视频主轨。
11. `voice` 生成口播。
12. `subtitle_segmenter` 根据口播生成字幕。
13. 合成视频、口播、字幕、包装框。
14. `quality/scorecard` 检查字幕溢出、素材错配、重复素材、黑屏、分辨率、时长。
15. 生成 timeline manifest。
16. 发布后录入点赞、完播、评论，写入实验记录。

## 后续新窗口接手 checklist

先读：

1. `data/product_knowledge/pipi_product_manual.md`
2. `data/product_knowledge/engineering_memory_2026-05-21.md`
3. `data/product_knowledge/product_backlog.md`
4. `docs/product-knowledge-operating-loop.md`

先跑：

```bash
cd /Users/sylvan/Documents/Playground/播客
./.venv/bin/python -m pytest tests/test_voice_preprocess.py tests/test_subtitle_segmenter.py tests/test_subtitle_timeline.py tests/test_subtitle_aligners.py tests/test_voice_subtitle_stress.py -q
```

完整链路命令：

```bash
cd /Users/sylvan/Documents/Playground/播客
./.venv/bin/python cli.py run --brief "20260519 AI大事" --aspect portrait
```

完整链路重点检查：

- 是否抓到真实素材。
- 是否二次补抓。
- 每句口播是否绑定素材。
- 是否还有丑资料卡。
- 是否有字幕溢出。
- 口播、字幕、画面是否同步。
- 后半段是否重复同一个素材。
- 开头 3 秒是否有明确钩子。
- 输出是否 1080x1920。

## 当前优先级

P0：

- 修稳完整链路。
- 提高真实视频素材质量和多样性。
- 把素材和脚本绑定做成硬门槛。
- 删除残留丑资料卡路径。
- 让 PySceneDetect 切片正式服务 material_curator。

P1：

- 打开 OpenCLIP + Chroma 默认素材记忆库实验。
- 加 timeline manifest 和发布反馈学习。
- 升级 Remotion/Revideo 高级模板。
- 继续调优中英混合 TTS。

暂缓：

- 电影混剪模式。
- 氛围情感视频模式。
- ComfyUI 作为新闻主线能力。

## 重要提醒

后续 AI 不要把 PIPI 理解成普通“AI 视频生成器”。

PIPI 的核心竞争力是：

```text
真实资料包 -> 有观点的稿子 -> 逐段素材匹配 -> 可追溯混剪 -> 质量门 -> 发布反馈学习
```

如果某次改动破坏了这条链路，即使视频能生成，也不是 PIPI 想要的产品方向。
