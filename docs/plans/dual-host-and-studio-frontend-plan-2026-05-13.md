# PIPI 双人口播与前端工作台顶级方案

日期：2026-05-13

## 结论

PIPI 已经有“双人口播”的骨架，但还不是一个完整产品模式。当前能力包括：

- `core/state.py` 已有 `Speaker.NARRATOR / OLD_P / XIAO_PI` 和 `dialogue_mode: single | duo | roundtable`。
- `prompts/screenwriter/dialogue_duo.md` 已有双人编剧 prompt。
- `core/quality_guards.py` 已有 `ensure_duo_speakers()`，能避免 duo 模式全变成 narrator。
- `expression/voice/duo.py` 已有两种 edge-tts 音色和 CosyVoice 回退入口。
- `ui/api/studio.py` 的 `RunRequest` 已经支持 `dialogue_mode`。

现在缺的不是“开关”，而是完整的“双人节目导演层”：谁负责事实，谁负责质疑，什么时候反问，什么时候抬杠，什么时候收束观点，什么时候让画面切证据。

前端也不是从零开始。后端已有 FastAPI、SSE run stream、历史 run 查询、品牌配置接口；`ui/web` 目前只是占位。最合理的前端不是普通网站，而是 PIPI Studio：一个 Evidence-to-Clip 创作驾驶舱。

## 参考项目与可吸收点

### NotebookLM Audio Overview

官方说明里，Audio Overview 的 Deep Dive 是“两位 host 围绕来源内容 unpack and connect topics”，并且还有 Brief、Critique、Debate 等格式。这说明双人口播的核心不是两个人轮流念稿，而是用角色关系帮助观众理解来源材料。

可吸收：

- 两人围绕同一组 source 解释、连接、质疑；
- 支持 Deep Dive / Brief / Critique / Debate 四种节目模式；
- 可以一边听，一边查看引用和来源。

参考：https://support.google.com/notebooklm/answer/16212820

### Podcastfy

Podcastfy 是开源 Python 项目，目标是把网站、PDF、图片、YouTube、文本等多源内容转成多语言音频对话。它支持自定义 conversation、style、voices，并且能接本地 LLM 和多种 TTS。

可吸收：

- 多源资料 -> 对话稿；
- conversation/style/voice 可配置；
- Python-first，和 PIPI 架构更贴近；
- 适合作为 `podcastfy_screenwriter` 的经验来源，而不是整套替换 PIPI。

参考：https://github.com/souzatharsis/podcastfy

### Open Notebook

Open Notebook 是开源、可本地部署的 NotebookLM 替代品，强调本地控制、多模型、多模态内容、向量搜索、REST API，并支持 1-4 speakers with custom profiles。

可吸收：

- “资料库 + 笔记 + 对话 + podcast”的完整产品形态；
- speaker profile 和 episode profile；
- REST API + Next.js 前端的产品组织方式；
- 对 PIPI 前端很有参考价值。

参考：https://github.com/lfnovo/open-notebook

### PodAgent

PodAgent 的思路是模拟 talk show：一个 host 加多个 guests，生成多观点、合适音色、SFX 和 BGM 的节目。

可吸收：

- 不止 speaker alternation，而是 host/guest 角色、观点、音效、背景音乐一起调度；
- 双人模式可以从“老 P + 小皮”扩展到 roundtable。

参考：https://github.com/yujxx/PodAgent

### React Flow

React Flow 是 MIT 开源的 node-based UI 库，内置拖拽、缩放、选择、删除、minimap、controls 等能力。

可吸收：

- PIPI 的 agent pipeline 可视化；
- 每个 agent 节点展示输入、输出、错误、耗时、成本、素材产物；
- 点击节点打开右侧 inspector。

参考：https://reactflow.dev/

### DesignCombo React Video Editor

DesignCombo 的 React Video Editor 参考了 CapCut/Canva 类编辑体验，功能包括 timeline editing、effects/transitions、multi-track、export、real-time preview。

可吸收：

