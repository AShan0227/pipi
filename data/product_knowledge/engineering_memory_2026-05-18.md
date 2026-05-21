# PIPI 工程记忆：2026-05-15 至 2026-05-18 方案折叠与参考视频基准

这份文件用于保存 2026-05-15 到 2026-05-18 之间关于 PIPI 播客项目的关键上下文，作为后续继续开发的永久记忆。上一份工程记忆是 `data/product_knowledge/engineering_memory_2026-05-13.md`。

## 折叠后的当前产品定位

PIPI 继续定位为可信知识内容的 Evidence-to-Clip 系统，但当前方案进一步收敛为：

> 主题 -> 内容方案 -> 素材需求 -> 抓素材 -> 完整镜头/动作单元分析 -> 根据素材写稿 -> 每句稿子绑定素材和镜头 -> TTS -> 时间协调 -> 无字幕剪辑 -> 口播字幕 -> 最终合成 -> 质检 -> 发布反馈学习。

核心不是“自动生成一堆卡片视频”，而是把真实来源、真实素材、口播和字幕通过同一个 segment contract 对齐。

## 用户已明确的成片要求

1. 主画面偏横屏录屏比例。
2. 保留 PIPI 外框。
3. 字幕可以放在视频外一点，避免遮挡主视频。
4. TTS 先用默认声音。
5. 不保留原素材视频原声，只用 PIPI 自己的口播。
6. 字幕内容就是口播内容。
7. 视频内容、口播、字幕三者必须对应。
8. 剪辑不能把一个完整动作切一半，例如推门、走入、拿东西、摔倒、展示结果这类动作必须完整保留。
9. 完整流程必须从用户给主题开始：先根据主题想内容方案，再根据方案抓素材和写稿，之后才进入 TTS、剪辑、字幕、合成。

## 12 条参考视频检查结果

用户提供的参考素材位于下载目录：

- `/Users/sylvan/Downloads/素材1.mov`
- `/Users/sylvan/Downloads/素材2.mov`
- `/Users/sylvan/Downloads/素材3.mov`
- `/Users/sylvan/Downloads/素材4.mov`
- `/Users/sylvan/Downloads/素材5.mov`
- `/Users/sylvan/Downloads/素材6.mov`
- `/Users/sylvan/Downloads/素材7.mov`
- `/Users/sylvan/Downloads/素材8.mov`
- `/Users/sylvan/Downloads/素材9.mov`
- `/Users/sylvan/Downloads/素材10.mov`
- `/Users/sylvan/Downloads/素材11.mov`
- `/Users/sylvan/Downloads/素材12.mov`

检查结论：

- 12 条均为 `.mov` 视频。
- 分辨率均为 `3024x1836`。
- 时长范围约 `44s` 到 `264s`。
- `ffprobe` 检查到这些文件只有视频流，没有音频流。因此当前只能学习画面结构、字幕视觉和剪辑节奏，不能从这批文件学习原声/配音处理。
- 已抽帧生成过 contact sheet 到 `/tmp/pipi_ref_sheets/`，用于观察参考视频风格。

从参考视频里提炼出的风格基准：

- 真实视频是主体，不是资料卡主体。
- 多数片段会保留完整动作，而不是机械按固定秒数截断。
- 横屏和竖屏素材混用时，竖屏素材常用模糊背景填满，不硬裁掉主体。
- 字幕与画面信息相关，且不应遮挡主体动作。
- 动画只做标题、重点强调、轻解释，不应该成为主内容。
- 开头通常直接给强信息或标题，快速告诉观众看点。

## 完善后的可落地链路

后续 PIPI 的每一步交接必须是结构化产物，不允许只靠 director 临场发挥。

