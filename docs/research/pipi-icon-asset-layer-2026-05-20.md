# PIPI 图标素材层与前沿部式动态图层方案

日期：2026-05-20

## 结论

PIPI 现在的 motion 方向不能继续以“文字卡动效”为核心。用户给出的参考画面本质是 animated thumbnail / editorial explainer：主体是品牌图标、产品图标、软件界面、气泡观点和大标题背景，文字只是信息标签。

所以 PIPI 应该新增一层 `Icon/Brand Asset Layer`，把脚本里的产品名、公司名、模型名和工具名转成可缓存、可授权追踪、可动画编排的素材层。

## 网上可用方案

### 1. 品牌图标库

`Simple Icons`：适合 AI / SaaS / 开源项目品牌图标。它提供 3400+ popular brand SVG，并支持 CDN 和 npm 包使用；npm 对象里有 `title / slug / hex / source / svg / guidelines / license` 等字段。注意它的免责声明明确说：项目本身是 CC0，但不代表每个品牌图标本身没有商标或其他限制，使用者需要检查单个图标的 license 和 brand guidelines。

`Iconify`：适合通用 UI 图标、技术图标和自建图标服务。官方 API 可生成 SVG、CSS、图标数据，并提供 275k+ icons / 200+ open source icon sets。PIPI 可以用它补充搜索、放大镜、代码、终端、数据库、警告、箭头等非品牌图标。

`Brandfetch Logo API`：适合通过域名获取最新公司 logo。官方文档说 Logo API 是一个 CDN link，可按 domain / ticker / crypto / ISIN 获取品牌 logo。适合 PIPI 在识别出 `openai.com`、`anthropic.com`、`deepseek.com` 这类域名后拉取 logo。

`Logo.dev`：同样是域名/公司名/股票代码取 logo，支持 PNG/JPG/WebP，文档建议 domain lookup 最可靠。适合作为 Brandfetch 的替代或 fallback。

`Wikimedia Commons`：适合获取有可复用许可记录的 logo、截图和图片。它可通过 MediaWiki API 查询文件和 metadata，但 metadata 质量取决于贡献者维护，必须记录 license、author、source URL。

### 2. 动画素材库

`LottieFiles`：适合补充加载、代码、机器人、警告等小动画。免费动画使用 Lottie Simple License，允许下载、商业使用、修改和发布；但不允许批量编译/抓取动画去做类似或竞争服务，也不能把原始动画文件单独转售。PIPI 可以按单条视频需要下载并缓存，不要做大规模镜像库。

### 3. 程序化视频框架

`Revideo`：适合 PIPI 的模板化动态图层。官方定位就是 open-source programmatic video editing，可用 TypeScript 写模板，再用动态输入渲染 mp4。PIPI 已经接入 Revideo，下一步应该把 `scene.tsx` 从 preset 文字动画升级为 asset layer renderer。

`Remotion`：适合 React 组件式视频模板。PIPI 已经有 Remotion backend，后续可作为可视化/调试更友好的替代。

## 能不能网上抓图标

可以，但要分级。

### 可自动抓并用于正式片的来源

1. 官方 brand kit / press kit / GitHub organization avatar，前提是遵守品牌使用规则。
2. Simple Icons / Iconify 这类有元数据、license、source、guidelines 的库。
3. Brandfetch / Logo.dev 这类 logo API，按域名获取并遵守 API usage / rate limits。
4. Wikimedia Commons 中明确有许可信息的文件。

### 可自动抓但只建议用于草稿的来源

1. 官网 favicon / apple-touch-icon / OpenGraph image。
2. GitHub repo avatar / npm package icon。
3. 搜索引擎图片结果。

这些来源经常分辨率低、授权不清、可能是二次转载。PIPI 可以用它们做内部 preview，但正式发布前应该替换为官方/API/可授权来源。

### 不建议抓的来源

1. B 站、抖音、小红书视频截图里的 logo 素材。
2. 第三方“logo download”站点且没有清晰 license/source 的 SVG。
3. 其他创作者做过设计加工的封面图、卡片图、缩略图。

## PIPI 实际接入位置

现有主流程大致是：

`producer -> scout -> trend -> researcher -> material_scout -> material_indexer -> visual_treatment -> script_planner -> screenwriter -> ... -> director -> quality_repair -> motion_prompt_planner -> motion_designer -> voice -> visual -> editor`