- 时间线交互和多轨结构；
- 素材、字幕、音频、动效分轨；
- 先借鉴交互结构，谨慎直接深度依赖授权不够清晰的部分。

参考：https://github.com/designcombo/react-video-editor

### Motion Canvas / Revideo / PySceneDetect / WhisperX

- Motion Canvas：TypeScript 动画，可以用 web editor 同步音频，适合解释型动画。
- Revideo：程序化视频编辑框架，适合模板化渲染和前端预览。
- PySceneDetect：把真实视频按镜头切成小段，利于混剪。
- WhisperX：VAD + 强制对齐 + 词级时间戳，适合字幕精修。

参考：

- https://motioncanvas.io/
- https://docs.revideo.xyz/
- https://www.scenedetect.com/docs/cli.html
- https://arxiv.org/abs/2303.00747

## 双人口播顶级方案

### 产品目标

双人口播不是“一个稿子拆给两个人念”。它应该解决三个问题：

1. 让复杂资料更好懂：一个人讲事实，一个人问观众会问的问题。
2. 让视频更抓人：用反问、冲突、误解纠正制造节奏。
3. 让内容更可信：每个观点仍然绑定证据来源，不能为了聊天感乱编。

### 推荐角色

#### 老 P

定位：事实锚点、技术理性派、证据解释者。

负责：

- 引用来源；
- 解释数字；
- 纠正夸张说法；
- 给出行业判断。

语气：

- 稳；
- 克制；
- 像懂行的人在拆解。

#### 小皮

定位：观众代理、吐槽质疑派、节奏推动者。

负责：

- 开头抛钩子；
- 追问“这和我有什么关系”；
- 把抽象概念类比成人话；
- 代表观众质疑。

语气：

- 短；
- 快；
- 有反问；
- 不负责长篇解释。

### 新增核心模块：`duo_conversation_planner`

位置建议：`script_planner` 之后，`screenwriter` 之前。

输入：

- `story_package`
- source claims
- material pack
- audience prediction
- desired format: `deep_dive | brief | critique | debate`

输出：结构化 conversation plan。

建议 schema：

```json
{
  "mode": "duo",
  "format": "debate",
  "turns": [
    {
      "speaker": "xiao_pi",
      "intent": "hook_question",
      "text_goal": "用一句反问提出当天最大矛盾",
      "evidence_ids": ["src_01"],
      "visual_need": "代表性视频或来源截图",
      "emotion": "curious_sharp",
      "target_seconds": 2.8,
      "handoff_to": "old_p"
    }
  ]
}
```

### 新增脚本结构：`ConversationTurn`

不要只靠 `Segment.speaker`。建议保留 Segment，但在 duo 模式里增加更细的 turn metadata：

- `speaker`
- `intent`
- `stance`
- `text`
- `evidence_ids`
- `material_ids`
- `interruption`
- `emotion`
- `tts_style`
- `target_seconds`
- `subtitle_style`
- `visual_action`

这样导演层就知道：这句话是质疑、纠正、引用、解释，还是 punchline。

### 节奏规则

- 前 3 秒必须由小皮先发问，老 P 用半句反转接住。
- 单个 turn 2-8 秒，最长不超过 12 秒。
- 连续同一 speaker 不超过 2 个 turn。
- 每 20-30 秒至少出现一次“观众疑问”。
- 每 45-60 秒至少出现一次“立场冲突或反方观点”。
- 每个事实型 turn 必须绑定 evidence_id。
- 每个吐槽型 turn 必须绑定前后事实，不能独立乱飞。

### 推荐节目格式

#### Deep Dive

适合：复杂 AI 新闻、技术发布、论文、模型能力解释。

结构：

1. 小皮：钩子反问；
2. 老 P：事实；
3. 小皮：误解或观众疑问；
4. 老 P：拆解；
5. 两人：判断和影响。

#### Debate

适合：争议选题、公司竞争、开源闭源、价格战。

结构：

1. 小皮站观众/质疑侧；
2. 老 P 站行业/数据侧；
3. 中段互相拆观点；
4. 结尾不是谁赢，而是给观众一个判断框架。

