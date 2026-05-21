# PIPI 资产合规与前沿部式动效接入方案

日期：2026-05-20

## 目标

把 PIPI 从“文字卡自动视频”升级成“资产驱动的科技评论短视频”：

1. 能自动识别脚本里的品牌、产品、模型、工具和证据来源。
2. 能合法合规地获取 logo、图标、截图、Lottie、纹理、音效等素材。
3. 能根据语义选择动效模板，而不是全片堆文字卡。
4. 能在 Revideo / Remotion / FFmpeg 渲染层生成图标主视觉、证据舞台、对比板、HUD、转场和质感层。
5. 发布前自动扫描素材授权，不合规素材不能进入正式片。

## 当前 PIPI 可复用入口

已有结构：

```text
core/state.py
  MaterialAsset
  MaterialPack
  Segment
  Shot.motion_prompt_plan
  Shot.motion_spec

core/visual_spec.py
  MotionSpec
  MotionSourceAsset

agents/material_scout.py
agents/visual_treatment.py
agents/director.py
agents/motion_prompt_planner.py
agents/motion_designer.py
agents/publisher.py

style/motion_renderer/revideo/scene.tsx
style/motion_renderer/render.mjs
```

建议不要推翻现有结构，而是在 `MaterialAsset` 和 `MotionSpec` 旁边加资产合规层。

## 总体流水线

```text
researcher
  -> material_scout
  -> asset_scout              # 新增：品牌/图标/素材抓取与授权记录
  -> ai_asset_generator        # 新增：按需生成背景/纹理/通用贴纸，不生成官方 logo
  -> visual_treatment         # 判断哪些段落适合资产动效模板
  -> director                 # 把资产需求写入 shot.visual_prompt / shot metadata
  -> motion_prompt_planner    # 根据语义选择模板
  -> motion_designer          # 绑定素材路径，输出 asset_layers / MotionSpec
  -> visual / Revideo         # 渲染图标、截图、气泡、HUD、转场
  -> editor
  -> publisher                # 发布前版权闸门
```

## 素材库膨胀问题

如果 PIPI 通过下载素材包来支持多种动效，素材库会迅速变大，而且版权不可控。正确方向不是建设“大素材库”，而是建设“小模板库 + 按需素材缓存 + AI 生成补充 + 程序化动效”。

核心原则：

```text
不存 10 万个素材。
只长期保存：
  1. 动效模板代码
  2. 素材获取规则
  3. AI 生成 workflow / prompt / seed
  4. 合规 manifest
  5. 少量高频官方/开源图标缓存
```

短视频画面的丰富度应该来自“组合能力”，不是素材数量：

```text
品牌 logo    -> 合规来源按需拉取
背景/纹理    -> AI 按需生成
气泡/HUD/转场 -> Revideo/Remotion/Canvas 程序化生成
截图/论文页   -> 真实来源截图
音效/音乐     -> 小型授权库或用户自备
```

### 哪些适合 AI 生成

可以 AI 生成：

1. 科技背景、深蓝空间、发光台面、抽象网络。
2. 纸张纹理、胶带、手绘箭头、贴纸、警告牌。
3. 通用概念图标，例如“缓存”“爆炸”“搜索”“代码运行”“风险”。
4. 粒子、光束、故障纹理、VHS 噪声、速度线。
5. 不指向具体品牌的封面氛围图。

不建议 AI 生成：

1. OpenAI、Claude、DeepSeek、GitHub 等官方 logo。
2. 真实产品界面、网页证据、论文截图。
3. 模仿其他创作者封面里的图标、气泡和排版。
4. “看起来像某品牌但不是”的规避 logo。
5. 受版权保护角色、影视/游戏角色、平台贴纸包。

### AI 生成素材的合规记录

AI 生成素材也必须进 asset manifest。至少记录：

