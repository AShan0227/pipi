# 2026-05-05 AI 新闻 50 次数据回归报告

本轮是轻量数据回归：固定 5.5 AI 新闻主题，跑 50 次 source/topic/research/script/storyboard/state/render-metrics 检查；不重复渲染 50 条视频。

## 真实样片指标

- 文件：`/Users/sylvan/Documents/Playground/播客/data/runs/run_20260505_pipi_pipeline/final.mp4`
- 时长：71.6s
- 分辨率：1080x1920
- 大小：77.96 MB
- 音频：True / aac
- 字幕标记：True

## 问题汇总

| 严重级别 | 模块 | 问题 | 命中次数 | 说明 |
| --- | --- | --- | ---: | --- |

## 结论

- 可行且相对稳定：PipiState 状态结构、5.5 固定资料包、脚本主线、分镜基本映射、真实样片音频/字幕/成片链路。
- 当前最该优化：输出规格 1080x1920、视觉多样性、数据卡/动画化、观众预测与埋点改稿在 benchmark/出片链路里的覆盖。
- 暂不优先：大规模多主题泛化。先把同主题 50x 中高频 P1 问题降下来，再扩大主题集。