#### Critique

适合：产品、论文、商业动作评测。

结构：

1. 老 P 讲优点；
2. 小皮挑问题；
3. 老 P 判断哪些问题是真问题；
4. 小皮给观众化结论。

### 配音方案

短期：

- 继续用 edge-tts 双音色；
- 两人分段生成音频；
- 用 `audio/mixer.py` 做短停顿、轻微 overlap、响度归一。

中期：

- CosyVoice 做中文自然度和情绪控制；
- IndexTTS 做更强的情绪/时长控制；
- GPT-SoVITS 或 F5-TTS 做本地声音克隆。

重点不是先追求音色多高级，而是先解决：

- 两个人声要明显可区分；
- 小皮快，老 P 稳；
- 两人转场要像聊天，不像拼接；
- 原素材音频默认 duck，不要压过口播。

### 字幕与视觉

双人口播字幕不要变成满屏聊天框。

建议：

- 字幕仍放在统一字幕区；
- 左侧加小 speaker chip：老 P 青色，小皮黄色；
- 不要每句话都加大头像；
- 只有观点冲突处使用双栏 mini debate；
- 真实素材仍然是主画面，双人身份只是辅助理解。

### 质量门

新增 duo 质检项：

- `speaker_balance`: 两人占比不能一边倒。
- `turn_duration_max`: 单 turn 不超过 12 秒。
- `narrator_leak`: duo 模式不能大量 narrator。
- `evidence_bound_rate`: 事实 turn 必须有来源。
- `banter_grounded_rate`: 吐槽必须依附事实。
- `voice_distinction_score`: 两人音色/语速可区分。
- `handoff_smoothness`: 转场不能突兀。

## 前端工作台顶级方案

### 产品定位

前端不做官网，不做花架子首页。它应该是 PIPI Studio，一个真实可用的创作驾驶舱：

从选题、抓资料、写稿、选素材、排分镜、调字幕、预览、质检、AB test 到导出，都在一个工作台里完成。

### 推荐技术栈

第一版：

- Vite + React + TypeScript
- Tailwind + shadcn/ui
- TanStack Query
- Zustand
- React Flow
- SSE 连接现有 `/api/runs/stream`
- 原生 `<video>` + 自研轻量时间线

第二版：

- 引入更强时间线编辑能力；
- 借鉴 DesignCombo 的多轨结构；
- 引入 Motion Canvas / Revideo 做高级模板预览；
- 对 shot、subtitle、audio、effects 做局部 rerender。

### 核心页面

#### 1. Project Dashboard

用途：管理每条视频项目。

功能：

- 新建项目；
- 选择主题；
- 选择模式：单人 / 双人 / 圆桌；
- 选择格式：Deep Dive / Brief / Critique / Debate；
- 选择目标平台和时长；
- 查看历史 run、评分、失败原因。

#### 2. Pipeline View

用途：看 agent 在干什么。

形式：React Flow 图。

节点：

- scout
- trend
- researcher
- material_scout
- material_indexer
- material_curator
- screenwriter
- duo_conversation_planner
- director
- voice
- subtitle
- montage
- scorecard

每个节点展示：

- status；
- latency；
- errors；
- fallback；
- input/output artifact；
- retry 按钮。

#### 3. Evidence Board

用途：解决“素材到底从哪来，为什么用这段”。

功能：

- source list；
- source credibility；
- claim list；
- screenshot/video/material thumbnails；
- 每句脚本绑定的 evidence；
- 缺素材段落一键 backfill。

#### 4. Script & Duo Editor

用途：改稿、改角色、改节目节奏。

功能：

- 左侧脚本 turn list；
- speaker 切换；
- intent 切换；
- 每句 evidence 引用；
- TTS preview；
- 一键转成 duo；
- 一键从 duo 改回 single；
- 查看“观众会问什么”。

#### 5. Storyboard / Director Board

用途：解决“字幕说这个，画面为什么不是这个”。

功能：