```json
{
  "asset_id": "gen_bg_frontier_001",
  "kind": "generated_background",
  "provider": "comfyui",
  "model_name": "sdxl_or_other",
  "model_license": "...",
  "workflow": "frontier_background_v1",
  "prompt": "deep blue technology stage, soft glow, abstract, no logos",
  "negative_prompt": "brand logo, trademark, text, character",
  "seed": 12345,
  "reference_assets": [],
  "license_status": "generated_owned",
  "usage_scope": ["preview", "publish"],
  "commercial_allowed": true,
  "notes": "does not depict any official brand mark"
}
```

注意：ComfyUI 是本地开源工作流引擎，但具体模型的 license 需要单独检查。比如 FLUX [dev] 有非商业条款和商业授权条款，不能因为“本地生成”就默认可商用。

### 缓存策略

建议分三级缓存：

```text
data/cache/brand_assets/
  长期缓存：官方/开源 logo、Iconify/Simple Icons 单图标、人工批准素材

data/cache/generated_assets/
  中期缓存：AI 生成背景、纹理、通用贴纸，可按 LRU/天数清理

data/runs/{run_id}/
  单次运行产物：临时帧、临时转场、局部渲染，发布后可清理
```

去重策略：

1. SVG/PNG/音频用 `sha256` 去重。
2. AI 图片用 `workflow + prompt + seed + model` 去重。
3. 相似背景可用感知哈希去重。
4. 同一 logo 只缓存一份 normalized 版本。
5. 中间帧、临时 mp4、失败候选素材默认不长期保存。

### 程序化生成优先

这些不要存成素材包，应该用代码生成：

```text
speech_bubble
hud_frame
scanline
glow
grain
metric_bar
counter_rollup
mask_wipe
glitch_flash
source_highlight_box
terminal_panel
```

这样模板可以无限复用，文件体积也很小。PIPI 的核心资产应该是 `asset_scene.tsx` 和 `MotionSpec`，不是一堆 mp4/png 素材包。

## 新增模块

### 1. `core/brand_asset.py`

定义资产与合规策略。

建议模型：

```python
class BrandEntity(BaseModel):
    name: str
    slug: str = ""
    aliases: list[str] = []
    domain: str = ""
    kind: str = "brand"  # brand/model/tool/repo/paper/source
    confidence: float = 0.0
    evidence_url: str = ""


class AssetLicense(BaseModel):
    license_status: str  # official/open_license/public_domain/api_with_terms/manual_approved/generated_owned...
    license_name: str = ""
    license_url: str = ""
    source_url: str
    guidelines_url: str = ""
    attribution: str = ""
    usage_scope: list[str] = ["preview"]
    commercial_allowed: bool = False
    transform_allowed: bool = False
    requires_attribution: bool = False
    trademark_notice: str = ""


class BrandAsset(BaseModel):
    asset_id: str
    entity_slug: str
    kind: str  # logo/icon/mascot/screenshot/lottie/texture/sfx/font
    provider: str
    local_path: str
    normalized_path: str = ""
    mime_type: str = ""
    license: AssetLicense
    metadata: dict[str, Any] = {}
```

核心函数：

```python
def can_use_asset(asset: BrandAsset, mode: Literal["preview", "publish"]) -> bool:
    ...

def sanitize_logo_effects(asset: BrandAsset, effects: list[str]) -> list[str]:
    ...

def attribution_line(asset: BrandAsset) -> str:
    ...
```

### 2. `agents/asset_scout.py`

插在 `material_scout` 后面。

职责：

1. 从 `final_script`、`story_package`、`material_pack` 里抽取品牌实体。
2. 从合规来源取素材。
3. 写入本地缓存和 manifest。
4. 把通过检查的素材追加到 `state.material_pack.assets`，或写入 `state.story_package["brand_assets"]`。

推荐缓存结构：

```text
data/cache/brand_assets/{slug}/
  original.svg
  normalized_512.png
  metadata.json

data/cache/brand_assets/manifest.json
```