建议新增和改造的位置：

### 1. researcher / material_scout：抽取品牌实体

从 brief、research notes、sources、script segments 中抽取：

```json
{
  "name": "DeepSeek",
  "aliases": ["DeepSeek-TUI", "deepseek-ai"],
  "domain": "deepseek.com",
  "kind": "ai_model",
  "confidence": 0.86,
  "evidence_url": "https://github.com/deepseek-ai"
}
```

输出放到 `state.story_package.entities` 或新增 `state.brand_entities`。

### 2. 新增 asset_scout agent：抓取并缓存素材

建议插入在 `material_scout` 之后、`visual_treatment` 之前。

职责：

1. 根据实体 name/domain 找 icon/logo。
2. 记录来源、license、guidelines、attribution。
3. 保存到本地缓存：

```text
data/cache/brand_assets/{slug}/
  original.svg
  original.png
  normalized_512.png
  metadata.json
```

推荐优先级：

`manual allowlist -> official brand kit -> Simple Icons -> Brandfetch -> Logo.dev -> Wikimedia Commons -> favicon/OG image -> generated mock icon`

### 3. visual_treatment：决定是不是用图标资产模板

当 segment 里出现这些信号时，优先使用 icon asset treatment：

1. 产品/模型/工具名密集：DeepSeek、Claude、OpenAI、Cursor、GitHub。
2. 比较类表达：比、低很多、超过、对比、谁更强。
3. 观点吐槽：问题是、别只看、真正差距。
4. 封面/开场 hook：百万上下文、开源模型、顶尖工具。

新增 treatment：

```json
{
  "visual_treatment": "icon_asset_editorial",
  "template": "brand_cover_collision",
  "required_assets": ["deepseek", "openai", "claude"],
  "text_units": ["百万上下文", "顶尖开源模型"]
}
```

### 4. director：把镜头变成资产层镜头

新增或复用 `motion_spec` / `code_video` 类型，但 `visual_prompt` 不再是纯文本卡，而是 asset-layer JSON：

```json
{
  "visual_spec": "pipi.asset_motion.v1",
  "template": "brand_cover_collision",
  "headline": "DeepSeek V4",
  "subtitle": "依旧炸裂 依旧顶流",
  "assets": [
    {"role": "hero", "brand": "deepseek", "path": "data/cache/brand_assets/deepseek/normalized_512.png"},
    {"role": "rival", "brand": "openai", "path": "data/cache/brand_assets/openai/normalized_512.png"},
    {"role": "rival", "brand": "claude", "path": "data/cache/brand_assets/claude/normalized_512.png"}
  ],
  "bubbles": [
    {"text": "百万上下文", "anchor": "left"},
    {"text": "顶尖开源模型", "anchor": "right"}
  ]
}
```

### 5. motion_prompt_planner：选择动态图标模板

新增模板：

1. `brand_cover_collision`：大 logo 背景虚化，主图标居中，竞品图标左右飞入。
2. `mascot_bubble_commentary`：主产品图标/吉祥物 + 两个气泡吐槽。
3. `brand_compare_board`：三个产品图标 + 指标柱状图。
4. `logo_source_stage`：真实来源截图/网页为背景，上层压产品 icon 和标签。
5. `takeaway_asset_stack`：结论文字 + 一排产品 icon 收束。

### 6. motion_designer：生成 asset layers

`MotionSpec` 需要扩展：

```json
{
  "component": "brand_asset_scene",
  "preset": "brand_cover_collision",
  "asset_layers": [
    {"type": "brand_icon", "path": "...", "x": 0.5, "y": 0.42, "scale": 1.0, "enter": "pop"},
    {"type": "speech_bubble", "text": "缓存命中率低", "x": 0.22, "y": 0.22, "enter": "slide_left"}
  ]
}
```

### 7. Revideo / Remotion renderer：渲染资产层

渲染器不要再只读 `preset` 和 `title`，要读取 `asset_layers`：

1. 背景层：深蓝科技背景、网格、噪声、发光。
2. 品牌背景层：大 logo / product name 模糊、低透明度。
3. 主资产层：hero icon / screenshot / product UI。
4. 观点层：speech bubbles、短标签、对比条。
5. 动效层：pop、whip、blur-in、shake、scanline、glow。