- 每段脚本对应 shot；
- 当前选中素材；
- 候选素材列表；
- OpenCLIP/Chroma 匹配分；
- 视觉动作：原视频、截图滚动、高亮、split compare、freeze frame；
- 一键替换素材；
- 一键禁止某类卡片。

#### 6. Timeline Editor

用途：最终人工微调。

轨道：

- main video；
- screenshots；
- motion effects；
- subtitles；
- voice；
- original audio；
- BGM；
- SFX；
- title/package UI。

第一版只做：

- 预览；
- 拖动片段顺序；
- 修改片段时长；
- 开关字幕/动效；
- 局部重渲染。

#### 7. Quality Gate

用途：出片前检查。

检查项：

- source-backed ratio；
- 素材字幕匹配；
- 字幕越界；
- 同素材重复；
- image_motion 占比；
- fallback 占比；
- LLM 超时；
- 分辨率；
- 音画同步；
- 平台风险。

### 新增 API 建议

现有 API 已经有：

- `POST /api/runs`
- `POST /api/runs/stream`
- `GET /api/runs`
- `GET /api/runs/{run_id}`
- `GET /api/config/brand`
- `GET /api/config/studio`

建议补：

- `GET /api/runs/{run_id}/artifacts`
- `GET /api/runs/{run_id}/timeline`
- `PATCH /api/runs/{run_id}/script`
- `PATCH /api/runs/{run_id}/shots/{shot_id}`
- `POST /api/runs/{run_id}/preview/shot`
- `POST /api/runs/{run_id}/preview/tts`
- `POST /api/runs/{run_id}/rerender`
- `POST /api/runs/{run_id}/quality/fix`
- `POST /api/runs/{run_id}/ab`

### UI 风格

PIPI Studio 应该像专业创作工具，不像营销 landing page。

建议：

- 暗色背景；
- 左侧项目导航；
- 顶部 run 状态条；
- 中间主工作区；
- 右侧 inspector；
- 底部 timeline；
- 所有 agent 输出都能追到 artifact；
- 所有人工修改都写回 decision trace。

不要做：

- 大 hero；
- 装饰性卡片堆叠；
- 无法操作的漂亮 dashboard；
- 只展示结果，不展示证据链。

## 推荐排期

### P0：双人口播可用化

1. 新增 `duo_conversation_planner`。
2. 扩展 `Segment` 或新增 `ConversationTurn` metadata。
3. 修改 screenwriter：不直接生成完整聊天稿，而是按 conversation plan 生成。
4. 修改 voice mixer：支持 speaker pause、overlap、duck。
5. 修改字幕：speaker chip + 颜色，不做满屏聊天框。
6. 增加 duo 质量门和测试。

### P1：PIPI Studio 第一版

1. 创建 `ui/web` React 工程。
2. 接 `/api/runs/stream`。
3. 做 Project Dashboard。
4. 做 Pipeline View。
5. 做 Evidence Board。
6. 做 Script Editor。
7. 做基础视频预览。

### P2：素材与时间线编辑

1. Storyboard Board。
2. Timeline Editor。
3. 单 shot rerender。
4. 字幕/音频局部 preview。
5. 素材替换和 backfill。

### P3：高级创作能力

1. Deep Dive / Critique / Debate 节目模板。
2. Motion Canvas / Revideo 高级动画模板。
3. OpenCLIP + Chroma 视觉语义素材库。
4. WhisperX 精修字幕。
5. 发布后反馈回流。

## 最优判断

先做双人口播的“节目结构”，再做前端。

原因：

- 如果双人只是轮流念稿，前端做得再好也救不了内容；
- 如果先把 `ConversationTurn`、evidence、material、voice、subtitle 结构打通，前端就能直接编辑这些结构；
- 前端第一版应该服务现有链路，不要反过来绑架后端。

最推荐的下一步：

1. 实现 `duo_conversation_planner`；
2. 给 duo 模式跑一条 0509 AI 大事完整视频；
3. 再搭 PIPI Studio 的 Pipeline View + Script Editor；
4. 用前端人工修一次双人口播脚本和素材；
5. 把人工修改写回 product knowledge，形成长期学习。