来源优先级：

```text
manual allowlist
  -> official brand kit / docs
  -> Simple Icons
  -> Iconify
  -> Brandfetch / Logo.dev
  -> Wikimedia Commons
  -> favicon / OG image  # preview only
  -> generated concept icon  # 不能冒充官方 logo
```

### 3. `core/asset_policy.py`

把版权规则做成代码，不只写在文档里。

发布允许：

```text
official
open_license
public_domain
api_with_terms
manual_approved
generated_owned
```

预览允许但发布拒绝：

```text
favicon_scrape
search_image
unknown
reference_only
```

必须拒绝：

```text
no_license
noncommercial_only
no_derivatives
platform_grab
template_resale_forbidden
```

策略：

1. 默认 `fail closed`，授权不清楚就不能 publish。
2. 所有素材必须有 `source_url`、`license_status`、`usage_scope`。
3. 品牌 logo 不允许变形、裁切、重绘、纹理化、冒充官方合作。
4. Lottie / AE / CapCut 模板不能被批量镜像成 PIPI 素材库。
5. Wikimedia / CC BY / CC BY-SA 素材要生成 attribution。

### 4. `agents/ai_asset_generator.py`

按需生成非品牌素材，避免素材库膨胀。

职责：

1. 根据 motion plan 生成背景、纹理、通用贴纸、氛围图。
2. 调用本地 ComfyUI 或其他本地生成后端。
3. 写入 `data/cache/generated_assets/`。
4. 记录 workflow、prompt、seed、model license、参考图来源。
5. 生成前自动加 negative prompt：禁止 logo、商标、受保护角色、真实品牌 UI。

生成策略：

```text
brand_cover_collision
  -> 生成深蓝科技背景/发光台面，不生成 logo

editorial_collage_board
  -> 生成纸张纹理/胶带/手绘箭头，不抓别人封面

glitch_turn_cut
  -> 生成噪声/故障纹理/速度线

source_stage_highlight
  -> 不生成证据截图，只生成背景和高亮容器
```

### 5. `core/visual_spec.py`

扩展现有 `MotionSpec`。

建议新增类型：

```text
MotionComponent:
  brand_asset_scene
  source_stage
  brand_compare
  editorial_collage
  tech_hud

MotionPreset:
  brand_cover_collision
  hero_logo_stage
  mascot_bubble_commentary
  source_stage_highlight
  brand_compare_board
  metric_icon_hit
  glitch_turn_cut
  terminal_type_run
  takeaway_asset_stack
```

建议新增 layer 结构：

```python
class MotionAssetLayer(BaseModel):
    id: str
    type: str  # brand_icon/speech_bubble/headline/source_window/metric_bar/hud/lottie/texture
    asset_id: str = ""
    path: str = ""
    text: str = ""
    x: float = 0.5
    y: float = 0.5
    scale: float = 1.0
    z: int = 0
    enter: str = "pop"
    exit: str = "fade"
    license_status: str = ""
    usage_scope: list[str] = []
```

### 6. `agents/motion_prompt_planner.py`

这里负责“为什么动”，不绑定真实素材路径。

模板选择规则：

```text
purpose=hook + brand_entities>=1
  -> brand_cover_collision

出现 “比/超过/低很多/vs/对比/谁更”
  -> brand_compare_board

visual_engine=screenshot 或 source_url 非空
  -> source_stage_highlight

出现 数字/百分比/倍/token/参数
  -> metric_icon_hit

出现 “但是/问题/风险/翻车/争议/打脸”
  -> glitch_turn_cut 或 mascot_bubble_commentary

visual_engine=code_video/screen_capture 且出现 CLI/API/GitHub/repo/code
  -> terminal_type_run

purpose=takeaway/outro
  -> takeaway_asset_stack
```

输出例子：

