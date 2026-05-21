# Pipi 🎬

**AI 圈最懂八卦的技术宅** — 自动化视频内容工作室

把每天的 AI 资讯（X / YouTube / GitHub / arXiv / 投融资 / 八卦）变成一条 3 分钟的短视频，发到抖音/B站/小红书。
多 agent 协作（侦察 → 编剧 → 观众预测 → 埋点 → 导演 → 配音 → 剪辑 → 质检 → 发布）。
单人/双人对话/圆桌三种表达模式可切换。

## 🧭 设计原则

| 维度 | 决策 |
|---|---|
| 受众 | 核心 20% AI 从业者 / 中坚 35% PM 创业者 / **外围 45% 普通人** |
| 内容公式 | 信息 35% + 趣味 25% + 观点 25% + 实用 15% |
| 视觉 | 国外 AI 频道节奏 (Fireship/Wes Roth) × 日韩综艺语言 (字幕+SFX+反应) |
| 时长 | 抖音 3 分钟主战场（不走极短）|
| 成本 | 本地优先，必要时调用免费 API 额度池，必要时上 Seedance/HappyHorse 付费 |
| 差异 | 评论预测 + 埋点工程（市面无）+ 数据回流闭环（Phase 2）|

## 📐 架构

```
sources/        → 信息源（HN/arXiv/RSS/GitHub/YouTube/X/Reddit/Crunchbase）
   ↓
agents/         → 11 个角色（producer / scout / trend / researcher / screenwriter /
                            audience / hook_engineer / director / editor / critic / publisher）
   ↓
apis/           → 外部 API 适配（Claude LLM / HappyHorse/Kling/Vidu/Hailuo/Seedance / Pexels / FLUX）
                   含 quota_pool.py 跨 API 自动选最优可用
   ↓
expression/     → voice (单/双/克隆) + visual (code-as-video / AI 生成 / B-roll / clip 搜 / 反应)
   ↓
audio/          → BGM 库 + 节拍卡点 + SFX 综艺音效 + 混音 LUFS 平衡
rendering/      → 时间线拼接 + AutoFlip 横转竖 + subtitle_segmenter + ASS 烫字
   ↓
quality/        → 节奏分析 / 钩子强度 / A/B 变体 / 一致性
publishing/     → 抖音 (social-auto-upload) / B 站 / 小红书 / 视频号
feedback/       → (Phase 2) 抓真实指标 → 反推 agent 决策权重
telemetry/      → 决策追溯 / 成本统计 / 日志
ui/             → FastAPI + (Phase 2) Next.js 前端
prompts/        → 所有 agent 的 prompt（版本化，可 A/B）
style/          → brand.yaml + 字幕 ASS / 镜头库 / 钩子模板 / 转场
data/           → cache (避免重复下载/生成) + library (素材) + runs (历史)
config/         → studio.yaml / brand.yaml / personas.yaml + 信息源订阅列表
core/           → state schema (PipiState) + LangGraph 主编排 + checkpoint
```

## 🚀 快速开始

```bash
# 1) 安装依赖
cd /Users/sylvan/播客
python3 -m venv .venv
source .venv/bin/activate
pip install -e .

# 2) LLM 后端选择（默认 cli = 你的 Claude Code 订阅，¥0 成本）
#    若要切 API key：export PIPI_LLM_BACKEND=api && export ANTHROPIC_API_KEY=...

# 3) 检查环境
python cli.py doctor

# 4) 生成 BGM/SFX 占位素材
python scripts/seed_assets.py

# 5) 启动 KB 后台守护 (每 4 小时自动抓 + 抽实体 + 故事线)
bash scripts/launchd/install.sh install
# 看日志: tail -f ~/Library/Logs/pipi-kb-daemon.log
# 手动跑一次: python cli.py kb run

# 6) 试 scout (不调 LLM)
python cli.py scout --limit 10

# 7) 跑完整 pipeline (走你的 Claude Code 订阅)
python cli.py run --brief "今天讲 HappyHorse 干掉 Seedance"

# 8) 启动 API 服务
python cli.py serve --port 8000
```

字幕默认使用 `faster-whisper small`。需要更重的字幕精修模式时再装可选依赖：

```bash
pip install -e ".[subtitle-refine]"
# 然后在 config/studio.yaml 里把 output.subtitles.alignment_backend 改成 stable_ts 或 whisperx
```

## 🧠 KB 知识库