| 阶段 | 输出 | 作用 | 技术栈 |
| --- | --- | --- | --- |
| 主题输入 | `TopicBrief` | 明确主题、时长、风格 | Pydantic、producer |
| 内容策划 | `ContentPlan` | 先想讲法，不直接写稿 | LLM JSON、本地规则兜底 |
| 素材需求 | `MaterialNeedList` | 把方案变成具体素材需求 | Pydantic、story_package.visual_needs |
| 素材抓取 | `MaterialPack` | 按需求抓真实来源和素材 | yt-dlp、Playwright、trafilatura、RSS/API、GitHub/arXiv |
| 素材可用性检查 | `VerifiedMaterialPack` | 确认文件可用、可播放、来源可信 | ffprobe、ffmpeg、hash 去重 |
| 完整镜头分析 | `ActionUnitIndex` | 从视频里切出完整动作单元 | PySceneDetect、OpenCV 光流、FFmpeg |
| 素材语义索引 | `MaterialSemanticIndex` | 给完整镜头打语义标签 | OpenCLIP/CLIP、OCR、Chroma/Qdrant |
| 按素材写稿 | `SegmentScript` | 每句话基于已有素材和来源 | LLM、本地 rule screenwriter、material_contract |
| 覆盖检查 | `CoverageReport` | 缺素材就补抓或改稿 | material_backfill、CLIP、OCR、claim_lineage |
| 统一合同 | `SegmentContract[]` | 统一口播、字幕、素材、镜头、时间线 | Pydantic、JSON 落盘 |
| TTS | `VoiceClip[]` | 每段独立生成口播并记录真实时长 | Coqui/Edge/CosyVoice、ffprobe |
| 时间协调 | `ResolvedSegmentTimeline` | 协调口播时长和完整动作时长 | timing_reconciler、FFmpeg setpts |
| 剪辑方案 | `EditPlan` | 只允许使用合法完整动作单元 | Pydantic、OpenTimelineIO 可选 |
| 剪辑合法性校验 | `ApprovedEditPlan` | 防止动作被剪半截、素材错配 | alignment_quality_gate、scorecard |
| 无字幕视频 | `clean_video.mp4` | 先生成干净视频，不烧字幕 | FFmpeg、layout、motion_effects |
| 字幕 | `subs.ass` | 字幕来自口播内容和口播时间轴 | faster-whisper、stable-ts、WhisperX、libass |
| 最终合成 | `final.mp4` | 合成 clean video、口播、字幕 | FFmpeg、libass |
| 成片质检 | `QualityReport` | 查字幕、画面、口播、动作完整性 | ffprobe、OCR、CLIP、scorecard |
| 发布反馈 | `PublishMetrics` | 用点赞数和完播反馈学习剪辑策略 | JSONL/SQLite、feedback/reweight |

## 必须新增或强化的模块

### 1. `content_plan.py`

把用户主题变成内容方案和素材需求，不允许 material_scout 只拿一个泛主题去抓。

### 2. `action_unit_extractor.py`

对视频做镜头切分和动作完整性判断。PySceneDetect 只能检测镜头变化，不能单独保证推门、走入、摔倒等动作完整，所以要加 OpenCV 运动量和稳定帧判断。

### 3. `segment_contract.py`

统一记录每句口播、字幕、素材、完整镜头、音频和剪辑时间线。后续所有模块都按 `segment_id` 对齐。

### 4. `timing_reconciler.py`

处理口播时长和完整镜头时长冲突：

- 口播短、镜头长：优先保留完整动作，允许动作后轻微停留。
- 口播长、镜头短：补第二个相关完整镜头。
- 镜头太长：找更短完整动作单元，不从动作中间硬切。

### 5. `edit_plan_executor.py`

只执行通过校验的剪辑计划。LLM 可以建议镜头，但不能直接随意写 FFmpeg 裁剪点。

### 6. `alignment_quality_gate.py`

自动检查视频、口播、字幕是否一致：

- 字幕文本是否等于口播内容；
- 字幕时间是否落在对应口播段；
- 画面是否来自对应 segment 的素材；
- 是否存在动作被切断；
- 是否出现无意义卡片；
- 是否重复使用同一素材过久。

## 2026-05-15 到 2026-05-18 已完成内容

### 已完成的产品与方案工作

1. 明确了新的完整产品流程：从主题先生成内容方案，再抓素材和写稿，最后剪辑、配音、字幕、合成。
2. 明确了最终成片形态：横屏主画面、保留 PIPI 外框、字幕放在视频外/固定字幕区、不保留素材原声。
3. 明确了字幕原则：字幕内容就是口播内容，不再根据视频画面另造字幕。
4. 明确了动作完整性原则：不能把完整镜头或完整动作切一半。
5. 明确了剪辑对齐原则：视频、口播、字幕都必须通过 `segment_id` 和 `SegmentContract` 对齐。
6. 检查了下载目录下 12 条参考视频，确认文件、尺寸、时长、音轨情况，并提炼出参考风格。
7. 将 PIPI 的下一阶段方案从“导演层多用素材”升级为“完整动作单元 + 分段合同 + 时间协调 + 合法剪辑”。

### 已开始的工程实现

1. 新增了初版 `core/segment_contract.py`，用于构建和落盘每个 segment 的生产合同。
2. 在 `core/state.py` 中新增了 `segment_contracts` 字段，准备把合同作为状态的一等产物。
3. 在 `RenderOutput` 中预留了 `clean_video_path`、`audio_path`、`segment_contract_path`，为“无字幕视频”和“字幕分离合成”做接口准备。
4. 在 `agents/material_curator.py` 中开始接入 `refresh_segment_contracts`，让素材匹配后能刷新 segment contract。