## 动效应该加在哪里

PIPI 的动效不要只在最终视频合成阶段硬加。正确做法是分三层：

## 可用动效形式库

调研后，PIPI 不应该把“前沿部式效果”狭义理解成气泡图标卡。更准确的做法是建立一个 `Motion Grammar`：每个镜头根据语义选择一种视觉语法，再由 renderer 执行。下面这些形式都适合科技评论、AI 产品播客、模型测评和新闻解读。

### 1. 品牌封面 / 图标舞台

适用：模型发布、产品更新、开场 hook。

画面：大 logo 或产品名做背景虚化，主图标居中发光，竞品图标从左右飞入，台面光/聚光灯/景深 blur。

模板：

```text
brand_cover_collision
hero_logo_stage
app_icon_launch
```

PIPI 触发条件：

```text
purpose=hook 且 brand_entities >= 1
出现 “发布/开源/顶尖/爆火/新模型/更新”
```

### 2. 吉祥物 / 产品角色化

适用：DeepSeek、Claude、ChatGPT、Cursor 这类有强识别度产品。

画面：产品 icon 被做成“角色”，轻微呼吸、摇头、弹跳，周围配观点气泡、表情符号、警告贴纸。

模板：

```text
mascot_bubble_commentary
brand_character_reaction
icon_expression_loop
```

### 3. Kinetic Typography 动态字体

适用：短口播金句、反常识、结论、强判断。

调研里 kinetic typography 被广泛用于社交短片、品牌 campaign、片头字幕。它不是普通字幕，而是文字按节奏变化：拉伸、拆分、旋转、滚动、变形、重组、3D 化。Creative Bloq 把它概括为让 typography “bring typography to life”，Graphic Design Junction 也指出 2026 里文字经常成为主视觉而不是辅助内容。

模板：

```text
headline_word_impact
word_by_word_beat
fluid_type_morph
scrolling_type_wall
dynamic_layout_type
```

PIPI 触发条件：

```text
hook/takeaway
句子长度 <= 16 个中文字符
出现 “真正/关键/不是/而是/别再/问题是”
```

注意：这类适合“少字重击”，不能把完整字幕搬上去。

### 4. HUD / 科技界面叠层

适用：AI 模型、代码、工具链、技术解释、视频素材分析。

画面：扫描线、坐标框、追踪点、网格、指标标签、终端面板、代码片段、进度条、模型参数卡。

Adobe 的 After Effects 文档强调 motion tracking、mask、keyframes、expressions 可以把图形和视频目标绑定，也能用外部数据驱动动画。PIPI 本地实现时不用 AE，但应该借鉴“图形层跟随素材/数据”的思路。

模板：

```text
tech_hud_scan
terminal_overlay
model_card_overlay
tracking_callout
source_scan_hud
```

PIPI 触发条件：

```text
visual_engine=screenshot/screen_capture/code_video
出现 “参数/API/代码/终端/缓存/上下文/模型”
```

### 5. 来源证据舞台

适用：论文、网页、GitHub、新闻、官方博客、截图。

画面：真实截图或网页在中间，背景是放大模糊副本；前景加高亮框、放大镜、来源标签、引用角标、扫描光。

模板：

```text
source_stage_highlight
document_evidence_zoom
github_repo_focus
paper_abstract_scan
browser_window_stage
```

PIPI 触发条件：

```text
purpose=evidence/source
visual_engine=screenshot
source_url 非空
```

### 6. 产品对比板

适用：模型横评、工具优缺点、A/B 差异。

画面：多个 icon 并排，指标条、VS 线、排名卡、优缺点贴纸、赢家 stamp。

模板：

```text
brand_compare_board
versus_icon_split
scorecard_reveal
ranking_stack
```

PIPI 触发条件：

```text
brand_entities >= 2
出现 “比/超过/低很多/不如/vs/对比/谁更”
```

### 7. 数据冲击 / 指标可视化

适用：百分比、倍数、金额、榜单、参数量、token 数。

画面：大数字弹出，柱状条增长，仪表盘转动，计数器滚动，单位标签贴在 icon 旁边。

模板：

```text
metric_icon_hit
counter_rollup
bar_race_short
parameter_meter
```

PIPI 触发条件：

```text
出现 数字/百分比/倍/万/亿/token/参数
purpose=data/metric
```

