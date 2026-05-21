# PIPI 工程记忆：2026-05-20 动效提示词规划与新视频类型调研

这份文件保存 2026-05-20 这轮上下文，避免后续上下文折叠后丢失。上一份工程记忆是 `data/product_knowledge/engineering_memory_2026-05-18.md`。

## 本轮用户目标

1. 补一个独立的 `motion_prompt_planner` 或 `motion_spec_writer`。
2. 输入每段口播、素材、画面类型、节奏点，输出可执行的高级动画 JSON。
3. 这层就是“动画特效生成文字扩写润色工程”，不能只靠原稿直接生成丑卡片。
4. 调研电影解说/电影混剪，以及氛围情感类视频，并评估 PIPI 还能做什么、缺什么。

## 已落地工程改动

### `motion_prompt_planner`

新增 `agents/motion_prompt_planner.py`。

职责：

- 不渲染视频；
- 不编造证据；
- 把口播、素材、画面类型、BGM 节奏点转成 `pipi.motion_prompt.v1` 高级动效 JSON；
- 默认使用规则和模板，不强依赖 LLM；
- 每个 shot 写入 `shot.motion_prompt_plan`；
- 同时落盘 `motion_prompt_plans.json`，方便后续审计和调试。

当前模板：

- `source_zoom_scan`：网页截图/来源证据，做扫视、局部放大、证据下划线。
- `material_slow_push`：真实视频或图片素材，做慢推、轻 pan、保留素材主体。
- `metric_pulse`：数字、金额、倍数、百分比，做数字强调。
- `split_compare`：对比关系，做左右分屏或对照强调。
- `timeline_snap`：流程、顺序、时间线，做节点节奏推进。
- `takeaway_hit`：结论、观点、收束，做短词强调。

设计原则：

- 屏幕文字只能是关键词、数字、短短语，不允许整句口播搬到画面上。
- 如果没有真实素材，动效可以做补充，但不能假装有来源。
- 动画 JSON 必须可测试、可复现、可被 renderer 消费。
- 大模型后续只作为 `llm_enrich` 增强项，不做默认依赖。

### 主链路接入

`core/studio.py` 已接入新节点：

```text
director -> quality_repair -> motion_prompt_planner -> motion_designer -> voice -> visual
```

`agents/motion_designer.py` 已改为优先消费 `motion_prompt_plan.motion_spec_draft`，再生成可执行 `pipi.motion.v1`。如果没有 plan，则回退到旧规则。

`core/state.py` 的 `Shot` 新增：

```python
motion_prompt_plan: dict[str, Any]
```

`config/studio.yaml` 和 `core/pipeline_profile.py` 已默认开启 `motion_prompt_planner`。

### 测试

新增 `tests/test_motion_prompt_planner.py`。

覆盖：

- planner 输出 `pipi.motion_prompt.v1`；
- 截图素材走 `source_zoom_scan`；
- 对比内容走 `split_compare`；
- 输出 beat points；
- 不把完整口播复制进动效计划；
- `motion_designer` 能消费 planner 输出。

全量测试结果：

```text
356 passed, 30 warnings
```

## 调研结论

调研文档保存到：

`docs/research/video_formats_motion_research_2026-05-20.md`

核心结论：

1. 动画扩写不必须依赖大模型。PIPI 当前更适合“规则/模板/案例库检索为主，大模型润色为辅”。
2. 电影解说/电影混剪可以做授权素材 MVP，但不能默认抓商业电影自动混剪。必须先有版权台账和素材授权。
3. 氛围情感类视频可以做新模式，但不能套用 AI 新闻流程。它需要 `mood_director`、声景、LUT、诗性字幕和情绪素材标签。
4. “至少看 200 条真实视频”不能在当前无登录、无视频清单、无稳定播放环境下伪装完成。已建立 200 条样本观察协议，后续用户提供视频文件或 URL 后可逐条审计。

## 电影解说/混剪需要补的模块