注意：以上工程实现是初步接入，尚未完成完整测试。下一轮继续开发时，需要先跑单元测试并修复任何 schema 或导入问题。

## 当前最小继续开发顺序

下一轮不要直接跑大规模视频，建议先按以下顺序落地：

1. 让 `core/segment_contract.py` 通过单元测试。
2. 给 `segment_contract` 增加测试：有素材、有 voice、有 storyboard 时，能生成完整合同。
3. 新增 `action_unit_extractor.py`，先用 PySceneDetect + ffprobe 生成基础 action unit。
4. 增加动作完整性规则：默认不允许从 action unit 中间剪。
5. 新增 `timing_reconciler.py`，先做规则版，不接 LLM。
6. 修改 director/editor：剪辑优先消费 action unit 和 segment contract。
7. 输出 `clean_video.mp4`、`subs.ass`、`final.mp4` 三个独立产物。
8. 跑一条主题视频，检查三件事：素材是否对应口播、字幕是否等于口播、动作是否完整。

## 后续别踩的坑

1. 不要再让抽象动画卡片替代真实素材主线。
2. 不要在 director 层硬塞视频比例，应该先提升素材需求、抓取、完整镜头分析和匹配质量。
3. 不要让 LLM 直接决定任意剪辑点；LLM 只能建议，规则层必须校验。
4. 不要把字幕提前烧进素材层；字幕必须在最终合成阶段统一烧。
5. 不要保留素材原声，当前用户明确只要 PIPI 口播。
6. 不要把 `video_query` 当 ready video。
7. 不要把素材不足转成“资料缺口”“二次补抓”等工程词出现在画面里。
8. 不要因为口播短就砍掉完整动作，宁可延长画面、补镜头或改稿。

## 2026-05-18 真实素材混剪策略落地

本轮把“真实素材不是填画面，而是承担证据、动作、现场感和节奏”的方法接入工程合同。

已落地：

1. 新增 `core/footage_policy.py`，统一素材角色和原声策略词表。
2. 素材角色进入 `MaterialAsset.metadata`、`material_contract`、`story_package.matched_assets`、`segment_contract` 和 director broll prompt。
3. 当前素材角色包括：`evidence_primary`、`context_broll`、`opening_hook`、`data_source`、`bridge`、`commentary_texture`、`fallback_candidate`、`action_demo`、`detail`。
4. 当前原声策略包括：`mute`、`duck`、`ambience_under`、`nat_pop`、`sot_quote`、`voice_under`、`feature`、`replace_foley`。
5. `material_curator` 生成 `semantic_clip` 时会按 segment purpose 写入 `material_role`、`source_audio_policy`、`action_units`、`action_unit_id`。
6. `director` 从 `segment.visual_hint` 生成 broll prompt 时会透传 `material_role`、`source_audio_policy`、`action_unit_id`。
7. `broll` 不再默认抽取原素材声音，只有 `expression.source_audio.enabled: true` 时才抽取 sidecar；避免公开视频原声误入成片。
8. `timeline` 改为按 shot 对原声 sidecar 做音量处理，再拼接 source audio stem，避免单个 `feature/nat_pop` 片段把整条视频原声都拉大。
9. `segment_contract` 现在会记录每段的 `material_roles`、`source_audio_policies`、shot 的 `action_unit` 和 `action_unit_id`。

设计原则：

- PIPI 口播仍是主轨。
- 原声不是全保留或全静音，而是每段按策略取舍。
- 真实素材优先承担证据和动作；动效只做证据高亮、局部放大、滚动、对比、节奏转场。
- 后续要继续把 `action_unit` 从“元数据/合成字段”升级成由 PySceneDetect + OpenCV 明确产出的完整动作单元。

## 当前北极星指标

发布到抖音后的点赞数是最终北极星指标。

但工程阶段需要先记录这些中间指标：

- 每段口播和素材匹配率；
- 动作完整率；
- 字幕越界数；
- 字幕与口播一致率；
- 同一素材复用次数；
- 前 3 秒 hook 保留率；
- 完播率；
- 点赞率。

后续每条视频都应该保存时间线和剪辑特征，发布后把点赞数、播放量、完播率写回反馈系统。

## 2026-05-18 动作单元索引升级

本轮继续把“不能把完整动作切一半”的原则从记忆落到素材索引层。

已落地：