### 8. 2.5D 景深 / 浮动卡片

适用：封面、工具生态、复杂系统、多个素材并列。

画面：logo、截图、文字、UI 卡片分成前中后景，镜头慢推，前景轻微漂浮，背景模糊。

模板：

```text
depth_card_stack
floating_ui_pan
parallax_product_stage
```

PIPI 触发条件：

```text
同一镜头需要 3 个以上视觉元素
hook / concept / ecosystem
```

### 9. 混合媒介拼贴

适用：观点类、社会影响、争议、历史回顾。

调研显示 mixed media collage 正在增长：照片、视频、插画、纹理和文字混合成“moving poster”。这类适合让 AI 话题更有“编辑部”味道，而不是 SaaS 官网味。

画面：剪纸人物、截图碎片、贴纸、手绘箭头、纸张纹理、胶带、印章。

模板：

```text
editorial_collage_board
cutout_news_wall
paper_stack_explainer
```

PIPI 触发条件：

```text
purpose=opinion/context/history
素材来源多但没有单一主视觉
```

版权注意：拼贴很容易踩到别人的图片版权。正式片只用可授权图片、自己截图、自己生成的纹理和图形。

### 10. 故障 / VHS / Datamosh / 屏幕抖动

适用：反转、风险、争议、系统出错、模型翻车。

CapCut 的 transition 分类里大量出现 glitch、VHS、datamosh、TV static、shake、flicker、distortion 等效果，说明这类在短视频里很常见。但 PIPI 只能把它当“标点”，不能全片乱用。

模板：

```text
glitch_turn_cut
vhs_warning_flash
datamosh_topic_switch
screen_shake_hit
```

PIPI 触发条件：

```text
purpose=counter/reveal/turn
出现 “翻车/问题/风险/但是/被打脸/争议”
```

### 11. 遮罩 / 形状转场

适用：段落切换、从 logo 进入资料页、从图标进入截图。

画面：圆形遮罩、斜切 wipe、logo 形状遮罩、玻璃破碎、闪白、卡片翻转、iris in/out。

Adobe 2026 更新里强调 Object Mask 和更快的 mask tracking，这说明“精准遮罩+跟踪”会越来越常用于快速特效制作。PIPI 本地可以先用几何遮罩，后续再接 OpenCV/segmentation。

模板：

```text
logo_mask_wipe
diagonal_panel_wipe
iris_icon_transition
glass_break_cut
```

### 12. Lottie / Rive 微动效

适用：加载、警告、搜索、代码运行、AI 思考、状态变化。

Lottie JSON 是矢量动画格式，支持形状、图片、文字、mask、precomp 等；Rive state machines 可以把多个动画状态和转场逻辑连接起来。PIPI 可以把它们作为小组件贴到 Revideo 场景里，而不是用它们生成整条视频。

模板：

```text
lottie_loader_chip
rive_status_icon
animated_warning_badge
thinking_loop_overlay
```

版权注意：LottieFiles 免费动画允许商业使用和修改，但不能批量抓取做竞品素材库，也不能把原文件单独转售。PIPI 应按单视频需要下载并记录来源。

### 13. UI / 代码演示动效

适用：本地工具、命令行、代码生成、论文工具、PPT 工具。

画面：终端输入、光标移动、代码行高亮、GitHub stars 增长、文件树展开、浏览器 Tab 切换。

模板：

```text
terminal_type_run
code_line_highlight
cursor_demo_zoom
repo_stats_reveal
```

PIPI 触发条件：

```text
出现 CLI/API/GitHub/repo/code/terminal/npm/pip
visual_engine=code_video/screen_capture
```

### 14. 质感叠层

适用：所有模板的统一包装。

画面：胶片颗粒、轻微光晕、扫描线、纸张纹理、暗角、台面反射、投影。

模板：

```text
grain_overlay
scanline_overlay
floor_reflection
blue_glow_atmosphere
paper_texture_overlay
```

原则：质感是统一风格，不是主效果。

## 动效选择矩阵