```json
{
  "schema": "pipi.motion_prompt.v1",
  "template": "brand_compare_board",
  "intent": "compare_two_products",
  "brand_entities": ["deepseek", "claude"],
  "screen_text_policy": "keywords_only",
  "beats": [
    {"at": 0.0, "action": "brand_icon_in", "target": "deepseek"},
    {"at": 0.35, "action": "brand_icon_in", "target": "claude"},
    {"at": 0.72, "action": "metric_badge", "text": "缓存命中率"}
  ],
  "constraints": {
    "no_full_narration": true,
    "publish_safe_assets_only": true
  }
}
```

### 7. `agents/motion_designer.py`

这里负责“哪些东西动、怎么动”，绑定真实 asset。

新增逻辑：

1. 从 `state.story_package["brand_assets"]` 或 `state.material_pack.assets` 找素材。
2. 调 `can_use_asset(asset, mode)`。
3. 发布模式遇到 preview-only 素材，降级为文字/几何形状。
4. 对 logo 图层禁用本体变形效果，只允许容器发光、位移、弹出。
5. 生成 `shot.motion_spec["asset_layers"]`。

### 8. `style/motion_renderer/revideo/asset_scene.tsx`

新增一个资产场景 renderer，或扩展现有 `scene.tsx`。

必须支持：

```text
brand_icon
speech_bubble
headline
source_window
metric_bar
hud_frame
lottie_chip
texture_overlay
mask_transition
```

第一批模板：

```text
brand_cover_collision
source_stage_highlight
brand_compare_board
mascot_bubble_commentary
glitch_turn_cut
takeaway_asset_stack
```

渲染约束：

1. logo 本体只等比缩放，不做拉伸、裁切、变色、裂纹。
2. 故障、光晕、颗粒、VHS 作用在容器或背景，不作用在 logo 本体。
3. 所有文字短标签化，最多 8-12 个中文字。
4. 字幕仍由字幕层负责，动效层不要复制整句口播。

### 9. `agents/publisher.py`

发布前加合规扫描。

新增：

```python
from core.asset_policy import validate_publish_assets, build_attribution_manifest

violations = validate_publish_assets(state)
if violations:
    state.add_error(agent="publisher", severity="fatal", message=...)
    return state

build_attribution_manifest(state, out_dir / "asset_attribution.json")
```

输出：

```text
data/runs/{run_id}/asset_manifest.json
data/runs/{run_id}/asset_attribution.json
```

## 动效类型库

PIPI 模板库建议分四层。

### L1 基础运动

```text
pop
slide
scale_punch
fade
blur_in
whip
shake
scan
mask_wipe
```

### L2 组件

```text
brand_icon_card
speech_bubble
source_window
metric_bar
terminal_panel
sticker_badge
lottie_chip
hud_frame
```

### L3 场景模板

```text
brand_cover_collision
mascot_bubble_commentary
source_stage_highlight
brand_compare_board
metric_icon_hit
editorial_collage_board
terminal_type_run
glitch_turn_cut
takeaway_asset_stack
```

### L4 栏目包装

```text
frontier_editorial:
  深蓝背景、白色圆角图标卡、发光台面、青色/黄色强调、轻故障转场、证据扫描线

paper_review:
  论文截图、荧光笔、高亮框、引用标签、页码、文献卡

tool_demo:
  终端、浏览器、Cursor、代码高亮、状态 badge

debate_commentary:
  左右对比、观点气泡、红黄 warning、反转 shake
```

## 配置建议

`config/studio.yaml` 新增：

