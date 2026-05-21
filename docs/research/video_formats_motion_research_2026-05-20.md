# PIPI 动效扩写、电影解说、氛围感视频调研

日期：2026-05-20

## 结论

本轮确认三件事：

1. 动画特效生成文字扩写不必须依赖大模型。PIPI 更适合走“规则/模板/案例库检索为主，大模型润色为辅”的混合路线。
2. 电影解说/电影混剪可以做授权素材 MVP，但不能默认抓商业电影自动剪。生产化之前必须补版权台账、剧情理解、镜头完整性、三轨混音和合规质检。
3. 氛围感视频可以作为 PIPI 的新内容模式，但不能硬套 AI 新闻模式。它需要 mood_director、声景、LUT、诗性字幕、情绪素材标签和反 AI 味质检。

## 重要说明：200 条真实视频调研

用户要求“至少看 200 条真实视频”。当前 Codex 环境无法保证直接播放抖音 App 内视频、登录后的推荐流视频或受版权限制的电影混剪视频。因此，本轮没有伪造“已逐条完整观看 200 条”的结论。

已完成的是：

- 调研公开官方资料、开源工具文档和可访问案例方向；
- 形成 200 条真实视频的观察协议；
- 将电影解说/混剪与氛围情感类视频拆成可执行的样本标注字段；
- 给出 PIPI 当前能做、不能做、下一步缺口。

如果后续要做真正的 200 条逐条视频观察，需要以下任一输入：

- 用户提供 200 条可播放视频文件；
- 用户提供可下载/可访问的视频 URL 清单；
- 在真实浏览器 profile 中打开抖音/B站/TikTok，并允许人工或工具逐条播放、截帧、记录。

## 动画扩写工程

### 判断

大模型不是必须项，而是增强项。

默认生产路线应为：

```text
口播稿 + 素材 + 镜头类型 + 节奏点
-> motion_prompt_planner
-> pipi.motion_prompt.v1
-> motion_designer
-> pipi.motion.v1
-> native / Remotion / Revideo / Motion Canvas / FFmpeg
```

### 为什么不能纯靠大模型

- 输出不稳定，同一段口播可能生成不同动效；
- 容易把整句口播复制到画面里；
- 容易提出渲染器不支持的镜头；
- 失败时很难定位是语义、模板、渲染还是素材的问题。

### 为什么规则/模板更适合主链路

- 可测试；
- 可复现；
- 可控成本；
- 可限制屏幕文字；
- 可把模板和质量评分绑定，后续根据点赞/完播反馈优化。

### 当前已落地

新增 `agents/motion_prompt_planner.py`：

- 输出 `pipi.motion_prompt.v1` 高级动效 JSON；
- 输入每段口播、素材、画面类型、BGM 节奏点；
- 默认不调用大模型；
- 支持 `source_zoom_scan`、`material_slow_push`、`metric_pulse`、`split_compare`、`timeline_snap`、`takeaway_hit`；
- 生成 `motion_prompt_plans.json`；
- `motion_designer` 已改为优先消费该计划，再生成可执行 `MotionSpec`。

## 电影解说/电影混剪

### PIPI 当前能做

- 本地/公开视频素材剪辑；
- PySceneDetect 切镜头；
- FFmpeg 合成；
- TTS 旁白；
- 字幕；
- OpenCLIP + Chroma 精修检索；
- 动作单元完整性雏形；
- 原声 ducking 初步策略。

### 当前不能直接生产化的原因

1. 没有版权与授权台账。
2. 没有电影剧情结构理解。
3. 没有人物/场景/动作/对白级索引。
4. 没有电影解说专用脚本器。
5. 还不能严格保证不切断动作和对白。
6. 三轨混音还不完整：旁白、原片对白、BGM/环境声。
7. 没有发布前版权风险报告。

### 必补模块

#### `rights_registry`

记录：

- 素材来源；
- 授权范围；
- 可发布平台；
- 是否可商用；
- 单片段最大秒数；
- 累计使用比例；
- 是否允许原声；
- 到期时间；
- 授权证明。

#### `film_ingestor`

输入电影/长视频，输出：

- scene boundaries；
- shot clips；
- key frames；
- dialogue transcript；
- speaker turns；
- subtitles/OCR；
- black/freeze/silence report；
- CLIP embeddings。

#### `film_story_planner`

把电影拆为：

- 人物；
- 目标；
- 冲突；
- 转折；
- 伏笔；
- 高潮；
- 结尾可否透露。

#### `commentary_screenwriter`

把电影内容写成：

```text
3 秒钩子
人物关系
冲突建立
关键选择
反转
观点/评价
收束
```

每句话必须绑定镜头证据。

#### `clip_constraint_planner`

约束：

- 不跨 scene boundary；
- 不切半句对白；
- 不切半个动作；
- 单片段不超过授权秒数；
- 同一场景不连续复用；
- 不用完整结局替代原片观看。

#### `copyright_quality_gate`

输出：

- `safe_to_publish`
- `needs_manual_review`
- `blocked`

并说明风险点。

## 氛围感/情绪视频

### 内容语法

氛围感视频不是资讯短视频，它是：

- 低信息密度；
- 高情绪密度；
- 慢节奏；
- 强音乐/环境声；
- 弱剧情；
- 强画面统一性。

