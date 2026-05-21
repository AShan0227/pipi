# PIPI 工程记忆：2026-05-13 全链路压测与质量修复

这份文件用于保存本轮 PIPI 播客项目的工程改进记忆，避免上下文结束后丢失。项目已经有 `product_knowledge` 机制，但它主要保存研究启发、产品动作和实验 backlog；本文件补充“已经做过什么、当前基准是什么、后续别踩哪些坑”。

## 当前产品定位

PIPI 的核心方向不是“凭空生成视频”，而是：

1. 抓取真实信息和素材；
2. 生成有观点、可追溯来源的脚本；
3. 按脚本逐段匹配真实视频、截图、网页证据和必要的动画补充；
4. 用统一包装 UI、字幕、配音和节奏做成短视频；
5. 通过质量门和压测结果反哺下一轮改进。

一句话：PIPI 应该是可信知识内容的 Evidence-to-Clip 系统。

## 本轮已完成的关键改进

### 1. LLM 路由与降级

- 增加/强化多渠道 LLM 路由、超时、失败冷却和 fallback 逻辑。
- 保留 Codex CLI/GPT-5.5、DeepSeek 等路线，但不让单个渠道卡死全链路。
- 当前结论：LLM 通道仍然是最大不稳定点，视频能出片，但观点、导演审美、脚本质量会明显受 fallback 影响。

### 2. 全链路 10 次压测

- 新增完整链路压测脚本，用于连续跑素材抓取、写稿、导演、渲染、质检。
- 最近一次 10 次压测结果目录：
  `/Users/sylvan/Documents/Playground/播客/benchmarks/full_chain/results/full10_20260513_025229`
- 样片路径：
  `/Users/sylvan/Documents/Playground/播客/benchmarks/full_chain/results/full10_20260513_025229/artifacts/run_20260513_full10_20260513_025229_01/PIPI_20260513_025703.mp4`

### 3. 信息源与素材抓取

- 加强 source cache、软失败处理和素材抓取容错。
- 强化 `material_scout` / `material_backfill` 的 query 质量，减少泛泛的 `AI demo video` 这类低价值素材。
- 区分 `video_query` 和真正 ready 的本地视频，避免导演误以为“搜到候选”就是“有素材”。
- 提升真实视频下载数量，并过滤空 URL、重复 URL、空 summary、占位 source。

### 4. 日报选题与脚本污染控制

- 增加 AI 新闻过滤逻辑，减少动漫、个人日记、非 AI 内容混入。
- 对每日 AI 大事采用更稳定的多源聚合，不再随机被单个 YouTube/GitHub 条目带偏。
- 修复 `youtube.com`、`example.com`、`github.com` 等来源域名直接进入脚本文案的问题。
- 对泛化来源标题做清洗，避免视频里出现“正文太短保留为截图候选”“资料缺口”等内部工程词。

### 5. 导演层与素材调度

- 不再在 director 层硬塞视频比例，而是让素材入口先提高真实视频质量。
- 对同一 parent 视频设置复用上限，避免后半段全是同一素材。
- 替换重复素材时优先使用真实截图/真实素材，而不是默认走 `image_motion`。
- 对 `image_motion` 做定位：只能作为补充，不能成为主线。

### 6. 字幕、配音与对齐

- 采用更细的字幕断句思路：保护品牌名、模型名、金额、百分比，避免 1-3 字孤儿字幕。
- 加强字幕可读性质检：单条字幕长度、停留时长、阅读速度、越界检查。
- 当前默认仍偏 faster-whisper 路线，后续可接 stable-ts / WhisperX 做精修模式。

### 7. 动画与混剪方向

- 明确动画不是主内容，只是当真实素材不足或需要解释数据关系时补充。
- 后续优先路线：
  - FFmpeg 本地 motion effects：截图 punch-in、证据高亮、滚动 reveal、freeze frame 标注、split compare；
  - Motion Canvas / Revideo：做高级解释型动画和口播同步；
  - PySceneDetect：把抓到的视频切成有动作变化的小段；
  - OpenCLIP + Chroma：做本地素材语义检索与长期素材记忆。

## 最近 10 次压测基准

- 压测日期：2026-05-13
- 主题：2026-05-13 AI 大事汇总
- 完整出片：10/10
- 最低分：80
- 平均分：80.0
- 最高分：80
- ready visual assets：550
- ready videos：490
- ready screenshots：60
- broll 使用总数：80
- screenshot 使用总数：218
- image_motion 使用总数：94
- image_motion 比例最高约 27.5%，低于 35% 警戒线
- 脚本域名污染：0
- 测试完成后 pytest：280 passed，30 warnings

注意：压测 runner 把 10 次都标为 failed，主要原因是 LLM 调用失败/超时被计入错误；但成片链路本身完成了。后续需要把“fallback 模式下的可接受出片”和“真正失败”区分开。

## 仍然需要优先解决的问题

### P0：LLM 通道稳定性

Codex CLI/GPT-5.5 和 DeepSeek 在长链路里仍会超时或失败，导致 trend、researcher、script_planner、screenwriter、director 多数走 fallback。当前视频能生成，但“观点感”和“导演审美”会受影响。

建议：接一个稳定 API 渠道作为正式生产主路，Codex CLI 更适合作为辅助或调试，不宜作为唯一主路。

### P0：素材与字幕逐段匹配

虽然 ready 视频数量上来了，但还要继续保证“这一句说什么，画面就给什么证据”。不能只看素材总量，还要看每段脚本和素材的语义匹配。

建议：继续推进 OpenCLIP/Chroma、PySceneDetect、逐段 material contract。

### P1：真实素材上的动效

当前动画不应该再出现大块丑卡片或内部工程提示。更适合做在真实素材上的局部强调：

- 缩放到证据区域；
- 高亮关键句；
- 箭头/框选；
- 截图滚动；
- split compare；
- 视频 freeze frame 后打标注。

### P1：字幕与配音精修

字幕功能已经具备，但还需要字幕导演：

- 按停顿断句；
- 避免中英文品牌名断开；
- 避免字幕越界；
- 字幕不要挡住截图证据；
- 配音和字幕时间窗需要更紧。

## 后续开发必须保留的规则

1. `video_query` 不能算 ready video。
2. 失败、空 URL、重复 URL、空 summary 的素材不能进入视觉主线。
3. `youtube.com`、`example.com` 等域名不能直接进入脚本文案或标题。
4. `image_motion` 只能补充，不能替代真实素材主线。
5. 同一 parent 视频不能无限复用，超过上限要换素材或二次补抓。
6. 底部大标题是整条视频的核心总结，不能和逐句字幕混用。
7. UI 外框暂时固定为“PIPI 播客”包装，不要随意改风格。
8. 字幕不能越界，不能大段覆盖画面，不能和画面里的正文重复堆叠。
9. 动画不能出现内部工程词，例如“资料缺口”“二次补抓”“正文太短保留为截图候选”。
10. PIPI 的主线是“真实资料包 -> 有观点的稿子 -> 逐段素材匹配 -> 包装化成片”。

## 建议进入 product knowledge 的下一步

把每次完整链路的 `scorecard`、`decision_trace`、素材统计和人工观看反馈自动写入 `product_actions.jsonl` / `product_experiments.jsonl`，形成真正的长期产品学习闭环。

建议新增字段：

- `target_module`
- `metric`
- `baseline`
- `experiment_result`
- `human_feedback`
- `status`
- `next_action`

这样 PIPI 的知识库就不只是研究资料，而会成为项目自己的产品大脑。