| 语义场景 | 首选模板 | 备选模板 | 不建议 |
| --- | --- | --- | --- |
| AI 产品发布 | `brand_cover_collision` | `hero_logo_stage`, `depth_card_stack` | 长文字卡 |
| 模型/工具对比 | `brand_compare_board` | `versus_icon_split`, `scorecard_reveal` | 单一气泡 |
| 论文/网页证据 | `source_stage_highlight` | `document_evidence_zoom` | 假素材卡 |
| 代码/工具演示 | `terminal_type_run` | `tech_hud_scan`, `cursor_demo_zoom` | 抽象背景 |
| 数字/参数 | `metric_icon_hit` | `counter_rollup`, `parameter_meter` | 没有单位的大数字 |
| 观点反转 | `glitch_turn_cut` | `mascot_bubble_commentary`, `screen_shake_hit` | 平淡淡入 |
| 历史/脉络 | `editorial_collage_board` | `paper_stack_explainer`, `timeline_snap` | 纯 bullet list |
| 复杂概念 | `floating_ui_pan` | `node_graph_explainer`, `process_steps` | 大段字幕 |
| 结论 | `takeaway_asset_stack` | `headline_word_impact` | 继续加素材 |

## PIPI 模板库分层

为避免做成杂乱的特效堆，模板库分四层：

### L1 基础运动

`pop`、`slide`、`scale_punch`、`fade`、`blur_in`、`whip`、`shake`、`scan`、`mask_wipe`。

### L2 组件动效

`brand_icon_card`、`speech_bubble`、`source_window`、`metric_bar`、`terminal_panel`、`sticker_badge`、`lottie_chip`。

### L3 场景模板

`brand_cover_collision`、`mascot_bubble_commentary`、`source_stage_highlight`、`brand_compare_board`、`editorial_collage_board`。

### L4 栏目包装

`frontier_editorial`：深蓝背景、发光图标、白色圆角 icon 卡、黄色/青色强调、轻故障转场、证据扫描线。

`paper_review`：论文截图、荧光笔、页码、引用标签、文献卡。

`tool_demo`：终端、浏览器、cursor、代码高亮、状态 badge。

`debate_commentary`：左右对比、气泡、弹幕评论、红黄 warning。

## 效果预算

每个 30 秒视频不要把所有特效都用上。建议：

1. 开场 0-3 秒：一个强主效果，例如 `brand_cover_collision`。
2. 中段证据：2-3 个 `source_stage_highlight` 或 `terminal_type_run`。
3. 中段观点：1 个 `compare` 或 `glitch_turn_cut`。
4. 结尾：1 个 `takeaway_asset_stack`。
5. 全片统一 overlay：grain / glow / scanline，只做轻微质感。

超过这个预算就会像模板堆砌，反而不专业。

### A. 语义规划层：决定“为什么动”

位置：`motion_prompt_planner`

这里根据脚本语义、镜头类型、素材实体决定动效意图。它不渲染，只输出结构化 plan。

需要识别的语义：

1. `hook`：开场冲击，适合大 icon 背景虚化、主图标 pop、竞品图标飞入。
2. `evidence/source`：证据镜头，适合截图/网页作为背景，上层加产品 icon、扫描线、来源标签。
3. `compare`：对比镜头，适合多个产品 icon 并列、柱状图、箭头、VS 分割线。
4. `counter/reveal/turn`：观点反转，适合气泡吐槽、图标错位、whip cut、抖动。
5. `data/metric`：数字冲击，适合数字放大、icon 辅助、短条形图。
6. `takeaway/outro`：结论收束，适合 icon stack、短结论卡、品牌资产淡出。

输出示例：

```json
{
  "template": "mascot_bubble_commentary",
  "intent": "product_critique",
  "brands": ["deepseek", "claude"],
  "beats": [
    {"at": 0.0, "action": "hero_icon_pop", "target": "deepseek"},
    {"at": 0.45, "action": "bubble_in", "text": "缓存命中率低"},
    {"at": 0.82, "action": "bubble_in", "text": "比 Claude Code 低很多"}
  ],
  "risk": {"copyright_status_required": true}
}
```

### B. 动效设计层：决定“哪些东西动、怎么动”

位置：`motion_designer`

这里把 planner 的语义模板翻译成 renderer 可以执行的 `asset_layers`。

它要做四件事：

1. 从 `brand_assets` 里绑定实际素材路径。
2. 决定每个图标/气泡/标题的位置、层级、尺寸。
3. 决定进入/退出动效：`pop`、`slide`、`whip`、`blur_in`、`scale_punch`。
4. 检查版权状态，不合规素材只能进入 preview，不能进入 publish。

