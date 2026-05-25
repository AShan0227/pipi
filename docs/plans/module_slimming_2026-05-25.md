# PIPI 模块减法升级记录 - 2026-05-25

## 目标

把生产链路从“能出片但容易回流旧卡片/重复素材”收敛成更清晰的 Evidence-to-Clip 流水线：

1. 真实资料和真实素材优先。
2. 缺素材先补抓或 Seedance/AI 生成概念桥接。
3. 旧 `code_video` / `image_motion` / `html_anim` 独立卡片不再作为生产兜底。
4. 同一视频素材不允许在主线里反复循环凑时长。
5. 动画模块后续只做真实素材上层 overlay，不再直接生成纯文字卡。

## 本轮清洗

- `quality/repair_loop.py`
  - 新增重复视频源清洗：同一 broll / clip_search 的 `source_url`、`local_path`、`parent_key`、`clip_key`、时间段重复时，只保留第一次。
  - 重复镜头会先隔离成 `repeated_broll_source_quarantined`，再尝试替换为其他 ready 真实素材；没有素材时走缺画面补齐策略。
  - 旧 `code_video` 数字卡不再因为“含数字”就被放行，默认转真实素材 / Seedance / 高级动画资产。

- `config/studio.yaml`
  - 默认关闭 `visual_generation.vibe_motion.enabled`，避免独立图文卡/网格动画继续进入成片。
  - 默认关闭 `quality_repair.missing_visual_fill.advanced_animation_enabled`，缺素材时优先真实补抓和 AI/Seedance 概念桥接。
  - 动画方向收敛为“真实素材稳定铺底 + motion_renderer overlay 图层”。

## 生产链路收敛后

当前推荐主链路：

```text
主题
-> scout/research/material_scout 抓信息和素材
-> material_indexer 切片与索引
-> screenwriter 写有证据绑定的稿子
-> material_curator 按 segment/action-unit 选真实素材
-> director 只做镜头调度，不再创造低质卡片
-> quality_repair 清重复、清卡片、补缺口
-> voice/subtitle/timeline/render
-> scorecard + repair loop
```

## 保留但降级的模块

- `code_video`：仅保留兼容入口，渲染为黑场，不再生成资料卡。
- `image_motion`：仅保留兼容入口，渲染为黑场，不再生成抽象网格卡。
- `html_anim` / `animation` / `motion_spec` 独立视觉：生产默认禁用；后续应转为 overlay 或可审计素材资产。
- `vibe_motion`：暂停默认生产兜底；后续如果恢复，必须输出透明 overlay 或高质量素材资产，不能再做纯文字卡。

## 验证

- `pytest tests/test_claim_lineage_quality_repair.py tests/test_quality_guards.py tests/test_scorecard.py tests/test_director_materials.py -q`
  - 109 passed
- `pytest tests/test_pipeline_profile.py tests/test_motion_prompt_planner.py tests/test_motion_designer.py tests/test_motion_effects.py -q`
  - 21 passed

备注：`tests/test_visual_engine_animation_disable.py` 在当前系统 Python 下因缺少 `matplotlib` 于 import 阶段失败，属于本机依赖缺口，不是本轮逻辑变更失败。
