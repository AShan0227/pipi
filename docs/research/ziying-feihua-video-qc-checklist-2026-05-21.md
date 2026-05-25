# 字影飞花视频出片 QC 清单

> 目标：以后每次生成「字影飞花」样片，不再靠肉眼临时发现“没 BGM、机械配音、文字重叠、黑屏、音量太小、素材不合规”等问题，而是先过一遍机器 QC，再做少量人工/视觉复核。

## 是否已有类似机制

有，而且很成熟。

- 专业媒体行业叫 QC / AQC / Hybrid QC。Telestream Vidchecker、Interra BATON 这类工具会检查容器、编码、帧率、黑屏、冻结帧、字幕、响度、静音、峰值、闪烁风险等。
- Netflix 开源了 VMAF，用于感知视频质量评估；Netflix Photon 用于 IMF 交付包验证。
- 广播和流媒体有响度规范，例如 EBU R128 使用平均节目响度、响度范围和最大真峰值等指标。
- 平台也有自己的交付规格。YouTube 推荐 MP4、H.264、AAC/Opus、48 kHz 音频、逐行扫描、BT.709 等；TikTok 广告规格给出 9:16/16:9/1:1、分辨率、大小和 safe zone 要求。

这些工具能解决“技术正常”，但不能完整解决「诗词和画面是否贴、是否有电影感、是否侵犯版权、BGM 是否符合情绪」这类创意/合规问题。所以我们采用混合机制：机器先挡明显错误，人工或视觉模型再看审美与权利链。

## 影视作品的正常基本元素

影视作品通常可拆成这些基本元素：

1. 叙事/主题：作品讲什么，观众是否能看懂情绪与意义。
2. 画面/摄影：构图、景别、镜头运动、焦点、光线、色彩是否稳定。
3. 场面调度：画面中人物、空间、道具、服装、光影是否共同服务主题。
4. 剪辑：镜头连接、节奏、时空连续性、转场是否自然。
5. 声音：原声、对白、音效、BGM、静音是否有层次，是否同步。
6. 字幕/文字：字体、位置、对比度、显示时长、平台安全区、是否遮挡主体。
7. 技术交付：容器、编码、分辨率、帧率、码率、音轨、色彩空间、可播放性。
8. 平台适配：横屏/竖屏、safe zone、文件大小、时长、封面/标题露出。
9. 版权/合规：素材来源、授权范围、肖像/商标、音乐授权、是否可商用。

## 字影飞花的检查项

机器 QC：

- 文件可播放：`mp4/mov`，视频流和音频流都存在。
- 分辨率/画幅：至少 960x540；支持 16:9、9:16、1:1。
- 时长：默认 8-180 秒。
- 画面异常：黑屏累计不超过 1.2 秒，单段黑屏不超过 0.8 秒；冻结画面不超过阈值。
- 音频异常：最终音量不能太小；峰值不能接近爆音；静音不能过长。
- BGM：必须存在，且 BGM 文件自身不能太小。
- 配音：默认不应出现机械 `say` 配音，除非明确开启。
- 字幕：ASS 文件存在；单条字数、显示时长、间隔在可读范围内。
- 商用：默认本地测试不检查素材授权 manifest；只有开启商用模式才强制要求。

人工/视觉模型 QC：

- 诗句和画面是否匹配，不是随机素材堆叠。
- 文字是否压住人物脸、主体动作、平台 UI 或原素材烙印字幕。
- BGM、原声、诗词文字的情绪是否一致。
- 镜头节奏是否像影视混剪，是否有起承转合。
- 素材是否看起来低清、过曝、压缩脏、logo 水印明显。
- 是否有明星/品牌/影视版权/未成年人/隐私空间等商用风险。

## 项目落地

- 配置：`config/ziying_feihua_qc.yaml`
- 脚本：`scripts/ziying_feihua_qc.py`
- 报告：每个 run 目录生成 `qc_report.json` 和 `qc_report.md`
- 集成：`scripts/poetry_montage_local_test.py` 生成成片后默认自动调用 QC，输出 JSON 会带 `qc_status`、`qc_report_json`、`qc_report_md` 和 `qc_issue_count`。

示例：

```bash
.venv/bin/python scripts/ziying_feihua_qc.py data/poetry_montage/runs/local_花_20260521_152543/poetry_montage_花.mp4
```

商用模式：

```bash
.venv/bin/python scripts/ziying_feihua_qc.py path/to/final.mp4 --commercial
```

本地测试模式下，先不因为素材授权 manifest 缺失报错或报警；商用模式下，没有素材授权 manifest 就会失败。

生成时默认自动 QC：

```bash
.venv/bin/python scripts/poetry_montage_local_test.py --word 花 --seconds 24 --source data/poetry_montage/captures/douyin_92s_source.mp4
```

生成时按商用标准卡住：

```bash
.venv/bin/python scripts/poetry_montage_local_test.py --word 花 --commercial-qc
```

临时跳过 QC：

```bash
.venv/bin/python scripts/poetry_montage_local_test.py --word 花 --skip-qc
```

## 参考来源

- Yale National Initiative, formal elements of film: https://teachers.yale.edu/curriculum/units/2015/4/1/6
- Britannica, expressive elements of motion pictures: https://www.britannica.com/art/film/Expressive-elements-of-motion-pictures
- YouTube recommended upload encoding settings: https://support.google.com/youtube/answer/1722171
- TikTok Auction In-Feed Ads specifications: https://ads.tiktok.com/help/article/tiktok-auction-in-feed-ads
- EBU R128 loudness recommendation: https://tech.ebu.ch/fr/publications/r128
- Telestream Vidchecker technical specifications: https://primary.telestream.net/vidchecker/specs.htm
- Interra Systems file-based QC overview: https://www.interrasystems.com/file-based-qc-solutions.php
- Netflix VMAF: https://github.com/Netflix/vmaf
- Netflix Photon: https://github.com/Netflix/photon
