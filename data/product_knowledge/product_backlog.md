# PIPI Product Knowledge Backlog

Generated: 2026-05-12

PIPI 的产品定位：可信知识内容的 Evidence-to-Clip 系统。

## Engineering Memory

- 产品总手册：`data/product_knowledge/pipi_product_manual.md`
- 2026-05-13 全链路压测与质量修复基准：`data/product_knowledge/engineering_memory_2026-05-13.md`
- 2026-05-13 全功能升级审计与路线图：`docs/plans/full-function-upgrade-audit-2026-05-13.md`
- 2026-05-13 双人口播与前端工作台方案：`docs/plans/dual-host-and-studio-frontend-plan-2026-05-13.md`
- 2026-05-18 方案折叠、参考视频基准与完整动作剪辑路线：`data/product_knowledge/engineering_memory_2026-05-18.md`
- 2026-05-20 动效提示词规划与电影解说/氛围视频调研：`data/product_knowledge/engineering_memory_2026-05-20.md`
- 2026-05-21 字幕/语音/对齐专项与当前完成状态：`data/product_knowledge/engineering_memory_2026-05-21.md`

## P0 Now

| Action | Track | Module | Metric | Effort | Risk |
| --- | --- | --- | --- | --- | --- |
| 证据链内容生产：每句话能追溯来源 | evidence_chain | core/story_package.py; agents/researcher.py; agents/material_curator.py; quality/scorecard.py | lineage_completeness; orphan_claim_count; unsupported_claim_count | L | 需要自动捕获 lineage，否则人工补字段会被跳过。 |
| 字幕/动效导演层：字幕、停顿、证据画面和动效同步 | subtitle_motion_director | rendering/subtitle_segmenter.py; rendering/motion_effects.py; agents/motion_prompt_planner.py; agents/motion_designer.py; agents/director.py | subtitle_overflow_event_count; subtitle_fast_cps_event_count; visual_relevance_score | M | 动效必须只补充真实素材，不能重新变成假资料卡。 |
| 发布前质量门：来源、字幕、视觉、版权、平台风险一起检查 | publish_quality_gate | quality/scorecard.py; publishing/; scripts/pipi_governance_gate.py | publish_risk_score; source_backed_ratio; readiness_check_pass_rate | M | 不能过度阻塞低风险测试片，需要有明确 override reason。 |
| Add evidence lineage from source URL to claim to script line to rendered clip. | evidence_chain | core/assets.py; kb/graph.py | lineage_completeness; orphan_claim_count | L | Lineage capture must be automatic or creators will skip it. |
| Create a small golden set of PIPI episodes, transcripts, claims, and audience outcomes for regression testing. | evidence_chain | evals/; kb/ | golden_eval_pass_rate; regression_count | L | Golden sets go stale unless refreshed after major product shifts. |
| Attach run_id, phase, span_id, and artifact_id to all runtime logs. | feedback_loop | telemetry/logger.py; core/runtime/events.py | correlated_log_rate; debug_time_minutes | M | IDs must be stable across retries. |
| Instrument each pipeline phase as a span with model, prompt version, cost, latency, and output hash. | feedback_loop | core/runtime/events.py; telemetry/ | trace_completeness; phase_latency_p95 | M | Trace payloads must avoid storing secrets or private source text. |
| Add a PIPI metric registry with owner, definition, formula, source, and guardrail flag. | feedback_loop | feedback/metrics.py | metric_definition_coverage | M | Metric definitions need owners or they will drift. |
| Add experiment learning outcome: winner, regression, no effect, invalid, or insight only. | feedback_loop | core/product/experiments.py | experiment_learning_rate; invalid_experiment_rate | M | Requires honest experiment notes, not vanity reporting. |
| Generate standardized experiment reports with effect, guardrail movement, and confidence notes. | feedback_loop | feedback/metrics.py; core/product/experiments.py | experiment_report_completeness | M | Avoid fake precision when sample sizes are tiny. |
| Add prompt version IDs to runtime outputs and eval reports. | feedback_loop | prompts/; evals/; telemetry/ | prompt_version_coverage; eval_annotation_count | L | Prompt registry must stay in sync with file-based prompts. |
| Represent each agent output as a versioned artifact with eval state and promotion status. | product_backlog | core/runtime/; core/assets.py | artifact_eval_coverage; rerun_reuse_rate | M | Artifact schemas must remain small enough for quick iteration. |
| Map PIPI risks into trust, safety, cost, copyright, platform policy, and brand categories. | publish_quality_gate | core/product/supervision.py; scripts/pipi_governance_gate.py | risk_category_coverage; unresolved_high_risk_items | M | Risk categories should stay short enough to be used daily. |
| Add materialization records for research pack, script plan, storyboard, audio, visual, and publish manifest. | publish_quality_gate | core/runtime/pipeline.py; core/assets.py | phase_materialization_coverage | M | Avoid introducing Dagster itself unless the local runtime needs it. |
| Add a PIPI content credential block to publish manifests for source, AI generation, edits, and license state. | publish_quality_gate | core/assets.py; publishing/ | provenance_completeness; unknown_license_count | M | Full cryptographic signing can come later; start with internal manifest metadata. |
| Add explanation fields to PIPI eval failures so agents know what to repair. | publish_quality_gate | evals/content.py; quality/scorecard.py | eval_failure_explanation_coverage; repair_success_rate | M | LLM judges need calibration with human review. |
| Add a publish-readiness gate that requires source-backed ratio, risk note, and human override reason for high-risk claims. | publish_quality_gate | quality/scorecard.py; core/runtime/gates.py | unsupported_claim_count; human_override_rate | M | May slow creative iteration if every low-risk episode is treated as regulated content. |
| Add review checklist items for framing, source balance, and editorial judgment. | publish_quality_gate | ui/api/studio.py; core/product/interventions.py | review_checklist_completion; post_review_change_count | M | Review must be embedded in workflow, not a detached document. |
| Add a human-intervention reason taxonomy for sensitive topics and creator overrides. | publish_quality_gate | core/product/supervision.py; data/product_operating_system | intervention_reason_coverage; sensitive_topic_review_rate | M | Requires clear ownership or the taxonomy becomes unused paperwork. |
| Add publish risk score covering source, license, safety, platform, and brand risk. | publish_quality_gate | core/runtime/gates.py; publishing/ | publish_risk_score; blocked_publish_count | M | False positives can block harmless episodes unless override paths are clear. |

## Next / Later Counts

- Actions: 53
- Experiments: 38
- Priority counts: {'P0': 21, 'P1': 18, 'P2': 12, 'P3': 2}
- Status counts: {'later': 11, 'next': 18, 'now': 20, 'parked': 2, 'wont_do': 2}
- Track counts: {'evidence_chain': 5, 'feedback_loop': 18, 'product_backlog': 3, 'publish_quality_gate': 20, 'recommendation_future': 4, 'subtitle_motion_director': 3}