```yaml
asset_scout:
  enabled: true
  mode: preview
  cache_dir: data/cache/brand_assets
  providers:
    manual_allowlist: true
    simple_icons: true
    iconify: true
    brandfetch: false
    logo_dev: false
    wikimedia: true
    favicon: preview_only
  publish_allowed_status:
    - official
    - open_license
    - public_domain
    - api_with_terms
    - manual_approved
    - generated_owned

ai_asset_generator:
  enabled: true
  backend: comfyui
  mode: preview
  cache_dir: data/cache/generated_assets
  max_assets_per_video: 6
  allow_brand_logo_generation: false
  allow_reference_images: false
  require_model_license: true
  generated_kinds:
    - background
    - texture
    - generic_sticker
    - transition_plate
  cleanup:
    max_cache_gb: 5
    max_age_days: 30

asset_policy:
  fail_closed: true
  require_source_url: true
  require_license_status: true
  forbid_unknown_publish: true
  forbid_logo_deformation: true
  forbid_ai_brand_logo: true
  attribution_manifest: true
```

## 最小可执行版本

第一阶段只做 6 件事：

1. `core/brand_asset.py`：定义 `BrandEntity / BrandAsset / AssetLicense`。
2. `core/asset_policy.py`：实现 `can_use_asset / validate_publish_assets`。
3. `agents/asset_scout.py`：支持 manual allowlist + Simple Icons + Iconify。
4. `agents/ai_asset_generator.py`：先支持生成背景/纹理/通用贴纸，禁止生成品牌 logo。
5. `motion_prompt_planner / motion_designer`：接入 `brand_cover_collision` 和 `brand_compare_board`。
6. `revideo/scene.tsx` 或 `asset_scene.tsx`：支持 `brand_icon / speech_bubble / headline / metric_bar`。

第一阶段完成后，PIPI 就能生成类似“AI 产品发布/工具对比/模型争议”的图标主视觉短视频。

第二阶段：

1. Brandfetch / Logo.dev。
2. Wikimedia metadata 解析和 attribution 自动生成。
3. Lottie/Rive 小组件。
4. AI 生成素材的去重、LRU 清理和 manifest 回放。
5. `source_stage_highlight` 和 `terminal_type_run`。
6. 发布描述区 attribution 自动拼接。

第三阶段：

1. AI 生成概念图标，但禁止复刻品牌。
2. OpenCV/分割做更精细遮罩。
3. 模板预览页面。
4. 人工审核 UI：允许用户批准 `manual_approved`。

## 测试清单

新增测试：

```text
tests/test_brand_asset_policy.py
tests/test_asset_scout.py
tests/test_ai_asset_generator_policy.py
tests/test_motion_asset_templates.py
tests/test_publisher_asset_gate.py
```

关键断言：

1. `unknown/search_image/favicon_scrape` 在 publish 模式会失败。
2. `official/open_license/manual_approved` 可以 publish。
3. logo 图层不会被分配 `distort/glitch_texture/recolor/crop`。
4. motion planner 能把品牌对比句映射到 `brand_compare_board`。
5. AI 生成器不会生成品牌 logo，且生成素材必须带 `model_license / prompt / seed / workflow`。
6. publisher 会输出 `asset_attribution.json`。

## 调研依据

- Simple Icons disclaimer：https://github.com/simple-icons/simple-icons/blob/develop/DISCLAIMER.md
- Iconify API：https://iconify.design/docs/api/
- Wikimedia Commons reuse：https://commons.wikimedia.org/wiki/Commons:Reusing_content_outside_Wikimedia/en
- Creative Commons reuse：https://creativecommons.org/reusing-cc-licensed-content/
- LottieFiles licensing：https://help.lottiefiles.com/animation-licensing-basics-
- ComfyUI docs：https://docs.comfy.org/
- Iconify API self-hosting：https://iconify.design/docs/api/
- FLUX dev non-commercial terms：https://bfl.ai/legal/non-commercial-license-terms
- FLUX dev self-hosted commercial terms：https://bfl.ai/legal/self-hosted-commercial-license-terms
- CapCut transition taxonomy：https://www.capcut.com/tools/free-video-transitions
- Revideo docs：https://docs.revideo.xyz/
- Remotion renderMedia docs：https://www.remotion.dev/docs/renderer/render-media