后台 daemon 持续抓取 + 抽取（人/公司/产品/事件/关系）+ 每天早 8 点出 briefing：

```bash
pipi kb stats                  # 查看 KB 大小
pipi kb run                    # 手动跑一轮
pipi kb brief                  # 强制重建今日 briefing
pipi kb search "OpenAI"        # FTS5 搜历史 items
python cli.py product-kb        # 把工程化研究 ledger 导入成 ProductAction / ProductExperiment

bash scripts/launchd/install.sh install     # 安装 daemon
bash scripts/launchd/install.sh status
bash scripts/launchd/install.sh logs
bash scripts/launchd/install.sh uninstall
```

KB 输出 `data/knowledge/briefings/YYYY-MM-DD.md` 给 producer 当 north star。
Researcher 在写脚本前会查 KB，把历史脉络/实体关系/已讲过的话题都喂给编剧。

## 🎛 关键命令

```bash
pipi run                              # 自治模式跑一次
pipi run --duo                        # 双人对话模式
pipi run --brief "xxx" --aspect portrait --length 180
pipi run --publish                    # 自动发布到平台 (谨慎)
pipi sources                          # 列出启用的信息源
pipi scout                            # 只抓信息不出片
pipi serve                            # FastAPI 服务
pipi config show brand                # 看 brand.yaml
pipi doctor                           # 环境检查
```

## 🎙 表达模式

```yaml
# config/studio.yaml
expression:
  default_mode: single   # 默认单人解说
  tts:
    engine: edge         # 默认使用 edge-tts；需要本地 CosyVoice 时再手动切 auto/cosyvoice
```

切换：
```bash
pipi run --duo                       # 双人对话（老 P + 小皮）
```

双人模式下：
- 编剧切到 `prompts/screenwriter/dialogue_duo.md`
- 配音用 edge-tts 两种音色（PersonaPlex 等克隆音色后接入）
- 字幕用角色色卡（青色/黄色）
- 节奏更碎，互动张力强

### 本地 CosyVoice 配音

Pipi 已接入 CosyVoice 作为可选本地中文配音路线，适合后续继续测试“新闻感 + 情绪控制”的短视频口播。它以本地 FastAPI 服务形式接入，不需要 API key；当前默认配音先切回 edge-tts，等 CosyVoice 稳定性调好后再打开 `engine: auto` 或 `engine: cosyvoice`。

推荐部署方式：

```bash
cd /Users/sylvan/Documents/Playground
git clone https://github.com/FunAudioLLM/CosyVoice.git external/CosyVoice
cd external/CosyVoice
# Pipi 当前使用 CosyVoice-300M-Instruct 的 /inference_instruct 接口
uv venv .venv-cosyvoice --python 3.10
.venv-cosyvoice/bin/python -m pip install -r requirements.txt --prefer-binary --no-build-isolation
.venv-cosyvoice/bin/python runtime/python/fastapi/server.py --port 50000 --model_dir pretrained_models/CosyVoice-300M-Instruct
# 然后回到 Pipi 运行：
cd /Users/sylvan/Documents/Playground/播客
python cli.py run --brief "0509 AI 大事"
```

本机常驻启动建议走 macOS LaunchAgent。当前项目提供了 `scripts/start_cosyvoice_service.sh`，会启动 `~/Library/LaunchAgents/com.pipi.cosyvoice.fastapi.plist` 并等待 `http://127.0.0.1:50000/docs` 就绪。

关键配置在 `config/studio.yaml` 的 `expression.tts.cosyvoice`：可以切 `speaker_by_role`、`instruction_by_purpose`、`mode` 和服务地址。

## 🔬 评论预测 + 埋点（产品差异点）

每条脚本草稿出来后，5 个人格独立模拟评论：
- 技术党 (25%) - 纠错 + 炫技
- 吃瓜党 (30%) - 八卦 + 站队
- 实用党 (20%) - 决策 + 成本
- 怀疑论者 (10%) - 反共识 + 拆台
- 段子手 (15%) - 玩梗 + 二创

→ 埋点工程师根据预测改脚本（amplify/suppress/preempt/plant/rewrite）
→ 收敛 2 轮后给导演

## 💰 成本

每条视频：
- LLM (Claude): 0.5-2 元（含 prompt cache）
- 视频生成：0-5 元（优先本地 + 免费 API 额度，必要时付费）
- 抖音/B站发布：0
- **目标：单条 < 5 元**

## 🔌 已集成的开源项目（参考思想，自己实现）

