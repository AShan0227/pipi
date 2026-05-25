# PIPI 电影解说产品方案

日期：2026-05-25

## 1. 产品定位

电影解说不是新闻混剪的一个主题分支，而是 PIPI 的第二条视频生产 profile。

新闻混剪的核心链路是：

```text
主题 / 新闻事件
-> 搜索和筛选素材
-> 写稿
-> 按稿混剪
```

电影解说的核心链路是：

```text
本地影视素材
-> 影片理解
-> 解说稿结构化
-> 稿子句子反向匹配电影片段
-> 去重 / 节奏 / 版权 / 字幕 QC
-> 成片
```

因此 `film_explainer` 应该保持独立 profile，不与 AI 新闻大事复用同一条出片流程。

## 2. 外部调研结论

### 2.1 留存：前 30 秒决定成败

YouTube 官方 audience retention 文档建议创作者修改并实验视频前 30 秒，以找到能让观众继续看的开场形式。

对电影解说来说，这意味着不能平铺直叙地说“今天讲一部电影”，而应该使用：

```text
爆点原声 / 视觉冲突
-> 观点判断
-> 回到故事开头
```

这和我们上周测试《美国精神病人》得到的结论一致：剧情顺序开头太平，雨衣段落、名片段落、律师否认段落更适合作 hook。

参考：

- YouTube Help: Measure key moments for audience retention
- YouTube Blog: Four tips to hook your viewers on YouTube

### 2.2 平台风险：必须显著原创化

YouTube 的 reused content policy 明确关注频道是否只是复用已有内容；能通过的方向通常是加入显著原创评论、实质修改、教育或娱乐价值。YouTube 也说明 reused content 和 copyright/fair use 是两套不同机制。

美国版权办公室和 YouTube fair use 文档都强调 fair use 需要综合考虑四个因素：使用目的、作品性质、使用数量、市场影响。

对 PIPI 的产品约束是：

```text
不要生成“压缩版电影”
不要只复述剧情
不要长时间连续播放原片
必须有解说观点、重组结构、评论判断和节奏改造
必须记录片段占比、单片段长度和发布前人工复核
```

参考：

- YouTube Help: YouTube channel monetization policies
- YouTube Help: Fair use on YouTube
- U.S. Copyright Office: More Information on Fair Use

### 2.3 制作流程：标准化比单点工具更重要

中文影视解说实操资料普遍把流程拆成：

```text
选题
看片 / 拉片
写解说文案
配音
按文案找片段
剪辑
字幕
BGM
封面 / 发布
```

其中高质量内容的关键不是“自动字幕”这种单点能力，而是：

```text
开头有钩子
文案短句化
画面跟着口播走
BGM 不压配音
字幕不遮挡画面
节奏不能拖
```

参考：

- 影视解说爆款打造全指南
- 视频解说配音流程资料
- 短剧解说制作流程资料

### 2.4 技术方向：文本、画面、对白必须一起用

电影 recap 相关研究强调，电影解说天然是“画面 + 文本摘要”同步内容；纯文本或纯视觉都不够。MovieRecapsQA 提到视觉问题仍然很难，模型容易依赖文本输入。Condensed Movies Dataset 的方向则强调角色、对白、视觉和上下文共同用于检索。

对 PIPI 来说，不能只靠字幕语义匹配。应该综合：

```text
解说句子
原片字幕
场景摘要
人物
动作
情绪
视觉关键词
运动强度
音频峰值
上下文位置
```

参考：

- MovieRecapsQA
- Condensed Movies: Story Based Retrieval with Contextual Embeddings
- PySceneDetect 官方文档
- OpenAI CLIP

## 3. 当前 PIPI 已有基础

上周已经打通的能力：

```text
film_explainer profile
本地电影输入
字幕 / ASR 提取
场景切分
scene vector index
角色 / 语义场景分析
hook selector / visual hook analyzer
film_auto_clip_selector
film_director 多镜头 storyboard
字幕黑边遮挡与原字幕保护
source audio / BGM / voice 混音
rights manifest
QC report
```

其中最重要的新链路是：

```text
稿子句子 / action unit
-> 电影语义片段
-> 去重
-> 节奏校验
-> 多镜头 storyboard
```

但当前仍然是“能跑通”，还没有到“稳定好看”。

## 4. 核心问题

### 4.1 画面对应不够强

目前匹配仍偏字幕和词面。例如解说说“体面崩坏”，系统可能找到字幕相关片段，但观众看到的画面未必一眼对应“崩坏”。

产品要求：

