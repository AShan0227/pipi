# 2026-05-06 AI 新闻视频 AB Test 报告（当前版）

测试日期：2026-05-07
统一主题：`今日 AI 大事：模型开始进入真实世界的闸口`
统一输入：

- `benchmarks/video_ab/prompts/ai_news_20260506.json`
- `benchmarks/video_ab/prompts/ai_news_20260506.md`

本轮采用“固定事实 + 固定中文口播主线”的方式，避免每个项目因为抓源、写稿不同而无法比较。重点比较的是：同一个主题进入各项目后，视频生产流程、画面表达、音频字幕、可追踪性和工程稳定性有什么差异。

## 参与项目

| 项目 | 本轮状态 | 输出定位 | 选择原因 |
| --- | --- | --- | --- |
| Pipi 当前版 | 已出片 | 中文 AI 新闻竖屏口播 | 本项目当前能力基准 |
| Pipi 旧基准版 | 已保留 | 旧版中文竖屏口播 | 用来衡量这几轮修复后的变化 |
| MoneyPrinterTurbo | 已出片 | 传统短视频自动生成流水线 | 开源成熟度高，参数层、批量、TTS、字幕、BGM 较完整 |
| OpenMontage | 已出片 | 横屏 motion-graphic explainer | Remotion 组件化视觉表达强，适合借鉴视觉 DSL |
| short-video-maker | build 通过，未出片 | REST/MCP 短视频服务 | 缺 Pexels key 且英文优先，本轮不适合直接做中文 AI 新闻样片 |

参考项目：

- MoneyPrinterTurbo: https://github.com/harry0703/MoneyPrinterTurbo
- OpenMontage: https://github.com/calesthio/OpenMontage
- short-video-maker: https://github.com/gyoridavid/short-video-maker

## 输出文件与客观指标

| 系统 | 输出文件 | 时长 | 分辨率 | 大小 | 音频 |
| --- | --- | ---: | --- | ---: | --- |
| Pipi 当前版 | `benchmarks/video_ab/results/pipi/ai_news_20260506.mp4` | 63.73s | 1080x1920 | 4.92 MB | 有，mean -23.0 dB |
| Pipi 旧基准版 | `benchmarks/video_ab/results/pipi/ai_news_20260506_legacy_codevideo720.mp4` | 68.43s | 720x1280 | 2.61 MB | 有，mean -23.0 dB |
| MoneyPrinterTurbo | `benchmarks/video_ab/results/moneyprinterturbo/ai_news_20260506.mp4` | 72.00s | 1080x1920 | 4.27 MB | 有，mean -22.9 dB |
| OpenMontage | `benchmarks/video_ab/results/openmontage/ai_news_20260506.mp4` | 48.04s | 1920x1080 | 3.68 MB | 有轨但近似静音，mean -91.0 dB |

完整机器指标：`benchmarks/video_ab/results/metrics.json`

## Pipi 当前版

输出：

- `benchmarks/video_ab/results/pipi/ai_news_20260506.mp4`
- run: `data/runs/run_20260506_ab_pipi_current`
- `errors: []`
- critic: `pass`

视觉引擎分布：

| visual_engine | 数量 |
| --- | ---: |
| screenshot | 4 |
| animation | 3 |
| code_video | 3 |
| freeze_frame | 1 |
| image_motion | 1 |

优点：

- 已从旧版 `code_video 8/8` 变成截图、数据动画、资料卡、少量 AI 图混合。
- 已达到 1080x1920，解决旧基准 720x1280 的规格问题。
- 有完整中文口播、字幕、音频、状态快照和决策 trace。
- 固定输入下可以复跑，且最终无错误。

问题：

- critic 仍提示 pacing 只有 `0.514`，节奏偏平。
- fun 分数 `0.65`，说明叙事还偏“汇报”，缺少短视频里能抓人的反应点、转折和吐槽。
- 截图虽然真实，但画面仍像“资料展示”，还没有做到“录屏式证据 + 镜头调度”。
- 视觉组件仍偏粗糙：资料卡和数据卡可读，但美术层次弱于 OpenMontage。

结论：

Pipi 当前版已经不是“不能出片”或“全是 code_video”的状态了，核心短板变成：节奏、视觉组件质感、真实素材调度。

## Pipi 旧基准版

输出：

- `benchmarks/video_ab/results/pipi/ai_news_20260506_legacy_codevideo720.mp4`
- run: `data/runs/run_20260506_ab_pipi`
- `errors: []`
- 视觉引擎：`code_video 8/8`
- 分辨率：720x1280