输出示例：

```json
{
  "component": "brand_asset_scene",
  "preset": "mascot_bubble_commentary",
  "asset_layers": [
    {
      "id": "deepseek_hero",
      "type": "brand_icon",
      "path": "data/cache/brand_assets/deepseek/normalized_512.png",
      "x": 0.50,
      "y": 0.43,
      "scale": 1.15,
      "enter": "pop_blur",
      "license_status": "open_license"
    },
    {
      "id": "bubble_1",
      "type": "speech_bubble",
      "text": "缓存命中率低",
      "x": 0.28,
      "y": 0.22,
      "enter": "slide_left"
    }
  ]
}
```

### C. 渲染层：真正把它画出来

位置：`style/motion_renderer/revideo/scene.tsx`

这里只负责执行，不再做语义判断。

应支持的基础 layer：

1. `brand_icon`：品牌图标卡片、圆角白底、阴影、发光。
2. `speech_bubble`：气泡吐槽、左右小尾巴。
3. `headline`：大标题、模糊背景标题、描边标题。
4. `source_stage`：网页/截图/视频素材做背景，前景叠 icon 和扫描线。
5. `metric_bar`：数字、柱状条、趋势箭头。
6. `mask_transition`：斜切、闪白、缩放 blur、whip。

## 是否需要语义理解

需要，但不需要一上来就用大模型做复杂理解。

建议分三级：

### 第一级：规则语义，默认启用

用 segment 的 `purpose`、关键词和 visual_engine 判断即可：

```text
hook -> brand_cover_collision
出现 “比/超过/低很多/对比/vs” -> brand_compare_board
出现 “问题是/但是/真正/关键” -> mascot_bubble_commentary
出现 数字/百分比/倍数 -> metric_icon_hit
source/screenshot -> logo_source_stage
takeaway/outro -> takeaway_asset_stack
```

这是最稳定、最便宜、最适合本地部署的方式。

### 第二级：实体识别，必须做

提取品牌/产品/模型实体：

```text
DeepSeek, Claude, Claude Code, OpenAI, ChatGPT, Cursor, GitHub, Gemini, Perplexity
```

实体识别结果决定需要哪些图标资产。

### 第三级：LLM 低置信度补充，可选

只有当规则无法判断时，再让 LLM 判断：

1. 这一段是不是产品对比？
2. 哪个品牌是主角？
3. 哪句话适合放气泡？
4. 这段该用哪种模板？

LLM 输出必须被 schema 限制，不能直接生成自由 prompt。

## 综合解决方案

### 目标

把 PIPI 从“文字卡自动短视频”升级为“资产驱动的科技评论短视频”。

参考画面里的关键特征：

1. 主体是产品图标/吉祥物/软件 logo。
2. 背景有模糊大标题、深蓝科技质感、发光台面。
3. 信息通过短标签和气泡表达，不堆长文案。
4. 转场是图标飞入、弹出、抖动、闪白、扫描，而不是普通淡入淡出。
5. 画面天然适合 AI 产品新闻、模型对比、工具测评、观点吐槽。

### 新增模块

```text
agents/asset_scout.py
core/brand_asset.py
data/cache/brand_assets/
style/motion_renderer/revideo/asset_scene.tsx
tests/test_asset_scout.py
tests/test_brand_asset_policy.py
```

### 新状态字段

```python
state.brand_entities: list[BrandEntity]
state.brand_assets: list[BrandAsset]
shot.asset_motion_spec: dict
```

### 推荐流水线

```text
researcher
  -> material_scout
  -> asset_scout              # 新增：抓图标、缓存、记录授权
  -> visual_treatment         # 判断是否适合图标资产模板
  -> director                 # 生成 asset_motion shot
  -> motion_prompt_planner    # 根据语义选择模板
  -> motion_designer          # 输出 asset_layers
  -> visual / Revideo         # 渲染图标资产动态图层
  -> editor
  -> publisher                # 检查版权状态
```

### 素材版权闸门

版权合规是素材调用的第一原则，优先级高于画面效果。PIPI 的默认策略必须是 `fail closed`：素材授权不清楚时，可以进入本地草稿预览，但不能进入正式发布视频。

这个规则适用于所有外部素材，不只包括 logo/icon：

