# 影视解说 P0 开源方案接入记录

日期：2026-05-25

## 1. 爆点开场完整性

参考方案：
- PySceneDetect: https://www.scenedetect.com/docs/latest/
- WhisperX: https://github.com/SubstrateLabs/whisperx
- pyannote.audio: https://github.com/pyannote/pyannote-audio
- OpenAI Evals: https://github.com/openai/evals

接入思路：
- 用字幕 cue / ASR word timestamp / VAD 的思想做“完整话语保护”。
- 爆点不再只按分数选择，候选必须标出是否 `complete_dialogue_beat`。
- 如果下一句明显是续句，且仍在可接受上限内，自动扩展 hook 时间窗。
- 如果扩展后会超出上限，候选保留但打 `mid_speech_cut_risk`，QC 视为错误。

本地落点：
- `agents/film_teaser_hook.py`
- `agents/film_auto_clip_selector.py`
- `config/film_explainer.yaml`

## 2. 稿子句子到电影片段强绑定

参考方案：
- CLIP: https://github.com/openai/CLIP
- ImageBind: https://github.com/facebookresearch/ImageBind
- CLIP4Clip: https://arxiv.org/abs/2104.08860

接入思路：
- 先不强制安装重型模型，把接口抽成可解释的多通道评分。
- 每个候选片段拆成字幕、剧情语义、动作、情绪、人物、视觉、质量、运动八类分数。
- 后续若开启 CLIP / ImageBind embedding，可直接把视觉通道替换成向量相似度。

本地落点：
- `agents/film_auto_clip_selector.py`
- `core/film_schema.py`
- `config/film_explainer.yaml`

## 3. 去重与节奏校验

参考方案：
- FFmpeg filters: https://ffmpeg.org/ffmpeg-filters.html
- PySceneDetect API: https://www.scenedetect.com/api/
- librosa beat tracking: https://librosa.org/doc/latest/generated/librosa.beat.beat_track.html

接入思路：
- 现阶段先在选段层做时间窗、同源场景、视觉签名和连续时长检查。
- 每个 binding 持久化 `rhythm_notes`。
- 报告输出 `rhythm_timeline_issues`，后续再接 FFmpeg `freezedetect` / `blackdetect` / `silencedetect` 做成片级 QC。

本地落点：
- `agents/film_auto_clip_selector.py`
- `agents/film_qc_report.py`

## 4. 字幕安全区与三轨 ducking

参考方案：
- FFmpeg sidechaincompress / loudnorm / subtitles: https://ffmpeg.org/ffmpeg-filters.html
- Aegisub ASS tags: https://aeg-dev.github.io/AegiSite/docs/3.0/ASS_Tags/
- Netflix Timed Text Style Guide: https://partnerhelp.netflixstudios.com/hc/en-us/articles/115000239632-Timed-Text-Style-Guide-Product-Supplemental-Marketing-Assets

接入思路：
- 影视解说 profile 默认把解说字幕放底部黑边/遮罩安全区。
- 保留 PIPI 原来的字幕导演和断句能力，不另做简陋字幕。
- 最终混音采用 voiceover 触发 BGM/原声 sidechain ducking，失败时回退静态降音。

本地落点：
- `rendering/subtitle.py`
- `rendering/timeline.py`
- `audio/mixer.py`
- `config/film_explainer.yaml`
