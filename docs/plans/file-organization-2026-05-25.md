# 文件整理台账 - 2026-05-25

本次只做非删除整理：盘点、分类、补充忽略规则。没有删除文件，也没有移动大文件路径。

## 当前体量

- `data/`: 54G，是主要占用。
- `benchmarks/`: 5.0G，主要是实验结果。
- `external/`: 2.8G，第三方项目依赖。
- `.venv/`: 746M，本地 Python 环境。
- `style/`: 730M，主要是 motion renderer 相关资源。
- `.remotion/`: 193M，本地 Remotion/Chrome 缓存。

## data 目录拆分

- `data/runs/`: 45G，常规 PIPI 出片运行目录，358 个 run。
- `data/film_explainer/`: 3.5G，影视解说 profile 运行目录，20 个 run。
- `data/tmp/`: 2.5G，临时实验素材和中间产物。
- `data/poetry_montage/`: 2.2G，诗词/影视对白混剪实验。
- `data/cache/`: 1.3G，缓存。
- `data/material_memory/`: 19M，素材记忆库。
- `data/library/`: 4.6M，保留素材库。

## 大文件观察

当前超过 100M 的大文件主要是生成视频和音频：

- 常规出片视频集中在 `data/runs/*/final.mp4` 和 `data/runs/*/PIPI_*.mp4`。
- 影视解说视频集中在 `data/film_explainer/runs/*/final.mp4`、`PIPI_*.mp4` 和派生版本。
- `data/film_explainer/runs/美国精神病人_20260522_181402/asr/film_audio.wav`: 172M。
- `data/tmp/film_explainer_reference/american_psycho_first25m.mp4`: 192M。

## 已整理但未删除

已把以下本地生成目录加入 `.gitignore`，这样它们继续留在磁盘上，但不会再把 git 状态刷乱：

- `.venv-edge/`
- `.remotion/`
- `.vite/`
- `data/tmp/`
- `data/tmp_motion_probe/`
- `data/film_explainer/`
- `data/material_memory/`
- `data/poetry_montage/`
- `data/batches/*.json`
- `data/batches/*.jpg`
- `data/batches/*_frames/`
- `benchmarks/*/results/`

## 建议的下一步整理方案

1. 保留源码和配置：
   - `agents/`, `apis/`, `audio/`, `core/`, `expression/`, `rendering/`, `quality/`, `sources/`, `style/`, `tests/`, `scripts/`, `config/`, `docs/`

2. 保留重要运行结果：
   - 最近一次影视解说主结果：`data/film_explainer/runs/美国精神病人_20260522_181402`
   - 最近手工电影解说结果：`data/film_explainer/runs/美国精神病人_manual_20260523_092130`
   - 常规新闻出片里需要人工挑选最终版的 `data/runs/*/final.mp4`

3. 候选归档，不建议直接删：
   - 旧的 `data/runs/run_*`
   - `data/tmp/icon_motion_50_20260521_194310`
   - `data/tmp/motion_generation_stress_300`
   - `benchmarks/video_ab`
   - `benchmarks/frontier_motion`
   - `benchmarks/full_chain`

4. 候选清理，删除前仍需确认：
   - `.remotion/`
   - `.vite/`
   - `.pytest_cache/`
   - `.ruff_cache/`
   - `__pycache__/`
   - 各模块下的 `__pycache__/`

## 安全原则

- 先做清单，再做移动，最后才考虑删除。
- 任何 `data/runs` 和 `data/film_explainer/runs` 内的内容，在没有确认最终视频是否已保留前，不删除。
- 电影解说相关路径目前可能被报告和 state JSON 引用，移动前需要生成路径映射表。