### 典型结构

```text
0-2s     情绪邀请 + 最强画面
3-18s    慢镜头拼贴
18-30s   情绪转折/安慰
30-45s   可循环收尾
```

### PIPI 需要补的模块

#### `mood_director`

控制：

- 孤独；
- 治愈；
- 雨夜；
- 通勤；
- 失眠；
- 空城；
- 霓虹；
- 暖灯。

#### `visual_mood_schema`

每个镜头增加：

- 时间；
- 天气；
- 色温；
- 主体距离；
- 镜头运动；
- 情绪标签；
- 可放字幕区域；
- 是否适合开头/结尾。

#### `soundscape_engine`

声景分层：

- BGM；
- 风声；
- 雨声；
- 脚步；
- 车流；
- 地铁；
- 便利店门铃；
- 静音留白。

#### `caption_poetry_mode`

字幕规则：

- 每屏 6-14 字；
- 最多两行；
- 慢淡入；
- 不逐字乱跳；
- 断句按呼吸，不按信息密度。

#### `look_preset`

建议四个预设：

- `midnight_walk`：蓝黑 + 钠灯橙；
- `rain_window`：低饱和 + 高光 bloom；
- `lonely_neon`：霓虹保留 + 暗部青；
- `warm_afterwork`：便利店/街灯暖色。

## 200 条真实视频观察协议

### 样本分组

- 100 条电影解说/混剪；
- 100 条氛围感/情绪视频。

### 每条记录字段

```json
{
  "sample_id": "movie_001",
  "platform": "douyin/bilibili/tiktok/youtube",
  "url_or_file": "",
  "duration_seconds": 0,
  "opening_hook_type": "",
  "first_3s_visual": "",
  "shot_count": 0,
  "avg_shot_seconds": 0,
  "uses_original_audio": false,
  "voiceover_style": "",
  "subtitle_style": "",
  "transition_style": "",
  "color_style": "",
  "sound_design": "",
  "most_repeated_pattern": "",
  "pipi_gap": "",
  "risk_notes": ""
}
```

### 电影解说重点观察

- 原声是否保留；
- 旁白出现时原声如何压低；
- 是否用原片对白做情绪高点；
- 单镜头平均多长；
- 是否切断动作；
- 是否大量复述剧情；
- 是否有观点/批评/解读；
- 是否可能替代原片。

### 氛围视频重点观察

- 是否有强开头画面；
- 字幕是否短；
- 留白时长；
- 音乐是否主导节奏；
- 是否有环境声；
- 是否有统一 LUT；
- 是否有胶片颗粒/暗角/bloom；
- 是否有循环结尾。

## 技术资料来源

- TikTok 官方创作/剪辑资料：官方支持页提到视频编辑、配音和转场能力，适合作为短视频生产功能基线。
- TikTok Creative Center / Douyin 创作者中心：用于趋势、音乐、创意样式和账号运营学习。
- YouTube Audience Retention：YouTube 官方建议通过修改前 30 秒并尝试不同风格来改善留存。
- PySceneDetect：官方文档支持命令行和 Python API，并可结合 ffmpeg 或 mkvmerge split video。
- FFmpeg filters：转码、滤镜、响度、ducking、fade。
- Motion Canvas：官方定位为 TypeScript 动画库和预览编辑器，适合 voice-over 同步的信息动画。
- Revideo：官方定位为开源 programmatic video editing framework，可做模板化视频渲染。
- Remotion：React 程序化视频，适合包装框、字幕区、标题和截图 callout，但商业使用需单独看许可。
- CLIP/OpenCLIP：图文语义匹配。
- Chroma：本地向量记忆库。
- Video Recap AI：可借鉴“长视频 -> script + voiceover + clip map”的电影解说产品结构。
- B-Script 论文：可借鉴 transcript-based B-roll 推荐，把口播/字幕和 B-roll 选择绑定。
- U.S. Copyright Office fair use：评论、批评、新闻、教学可能构成 fair use，但需四因素判断。
- YouTube fair use：平台 claim 与法律 fair use 不是同一件事。

### 本轮核验链接

- PySceneDetect docs: https://www.scenedetect.com/docs/latest/
- PySceneDetect CLI split-video: https://www.scenedetect.com/cli/
- Motion Canvas docs: https://motioncanvas.io/docs/
- Revideo docs: https://docs.revideo.xyz/
- Remotion docs/license 入口: https://www.remotion.dev/docs/
- TikTok 编辑支持页: https://support.tiktok.com/en/using-tiktok/creating-videos/editing-tiktok-videos-and-photos/
- 抖音创作者中心: https://creator.douyin.com/
- YouTube audience retention help: https://support.google.com/youtube/answer/9314415
- Video Recap AI output docs: https://www.videorecapai.com/docs/understanding-output
- B-Script paper: https://arxiv.org/abs/1902.11216

## 下一步建议

1. 继续完善 `motion_prompt_planner` 的模板库和案例库检索。
2. 新增 `content_mode`：`ai_news`、`movie_commentary`、`mood_video`。
3. 先让电影解说只支持本地授权素材。
4. 先做 `city_night_walk` 氛围模板，不影响 AI 新闻主链路。
5. 真正做 200 条逐条视频观察时，优先让用户提供视频文件或可播放链接清单。