- `rights_registry`：版权、授权、发布平台、最大引用时长、原声权限。
- `film_ingestor`：长视频入库、镜头切分、关键帧、字幕/OCR、对白转写。
- `film_story_planner`：人物、目标、冲突、转折、伏笔、高潮、结尾策略。
- `commentary_screenwriter`：电影解说专用稿子，不只是资讯稿。
- `clip_constraint_planner`：不切半个动作、不切半句对白、不超过授权秒数。
- `copyright_quality_gate`：发布前版权风险报告。

## 氛围情感视频需要补的模块

- `mood_director`：情绪路线，如雨夜、空城、通勤、失眠、治愈。
- `visual_mood_schema`：天气、色温、主体距离、镜头运动、字幕可放区域。
- `soundscape_engine`：BGM、雨声、风声、脚步、车流、静音留白。
- `caption_poetry_mode`：短句、慢淡入、按呼吸断句。
- `look_preset`：`midnight_walk`、`rain_window`、`lonely_neon`、`warm_afterwork`。

## 下一步建议

1. 先让 AI 新闻主链路继续用 `motion_prompt_planner`，不要再回到“导演临时生成动画卡片”的旧模式。
2. 为 `motion_prompt_planner` 增加案例库：把好看的动效拆成模板参数，而不是让 LLM 随机写提示词。
3. 新增 `content_mode`：`ai_news`、`movie_commentary`、`mood_video`，避免三种内容形态互相污染。
4. 电影解说先只支持用户本地授权视频。
5. 氛围感视频先做一个 `city_night_walk` MVP，用本地素材、LUT、声景和诗性字幕验证。

## 2026-05-20 补充：抖音风格观察与高级渲染器接入状态

用户表示已经登录抖音。本轮复用后台 explorer 做电影解说/电影混剪/氛围情感类视频观察，结论如下：

- 电影解说：常见结构是“一口气看完/深度解说”，前三秒直接给危险、反转、人物冲突或高悬念原片镜头，口播主导，原声默认弱化。
- 电影混剪：常见 20-60 秒，BGM 卡点主导，保留情绪峰值镜头，如对视、转身、奔跑、拥抱、哭泣；字幕更像金句，不是全文口播。
- 氛围情感：常见 10-60 秒，低信息密度、高情绪密度，柔焦人物近景、背影、雨夜、街灯、慢推、胶片颗粒、低饱和调色。

建议新增内容模式：

- `film_explainer`
- `film_montage`
- `mood_emotion`

对应策略：

- `clip_policy`：电影类必须保留完整动作单元，不切半句对白，不切半个动作。
- `sound_policy`：解说 `voice_lead + bgm_duck + source_audio_mute_or_low`；混剪 `bgm_lead + source_dialogue_feature_optional`；氛围 `bgm_lead + ambience_under`。
- `subtitle_policy`：解说底部双行短句；混剪/氛围只上金句或诗性短句，不铺满全文。
- `motion_policy`：解说少转场、多硬切；混剪按 beat 切；氛围慢推、轻缩放、胶片颗粒、柔光，不用花哨图表动效。
- `quality_gate`：检查前三秒是否有“人物/危险/反差/金句”，检查字幕是否遮挡主体，检查版权风险。

高级渲染器状态：

- `style/motion_renderer` 已安装 Remotion/Revideo/Motion Canvas 相关 npm 包。
- `npm run doctor` 现在做真实 loadability 检查，而不是只看包能否 resolve。
- `native` FFmpeg MotionSpec renderer 是当前生产可用默认。
- Remotion 包可加载，且 `@remotion/bundler` 已安装；PIPI 已有 React template bridge：`style/motion_renderer/remotion/PipiMotionRoot.jsx`。
- Revideo 包在补 `@revideo/vite-plugin` 后可加载，但 PIPI project template 还未实现。
- Motion Canvas 包已安装，但当前直接 Node import 会遇到 ESM directory import 问题，更适合后续通过 Vite/exporter 项目接入。

ComfyUI 状态：

- 本地仓库存在：`external/ComfyUI`。
- `.venv` 存在，并可启动服务。
- 通过 `http://127.0.0.1:8188/system_stats` smoke 通过。
- PIPI 的 `apis/comfyui_client.py`、`expression/visual/comfy_image.py` 已可调用本地 ComfyUI API。
- 用 `config/comfyui_workflows/empty_image_api.json` 做了无模型 smoke，成功生成 `/tmp/pipi_comfy_smoke.png`。
- 当前不能把 ComfyUI 当新闻证据，只能做明确 `comfy_image` 镜头的概念补图或风格底图。