```text
每句解说必须绑定可解释的画面理由
自动输出为什么选这个片段
低匹配片段必须标红等待人工复核
```

### 4.2 爆点开场还没有完全产品化

现在知道雨衣段落好，但系统需要从未知影片里自动找出同类片段。

爆点不能只按字幕选，要按多模态评分：

```text
对白冲突
视觉冲突
人物表情
运动强度
音频峰值
剧情反转
尺度风险
完整性
```

### 4.3 稿子生成需要服务剪辑

现在稿子如果只是“剧情复述”，后续再怎么剪都容易平。

产品要求稿子输出时就带剪辑意图：

```text
段落文本
观点功能
适合画面
人物
动作
情绪
是否需要原声
是否可用 AI 补画面
```

### 4.4 节奏和完整性要硬约束

上周暴露过：

```text
人物话没说完被切走
字幕遮挡原片字幕
片段重复
短片段被循环撑长
开场突兀
```

这些不能只靠人工感觉，必须变成自动 QC。

## 5. 产品目标

### 5.1 短期目标

先稳定做出 3-5 分钟电影解说样片。

验收标准：

```text
开头 5-15 秒有爆点原声或强视觉
解说不是简单剧情复述
80% 以上句子画面明显对应
无明显重复片段
无台词未说完硬切
字幕不遮挡原片字幕
配音清晰，BGM 不抢声
输出版权 / 片段占比报告
```

### 5.2 中期目标

形成半自动工作台：

```text
输入本地电影
自动分析影片
给出 3-5 个 hook 候选
生成 2-3 版解说稿
自动匹配片段
输出预览与 QC
人工选择 / 替换问题片段
一键渲染
```

### 5.3 长期目标

形成可复用的影视解说生产系统：

```text
电影
电视剧
短剧
纪录片
动漫
```

每种类型有不同 profile，但共享：

```text
影片理解
多模态选段
稿子结构
字幕 / 音频 / QC
版权守卫
```

## 6. 产品流程设计

### 6.1 输入层

用户提供：

```text
本地视频路径
可选字幕文件
目标时长
解说风格
剧透程度
横屏 / 竖屏
发布平台
版权策略
```

系统输出基础资产：

```text
film_index.json
subtitle_cues.json
scene_vector_index.json
semantic_scenes.json
character_map.json
hook_candidates.json
```

### 6.2 影片理解层

需要把电影拆成四种索引：

```text
时间索引：场景、镜头、字幕、音频峰值
剧情索引：起因、冲突、反转、高潮、结局
人物索引：角色、关系、出场段落、情绪变化
视觉索引：动作、空间、光线、运动强度、暴力/风险标签
```

### 6.3 Hook 选择层

候选类型：

```text
原声对白 hook
视觉冲突 hook
反转信息 hook
主题句 hook
悬念问题 hook
```

评分：

```text
hook_score =
  对白冲突分
  + 视觉冲击分
  + 音频峰值分
  + 情绪强度分
  + 主题相关分
  - 剧透惩罚
  - 尺度风险惩罚
  - 不完整惩罚
```

强制规则：

```text
不能切断一句完整台词
不能切断一个关键动作
保留原声 3-12 秒
保留原片字幕或生成翻译字幕
解说字幕不能覆盖原片字幕
```

### 6.4 稿子层

稿子结构推荐：

```text
爆点原声
观点判断
回到开头
人物设定
冲突升级
中段反转
最终失控
主题回扣
```

每个段落的数据结构：

```json
{
  "text": "一张名片，能把一个华尔街精英逼到崩溃。",
  "purpose": "hook_bridge",
  "visual_intent": "名片特写、贝特曼表情变化、群体竞争压力",
  "characters": ["Patrick Bateman"],
  "actions": ["看名片", "表情失控"],
  "emotion": "嫉妒、压抑、崩溃",
  "needs_source_audio": false,
  "risk_level": "low"
}
```

### 6.5 自动选段层

当前已有 `film_auto_clip_selector`，后续升级为：

```text
ScriptActionUnit
-> candidate scenes
-> candidate shots
-> multimodal score
-> diversity / dedupe
-> rhythm gate
-> binding report
```

匹配分：

```text
match_score =
  文本语义
  + 字幕对白
  + 视觉关键词
  + 人物匹配
  + 动作匹配
  + 情绪匹配
  + 剧情阶段匹配
  + 运动强度适配
  + 上下文连续性
```

### 6.6 剪辑层

基础规则：