1. 品牌 logo、产品图标、App icon。
2. 网页截图、论文截图、GitHub 截图、社交平台截图。
3. 图片、视频、B-roll、封面背景、纹理素材。
4. 字体、音效、音乐、转场包、Lottie/Rive 动画、AE/CapCut/模板素材。
5. AI 生成素材的参考图、提示词来源和生成结果。

每个素材必须记录：

```json
{
  "brand": "deepseek",
  "path": "data/cache/brand_assets/deepseek/normalized_512.png",
  "source": "wikimedia_commons",
  "source_url": "https://commons.wikimedia.org/wiki/File:DeepSeek_logo.svg",
  "license_status": "open_license",
  "license_name": "CC BY-SA 4.0",
  "license_url": "...",
  "guidelines_url": "...",
  "usage_scope": ["preview", "publish"],
  "attribution": "...",
  "transform_allowed": true,
  "commercial_allowed": true,
  "requires_attribution": true,
  "trademark_notice": "brand mark remains owned by rights holder",
  "fetched_at": "2026-05-20T00:00:00Z"
}
```

发布前检查：

1. `publish` 模式拒绝 `unknown` / `search_image` / `favicon_only`。
2. 品牌 logo 不能被拉伸、裁切、变形、加纹理，也不能当作 PIPI 自己的标识。
3. 如果 source 是 API，记录 API provider 和 terms URL。
4. 如果是 Wikimedia，记录 author/license/description URL。
5. 如果是 generated mock icon，只能表达“类产品/概念”，不能冒充官方 logo。

### 授权状态分级

`publish` 允许：

1. `official`：官方 brand kit / press kit / 文档明确允许使用。
2. `open_license`：明确开源或开放许可，且允许当前用途。
3. `public_domain`：公有领域或 CC0，但仍记录来源证据。
4. `api_with_terms`：Brandfetch / Logo.dev 等 API 返回素材，且使用方式符合服务条款。
5. `manual_approved`：人工确认过授权或用户提供并确认有权使用。
6. `generated_owned`：PIPI 自己生成，且没有复刻特定品牌 logo、受版权保护角色或他人封面设计。

`preview` 允许但 `publish` 拒绝：

1. `favicon_scrape`：官网 favicon / apple-touch-icon / OpenGraph image。
2. `search_image`：搜索引擎图片结果。
3. `unknown`：无法确认来源、作者或许可。
4. `reference_only`：只作为风格参考，不能直接进入成片。

必须拒绝：

1. `no_license`：没有授权说明的第三方素材。
2. `noncommercial_only`：除非项目明确是非商业且发布场景也满足，否则默认拒绝。
3. `no_derivatives`：PIPI 会缩放、叠加、转场和合成，默认属于改作/演绎风险，正式片拒绝。
4. `platform_grab`：从 B 站、抖音、小红书、YouTube 等视频里截取他人封面、贴纸、素材包。
5. `template_resale_forbidden`：禁止把 Lottie/AE/CapCut/素材包批量镜像成 PIPI 自己的素材库。

### 品牌 logo 使用规则

品牌 logo 的风险不只是版权，还有商标和品牌规范。Simple Icons 这类库可以降低获取难度，但不能自动消除商标限制。

允许：

1. 等比缩放。
2. 放在白色/透明 icon card 上。
3. 做整体位移、淡入、弹出、轻微景深。
4. 在 logo 外围做阴影、发光、台面反射，但不要直接改 logo 本体。
5. 在评论、报道、对比、教学语境中作为识别对象使用。

不允许：

1. 拉伸、裁切、变形、重绘成近似官方 logo。
2. 给 logo 本体加纹理、裂纹、污渍、夸张故障、变色。
3. 把第三方 logo 放进 PIPI 标识或暗示官方合作/背书。
4. 用 AI 生成“很像某品牌但不是”的规避版 logo。
5. 从其他创作者封面里抠图标、气泡、排版作为素材。

### 版权检查落点

`asset_scout`：

1. 只从 allowlist provider 拉取素材。
2. 每个素材写入 metadata。
3. 没有 `source_url`、`license_status`、`usage_scope` 就不入库。

`motion_designer`：

1. 只绑定 `usage_scope` 包含当前模式的素材。
2. `publish` 模式遇到 preview-only 素材直接降级到纯几何图形或文字标签。
3. 对品牌 logo 自动禁用本体变形类效果。