## 2026-05-20 补充：当前优先级回到 AI 新闻大事混剪

用户明确要求：电影混剪和氛围情感视频先暂停，当前先完成原来的 AI 新闻大事混剪项目的动画制作和生成工作。

本轮动画层优化聚焦新闻主线：

- `MotionSpec` 新增通用执行字段：`fit_mode`、`look`、`camera_motion`。
- `motion_prompt_planner` 对新闻素材生成更明确的动效规格：
  - 来源截图：`fit_mode=contain_blur`、`look=source_contrast`、`camera_motion=slow_push`。
  - 真实视频/B-roll：`fit_mode=contain_blur`、`look=news_clean`、`camera_motion=slow_push`。
  - 数据/对比动画：继续走结构化 `metric_pop`、`compare_slide`，但不扩展氛围模式。
- `style/motion_renderer/render.mjs` 的 native FFmpeg renderer 已升级：
  - 横屏素材放进竖屏时不再硬裁掉左右内容；
  - 使用模糊背景承托 + 前景完整 contain；
  - 来源截图只加轻量焦点框和下划线，不再画大而粗的资料卡框；
  - 支持 `news_clean`、`source_contrast` 等新闻调色；
  - 支持轻微镜头运动字段，为后续 Remotion/Revideo 模板保留同一 JSON 合同。

已验证：

- `tests/test_motion_prompt_planner.py`、`tests/test_motion_designer.py`、`tests/test_motion_spec.py`、`tests/test_visual_spec.py` 通过。
- 用 FFmpeg 真实 smoke 生成了 `contain_blur + source_zoom` 的竖屏样片，输出分辨率和时长正确。

## 2026-05-20 补充：Remotion backend 与动效扩写链路状态

用户追问“Remotion 这些动画制作模块”和“动画提示词扩写模块”。

当前状态：

- `agents/motion_prompt_planner.py` 就是动画提示词扩写模块。
  - 输入：每段口播、素材、画面类型、BGM 节奏点。
  - 输出：`pipi.motion_prompt.v1`。
  - 内容包括：`template`、`intent`、`screen_text_policy`、`beat_points`、`source_asset`、`constraints`、`motion_spec_draft`。
  - 关键约束：不把整句口播搬进画面，只允许关键词和数字，避免重新生成丑文字卡。
- `agents/motion_designer.py` 消费 `motion_prompt_plan.motion_spec_draft`，生成可执行 `pipi.motion.v1` MotionSpec。
- `style/motion_renderer/render.mjs` 现在支持三条执行路径：
  - `--provider native`：FFmpeg 稳定默认。
  - `--provider remotion`：Remotion React 模板 backend。
  - `--provider revideo`：Revideo Vite 模板 backend。
- Remotion backend 文件：`style/motion_renderer/remotion/PipiMotionRoot.jsx`。
- Remotion backend 支持：
  - `contain_blur` 横屏素材完整可见；
  - 背景虚化承托；
  - `slow_push` 等基础镜头运动；
  - `source_zoom` 轻量证据框和下划线；
  - `news_clean` / `source_contrast` 视觉风格。
- Remotion smoke 已完成：用测试视频和 `pipi.motion.v1` spec 真实渲染出 MP4，不只是 doctor 检查。
- Revideo 已从“依赖可加载”升级为 PIPI 模板项目：
  - 新增 `style/motion_renderer/revideo/project.ts`。
  - 新增 `style/motion_renderer/revideo/scene.tsx`。
  - `render.mjs --provider revideo` 会调用 `@revideo/renderer.renderVideo()`。
  - 已完成真实 smoke：`360x640 / 1.23s` MP4 输出正常。

仍未完成：

- Motion Canvas 因 ESM import 问题，当前不适合直接 Node import；后续应通过 Vite/exporter 项目接入。依赖已安装，但还不是 PIPI headless renderer。
- Remotion 目前显式 `provider=remotion` 才用；生产默认仍是 `native`，避免正式出片变慢。