```text
每个 action unit 绑定 1 个主镜头
超过 4 秒的解说句允许拆 2-3 个镜头
同一 source scene 不连续重复
同一时间窗口不反复使用
重要台词必须完整
短素材不能循环撑长
必要时使用反应镜头、环境镜头、道具特写补节奏
```

### 6.7 字幕与音频层

规则：

```text
电影原声 hook：保留原片字幕或翻译字幕
解说段：字幕放下方黑边
一行尽量短句
不要盖住人物脸、关键道具、原片字幕
BGM 永远低于人声
原片声音可做 ambience_under 或 feature
```

### 6.8 QC 层

自动检查：

```text
字幕重叠
台词未说完切走
动作未完成切走
片段重复
画面和稿子弱对应
单片段过长
总引用时长过高
BGM 压人声
黑边 / 横竖屏错误
暴力血腥风险
剧透风险
```

输出：

```text
film_qc_report.json
film_qc_report.md
auto_clip_selection_report.json
rights_manifest.json
```

## 7. 功能模块路线图

### P0：把样片质量拉起来

1. 强化 `film_auto_clip_selector`
   - 加人物、动作、情绪、视觉分
   - 降低纯字幕词面权重
   - 输出每句选择理由

2. 强化 hook selector
   - 多模态爆点打分
   - 完整台词保护
   - 完整动作保护

3. 强化 QC
   - 台词完整性
   - 动作完整性
   - 字幕遮挡
   - 重复片段

### P1：做人工可控的 review loop

新增一个 `film_review_packet`：

```text
每句解说
候选片段 top 5
当前选择理由
风险标签
替换命令
预览截图
```

用户可以改：

```text
这一句换候选 2
这个段落保留原声
这个片段延长到台词结束
这段不要用暴力画面
```

### P2：做风格模板

风格不是只影响文案语气，也影响剪辑。

```text
悬疑解说：慢推进、疑问、低频 BGM、暗色画面
爽感解说：快节奏、高密度反转、强字幕强调
深度解说：观点优先、更多留白、片段更少但更准
吐槽解说：反差、停顿、表情镜头、节奏断点
```

### P3：平台与版权策略

按平台导出：

```text
抖音 / 快手：强 hook、短句、竖屏可选
B 站：横屏、完整分析、字幕细节更强
YouTube：更重视 reused content 风险、评论性和教育性
```

## 8. 验收指标

### 工程指标

```text
影片索引成功率 >= 95%
字幕 / ASR 可用率 >= 90%
每句绑定率 >= 95%
重复片段率 <= 5%
节奏风险 <= 2 处 / 3 分钟
渲染失败率 <= 5%
```

### 内容指标

```text
前 15 秒不平铺直叙
前 30 秒有明确悬念或观点
画面与解说强对应
观众不需要看过原片也能理解
看完不是替代原片，而是获得观点或情绪价值
```

### 风险指标

```text
单片段长度受控
连续原片时长受控
总引用占比受控
暴力 / 血腥片段人工复核
输出 rights_manifest
输出人工发布提醒
```

## 9. 推荐下一步

不要马上换很多电影做广泛测试。先用《美国精神病人》做一条 3-5 分钟标杆样片。

目标：

```text
雨衣或名片爆点开场
解说稿有明确主题判断
每句画面可解释
无重复片段
无台词硬切
字幕位置稳定
音量平衡
输出完整 QC
```

完成这条标杆样片后，再把流程泛化到第二部电影。

## 10. 参考资料

- YouTube Help: Measure key moments for audience retention  
  https://support.google.com/youtube/answer/9314415

- YouTube Blog: Four tips to hook your viewers on YouTube  
  https://blog.youtube/creator-and-artist-stories/four-tips-to-hook-your-viewers-on

- YouTube Help: YouTube channel monetization policies  
  https://support.google.com/youtube/answer/1311392

- YouTube Help: Fair use on YouTube  
  https://support.google.com/youtube/answer/9783148

- U.S. Copyright Office: More Information on Fair Use  
  https://www.copyright.gov/fair-use/more-info.html

- PySceneDetect API  
  https://www.scenedetect.com/api/

- OpenAI CLIP  
  https://openai.com/research/clip

- MovieRecapsQA: A Multimodal Open-Ended Video Question-Answering Benchmark  
  https://arxiv.org/abs/2601.02536

- Condensed Movies: Story Based Retrieval with Contextual Embeddings  
  https://arxiv.org/abs/2005.04208

- 影视解说实操流程资料  
  https://www.fuyuan7.com/?post=250

- 视频解说配音流程资料  
  https://www.4hmusic.com/site-List/show-17-79