1. 新增并接入 `core/action_unit_extractor.py`，把 PySceneDetect 场景边界和固定窗口 fallback 统一转成 `action_units`。
2. `agents/material_indexer.py` 现在会给每个 `video_clip` 写入 `action_units`、`action_unit_id`、`complete_action`、`keep_whole_action`、`action_unit_boundary_source`。
3. PySceneDetect 识别出的短场景会标记为 `complete_action=true`，导演和剪辑层应优先完整使用。
4. 长场景被切成窗口时会标记为 `complete_action=false`、`split_reason=long_scene_window`。
5. 没检测到场景时的固定窗口 fallback 会标记为 `boundary_source=fixed_window`、`complete_action=false`，防止后续误以为它是完整动作。
6. 抽帧后的 `scene_motion_score`、`visual_terms`、`clip_quality_score` 会回填到 `action_units`，供 curator/director 做逐段选择。
7. `clip_vector_index.json` 和 Chroma metadata 会记录 `action_unit_id`、`complete_action`、`action_unit_boundary_source`，为后续素材记忆库检索保留动作完整性信号。
8. `agents/material_curator.py` 已增加 `complete_action` 加分，同等语义匹配下优先选择完整动作单元，而不是固定窗口 fallback。

下一步：

1. 让 `director/editor` 在确实需要裁切时只在 action unit 边界上裁，除非显式进入“补画面”模式。
2. 后续可加入更强的动作检测：OpenCV 光流、目标跟踪、VAD/原声峰值，用来判断“开门、转身、点按、页面滚动”等动作是否完成。

## 2026-05-18 动作边界进入导演/渲染/修复层

本轮把上面的下一步继续落地，目标是：真实视频不要循环，不要切半个动作，不要用随机动画假装有素材。

已落地：

1. `agents/director.py` 的视频 prompt 现在会携带 `material_role`、`source_audio_policy`、`action_unit_id`、`action_units`、`complete_action`、`keep_whole_action`。
2. director 选视频素材时会把完整动作单元纳入质量排序，同等相关性下优先完整动作。
3. `_split_overlong_semantic_broll` 现在会把短语义视频片段限制在它自己的 start/end 内；剩余口播优先补真实视频桥，补不上就黑场，不再生成随机 `image_motion` 或文字动画卡。
4. `_motion_bridge_shot` 改成黑场桥接，避免“没有素材时乱编画面”。
5. `expression/visual/broll.py` 默认尊重 semantic/video_clip 的 start/end，即使配置没写，也不会把 2 秒片段循环拉成 7 秒。
6. `quality/repair_loop.py` 增加保险：如果外部 storyboard 把短动作片段拉长，会自动 cap 到素材时长并插入黑场补位。
7. `quality/repair_loop.py` 会把缺证据的事实段 `image_motion` 转成黑场，避免生成与口播不匹配的假画面。
8. `rendering/timeline.py` 的原素材 sidecar 音频按策略淡入淡出：`duck`、`ambience_under`、`nat_pop`、`sot_quote/voice_under/feature` 都有不同过渡，避免原声突兀切入或抢口播。

当前原则：

- 有真实素材：按动作单元完整使用。
- 素材短于口播：不要循环，先补真实视频桥，再黑场。
- 没有事实素材：不要 AI 生图假装有证据。
- 原声可以保留，但必须低于口播，并按段落策略淡入淡出。

## 2026-05-18 三档运行 Profile

本轮把“重模块能接，但不能拖垮主链路”的原则落成可执行配置。

已落地：

1. 新增 `core/pipeline_profile.py`，统一管理 `production`、`refine`、`experimental`、`custom` 四种运行档位。
2. `Studio()` 默认会自动套用 `production`，不再直接使用 YAML 里可能混杂的实验配置。
3. `pipi run` 新增 `--profile production|refine|experimental|custom`，可在正式出片、精修和实验之间切换。
4. `pipi doctor` 会显示当前 profile、OpenCLIP、Chroma、motion renderer 状态。
5. `production` 默认路线：PySceneDetect + OpenCV 动作单元、JSONL 素材记忆、native MotionSpec/FFmpeg，不启用 OpenCLIP/Chroma，也不启用旧的低质动画卡。
6. `refine` 路线：打开 OpenCLIP + Chroma，但 motion renderer 仍用 native，适合做素材语义检索和二次精修。
7. `experimental` 路线：打开 OpenCLIP + Chroma，并允许 motion renderer 走 auto，在本地依赖可用时尝试 Remotion/Revideo/Motion Canvas/native。
8. `custom` 不覆盖 YAML，方便排查单个配置项。
9. 本机已安装并验证 `open_clip_torch==3.3.0`、`chromadb==1.5.9`，Chroma 本地 store 可创建；OpenCLIP 仍通过子进程模式运行以规避 macOS OpenMP 冲突。

设计原则：

- 默认生产链路必须稳定、快、可回滚。
- OpenCLIP/Chroma 是“眼睛和记忆库”，先作为精修档打开。
- Remotion/Revideo/Motion Canvas 是“高级模板引擎”，只放实验档，不抢默认主流程。
- 后续接更重模型时，都要先接到 profile，而不是直接塞进默认出片路径。