`renderer`：

1. 只执行已经通过 policy 的 `asset_layers`。
2. 转场、发光、故障、纹理默认作用在容器层，不作用在 logo 本体。

`publisher`：

1. 导出前扫描全片 asset manifest。
2. 生成 `asset_attribution.json`。
3. 缺失许可或授权冲突时停止发布。
4. 对 CC BY / CC BY-SA / Wikimedia 素材自动生成片尾或描述区 attribution。

### 第一阶段落地

先做最小闭环：

1. 建 `BrandAsset` schema。
2. 建 `asset_scout`，支持 Simple Icons + Iconify + manual allowlist。
3. 做两个 Revideo 模板：
   - `brand_cover_collision`
   - `mascot_bubble_commentary`
4. 在 `motion_prompt_planner` 里：
   - hook + brand >= 1 -> `brand_cover_collision`
   - compare/turn + brand >= 2 -> `mascot_bubble_commentary`
5. 在 publish 前做版权状态检查。

第二阶段再加 Brandfetch / Logo.dev / Wikimedia / favicon fallback。

## 发布安全规则

1. 每个资产必须有 `source_url` 和 `license_status`。
2. 正式发布只允许：
   - `official`
   - `api_with_terms`
   - `open_license`
   - `manual_approved`
3. `favicon_scrape`、`search_image`、`unknown` 只能用于 preview。
4. 品牌 logo 不做形变、裁切、伪造相似 logo，不暗示官方背书。
5. 对 OpenAI 这类品牌，遵守官方 brand guidelines：不要拉伸、裁剪、加纹理/特效或把 logo 当作自己的品牌。
6. 旁白和画面要有评论/报道语境，不把第三方 logo 当 PIPI 自有标识。

## 最小可执行版本

第一阶段不需要把所有源都做完，只做：

1. `data/cache/brand_assets/manifest.json`
2. `scripts/fetch_brand_assets.py`
3. `agents/asset_scout.py`
4. Revideo `brand_cover_collision` 和 `mascot_bubble_commentary` 两个模板
5. `motion_prompt_planner` 在出现 2 个以上品牌实体时优先使用这两个模板

这样 PIPI 就能从“文字卡动效”升级到“图标素材动态图层”。

## 调研来源

- Simple Icons README：https://github.com/simple-icons/simple-icons
- Simple Icons disclaimer：https://github.com/simple-icons/simple-icons/blob/develop/DISCLAIMER.md
- Iconify API：https://iconify.design/docs/api/
- Brandfetch Logo API：https://docs.brandfetch.com/logo-api/overview
- Logo.dev Logo API：https://www.logo.dev/docs/logo-images/introduction
- Wikimedia Commons API：https://commons.wikimedia.org/wiki/Commons:API
- LottieFiles animation licensing：https://help.lottiefiles.com/animation-licensing-basics-
- Revideo docs：https://docs.revideo.xyz/
- Remotion renderMedia docs：https://www.remotion.dev/docs/renderer/render-media
- Rive state machine playback：https://rive.app/docs/runtimes/web/state-machines
- CapCut transitions taxonomy：https://www.capcut.com/tools/free-video-transitions
- Graphic Design Junction 2026 motion trends：https://graphicdesignjunction.com/2026/01/video-and-motion-creative-trends-2026/
- Storyblocks mixed media animation trend：https://www.storyblocks.com/resources/blog/collage-and-mixed-media-animation-in-video
- Creative Bloq kinetic typography trend：https://www.creativebloq.com/design/fonts-typography/breaking-rules-and-bringing-joy-top-typography-trends-for-2026
- Adobe 2026 video/motion updates：https://blog.adobe.com/en/publish/2026/01/20/new-ai-powered-video-editing-tools-premiere-major-motion-design-upgrades-after-effects
- Creative Commons reusing CC-licensed content：https://creativecommons.org/reusing-cc-licensed-content/
- Wikimedia Commons reusing content：https://commons.wikimedia.org/wiki/Commons:Reusing_content_outside_Wikimedia/en
- U.S. Copyright Office fair use FAQ：https://www.copyright.gov/help/faq/faq-fairuse.html
- OpenAI brand guidelines：https://openai.com/brand/