| 来源 | 我们怎么用 |
|---|---|
| **ViMax** (HKUDS) | Director / Screenwriter / Producer 角色拆分 |
| **Dramatron** (DeepMind) | 编剧的 logline → beats → scenes 层级化 |
| **Vibe Motion** | Code-as-Video 思想（PIL/ffmpeg + 未来 Remotion） |
| **NotebookLM / open-notebook** | 双人/圆桌对话模式参考 |
| **PersonaPlex** (NVIDIA) | Phase 2 双人 full-duplex 真对话 |
| **HappyHorse** (Alibaba) | 主力 AI 视频生成 (T2V/I2V 全球第一) |
| **yt-dlp** | YouTube/B站/X 视频片段抓取 |
| **PySceneDetect** | 镜头切分（待 clip_search 完整版接入）|
| **AutoFlip** | 横转竖（rendering/reframe.py）|
| **faster-whisper / stable-ts / WhisperX** | 字幕词级时间戳、静音边界打磨、强制对齐 |
| **Remotion** | 程式化卡片（Phase 2 嵌入）|
| **social-auto-upload** | 抖音发布 |
| **edge-tts** | 默认配音引擎（免费）|
| **IndexTTS-2 / GPT-SoVITS** | 用户声音克隆（用户提供样本后启用）|

## 🔄 Pipeline 一图看懂

```
brand.yaml ─────────────────────────────────┐
config/studio.yaml ─────────────────────────┤
                                             │
                                             ↓
   ┌──────────┐    ┌──────────┐    ┌──────────────┐
   │ Producer │ ←─ │ user brief│   │  PipiState   │
   └────┬─────┘                    │ (LangGraph)  │
        ↓                          │              │
   Scout ─→ Trend ─→ Researcher ───┤              │
                                    │              │
   ┌─────────────────────────────────┤              │
   │ Screenwriter ←──────────────────┤              │
   │      ↓                          │ ← decisions  │
   │ Audience (5 personas)           │ ← costs      │
   │      ↓                          │ ← errors     │
   │ Hook Engineer  ──→ 收敛 2 轮 ───┤              │
   │      ↓                          │              │
   │ Director (storyboard)           │              │
   │      ↓                          │              │
   │ Voice (single/duo/clone)        │              │
   │      ↓                          │              │
   │ Visual (code/AI/broll/clip)     │              │
   │      ↓                          │              │
   │ Editor (MoviePy/ffmpeg)         │              │
   │      ↓                          │              │
   │ Critic (质检/A/B 选优)          │              │
   │      ↓                          │              │
   │ Publisher (抖音/B站)            │              │
   └─────────────────────────────────┘              │
                                                    ↓
                              data/runs/<run_id>/
                                ├── final.mp4
                                ├── decision_trace.json    (反馈层用)
                                ├── state_<phase>.json     (各阶段快照)
                                ├── voice/*.wav
                                └── visual/*.mp4
```

## 🛣 Roadmap

### Phase 1 (当前)
- [x] 完整骨架 + 11 agents
- [x] 信息源（HN/arXiv/RSS/GitHub/YouTube/Reddit）
- [x] 评论预测 + 埋点系统
- [x] 单人/双人配音（edge-tts）
- [x] code-as-video / B-roll / 反应 / clip-search 视觉
- [x] 字幕 ASS 综艺级 + subtitle_segmenter 字幕导演
- [x] faster-whisper 默认词级时间戳
- [x] BGM 混音 + LUFS 平衡
- [x] 抖音发布占位

### Phase 2
- [ ] Twitter 抓取（twscrape 配置）
- [ ] HappyHorse / Kling / Vidu API 实测接入
- [ ] PersonaPlex 双人 full-duplex
- [ ] IndexTTS-2 / GPT-SoVITS 用户声音克隆
- [x] stable-ts / WhisperX 可选字幕精修后端
- [ ] Remotion 真正接入
- [ ] Next.js Web 前端（agent 推理流可视化 + 时间线编辑器）
- [ ] CLIP 视频片段语义搜索

### Phase 3 (反馈闭环)
- [ ] 抖音指标抓取
- [ ] 预测 vs 实际对比
- [ ] Agent 权重自动调整
- [ ] A/B 测试自动化

## 📜 License

私有项目（未授权）

## 🤝 Credits

灵感来源：ViMax, Dramatron, Vibe Motion, NotebookLM, HappyHorse, PersonaPlex 等开源项目（参考思想，自研实现）。