问题：

- 画面单一，全是信息卡。
- 没有真实截图、没有数据动画、没有外部素材。
- 分辨率不达标。

结论：

旧版问题主要在 director/storyboard 和视觉引擎选择，不在语音、字幕、合成链路。

## MoneyPrinterTurbo

输出：

- `benchmarks/video_ab/results/moneyprinterturbo/ai_news_20260506.mp4`
- 运行命令：`benchmarks/video_ab/external/MoneyPrinterTurbo/.venv/bin/python benchmarks/video_ab/run_moneyprinterturbo_ai_news.py`

优点：

- 产品化流水线成熟：TTS、字幕、BGM、素材拼接、分辨率、批量参数都比较完整。
- 默认能出 1080x1920。
- 适合“给脚本 + 给素材，快速批量生成短视频”。

问题：

- 本轮使用本地测试图，素材和 AI 新闻语义弱相关。
- 素材不足时会循环素材，日志里出现 duration mismatch 和素材循环 warning。
- 没有 Pipi 这种 source/research/script/storyboard/decision trace，出了片但不容易解释“为什么这么剪”。

对 Pipi 的启发：

- 做一个更产品化的参数层：分辨率、字幕样式、BGM、素材库、批量数量。
- 加本地素材库和素材预检，避免外部 API 不稳时只能出资料卡。
- 增加 batch variants，同题自动出 2-3 个版本。

## OpenMontage

输出：

- `benchmarks/video_ab/results/openmontage/ai_news_20260506.mp4`
- 运行方式：`npx remotion render src/index.tsx Explainer ... --props ...`

优点：

- 视觉组件强：hero title、callout、comparison、KPI grid、progress bar、stat reveal 都很适合新闻解释。
- 信息结构非常清楚，适合横屏 explainer 或投屏解说。
- Remotion props 驱动值得 Pipi 借鉴。

问题：

- 本轮音频近似静音，不是完整口播短视频。
- 默认横屏，不是抖音/视频号竖屏口播链路。
- 历史验证发现 props enum 错误会拖到渲染后段才暴露，schema 校验需要前置。

对 Pipi 的启发：

- 在 `Shot` 和具体渲染之间增加 `VisualSpec` 层。
- 把数据卡、对比卡、进度卡、来源卡变成枚举化组件，而不是都塞进 `visual_prompt`。
- 渲染前做 Pydantic/JSON Schema 校验。

## short-video-maker

状态：

- `pnpm build` 成功。
- 未纳入本轮出片。

未出片原因：

- 当前环境没有 `PEXELS_API_KEY`。
- 项目没有本地素材 fallback，无 key 会直接退出。
- 当前实现偏英文 Kokoro TTS + 英文 Whisper。

对 Pipi 的启发：

- REST/MCP、队列、状态查询、下载接口值得借鉴。
- `scenes: [{ text, searchTerms }]` 的输入形式适合外部 agent 调用。

## 总结：Pipi 当前主要问题在哪里

| 环节 | 当前问题 | 证据 | 优先级 |
| --- | --- | --- | --- |
| 节奏 | 段落和镜头仍偏平，缺少反应点 | critic pacing `0.514` | P0 |
| 趣味性 | 新闻判断清楚，但不够“短视频化” | critic fun `0.65` | P0 |
| 视觉组件 | 数据卡/资料卡可用但设计感弱 | 对比 OpenMontage | P1 |
| 素材调度 | 有截图，但还不是录屏式证据链 | 当前 Pipi contact sheet | P1 |
| 产品化参数 | 缺 Web/API/批量/素材库参数层 | 对比 MoneyPrinterTurbo | P1 |
| benchmark | 目前靠脚本和报告，尚未形成命令化评测面板 | 本轮人工整合 | P2 |

## 下一步建议

1. 先做节奏层：让 director 自动把长段拆成“来源截图 2-4s + 数据卡 2-4s + 反应/判断 1-2s”。
2. 做 `VisualSpec`：把 `source_card`、`data_counter`、`compare_card`、`timeline`、`quote_card`、`takeaway_card` 枚举化。
3. 做素材库：把网页截图、GitHub、arXiv、公司博客截图缓存成可复用素材。
4. 做 benchmark CLI：一条命令跑 Pipi/OpenMontage/MoneyPrinterTurbo，并生成 metrics + contact sheet + report。
5. 再做 batch AB：同一主题自动出 3 个 Pipi 版本，按 hook、节奏、视觉风格对比。
