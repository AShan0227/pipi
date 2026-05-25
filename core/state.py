"""共享状态 schema - 所有 agent 通过这个传递信息

Design notes:
- PipiState 是整个 pipeline 的 single source of truth
- 每个 agent 读取自己关心的字段，写入自己产出的字段
- decisions/costs/errors 是"追加"语义，其他字段大多是"替换"
- 所有时间戳用 UTC，导出时转本地时区
- 决策链 (Decision) 是反馈层未来的核心，每个关键节点必填
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field


# ============== 基础类型 ==============

def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str = "") -> str:
    return f"{prefix}{uuid4().hex[:12]}"


# ============== 信息源原始数据 ==============

class SourceItem(BaseModel):
    """从信息源抓到的原始内容"""
    item_id: str = Field(default_factory=lambda: new_id("itm_"))
    source: str                                  # hackernews, arxiv, twitter, github...
    source_category: str | None = None           # company_official, research, community...
    url: str
    title: str
    author: str | None = None
    summary: str | None = None
    full_text: str | None = None
    media_urls: list[str] = Field(default_factory=list)
    published_at: datetime | None = None
    fetched_at: datetime = Field(default_factory=utcnow)
    metrics: dict[str, Any] = Field(default_factory=dict)  # score/upvotes/likes/comments
    raw: dict[str, Any] = Field(default_factory=dict)      # 原始 payload


# ============== 选题 ==============

class TopicScore(BaseModel):
    novelty: float = 0.0          # 新鲜度 0-1
    impact: float = 0.0           # 重要性
    controversy: float = 0.0      # 可讨论度
    info_density: float = 0.0     # 信息密度
    fun_potential: float = 0.0    # 趣味潜力
    total: float = 0.0


class Topic(BaseModel):
    """候选/选定选题"""
    topic_id: str = Field(default_factory=lambda: new_id("tpc_"))
    title: str                                   # 一句话题面
    angle: str                                   # 我们的切入点 / 观点
    category: str                                # model_release, drama, funding...
    source_items: list[SourceItem] = Field(default_factory=list)
    score: TopicScore = Field(default_factory=TopicScore)
    why_now: str = ""                            # 为什么今天讲这个
    keywords: list[str] = Field(default_factory=list)


# ============== 研究 ==============

class VideoClip(BaseModel):
    """混剪用的视频片段"""
    clip_id: str = Field(default_factory=lambda: new_id("clip_"))
    source_url: str                              # 原视频 URL
    local_path: str                              # 下载后路径
    start: float                                 # 起点 (秒)
    end: float                                   # 终点
    description: str                             # 内容描述（CLIP 索引）
    embedding_id: str | None = None              # 向量 ID
    aspect: Literal["landscape", "portrait", "square"] = "landscape"


class ResearchPack(BaseModel):
    """资料员产出 - 给编剧的信息包"""
    topic_id: str
    facts: list = Field(default_factory=list)            # str 或 {text, url}
    quotes: list[dict] = Field(default_factory=list)
    numbers: list[dict] = Field(default_factory=list)
    backstory: str = ""
    related_drama: list = Field(default_factory=list)    # str 或 {text, url}
    video_clips: list[VideoClip] = Field(default_factory=list)
    screenshots: list[str] = Field(default_factory=list)
    counter_views: list[str] = Field(default_factory=list)
    # v2 新增：给 director 用的具体素材建议
    screenshot_targets: list[dict] = Field(default_factory=list)   # [{url, purpose}]
    clip_search_queries: list[dict] = Field(default_factory=list)  # [{query, purpose}]
    animation_data: list[dict] = Field(default_factory=list)       # [{chart, data, unit, ...}]


# ============== 素材包 ==============

class MaterialAsset(BaseModel):
    """素材侦察产出 - 已验证或可追踪的文章/截图/开放素材/视频查询"""
    asset_id: str = Field(default_factory=lambda: new_id("mat_"))
    kind: str                                      # article/web_screenshot/open_image/video_query...
    provider: str = ""                             # source/crawl4ai/trafilatura/wikimedia/openverse/yt-dlp...
    source_url: str = ""
    title: str = ""
    description: str = ""
    purpose: str = ""
    local_path: str | None = None
    status: Literal["ready", "candidate", "failed", "skipped"] = "candidate"
    license: str | None = None
    attribution: str | None = None
    mime_type: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class MaterialPack(BaseModel):
    """给后续分镜和视觉模块使用的统一素材包"""
    topic_id: str
    assets: list[MaterialAsset] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


# ============== 脚本 / 分镜 ==============

class Speaker(str, Enum):
    NARRATOR = "narrator"
    OLD_P = "old_p"
    XIAO_PI = "xiao_pi"


class ClaimLineage(BaseModel):
    """A source/material binding for one script claim or beat."""
    claim_id: str = Field(default_factory=lambda: new_id("clm_"))
    segment_id: str = ""
    order: int = 0
    purpose: str = ""
    text: str = ""
    evidence_ids: list[str] = Field(default_factory=list)
    material_ids: list[str] = Field(default_factory=list)
    source_urls: list[str] = Field(default_factory=list)
    source_titles: list[str] = Field(default_factory=list)
    support_level: Literal["source", "ambient", "commentary", "unsupported"] = "unsupported"
    coverage_score: float = 0.0
    notes: str = ""


class Segment(BaseModel):
    """脚本的一段（最小可剪辑单元）"""
    seg_id: str = Field(default_factory=lambda: new_id("seg_"))
    order: int                                   # 在脚本中的顺序
    purpose: str                                 # hook / setup / reveal / punchline / cta...
    text: str                                    # 文案
    speaker: Speaker = Speaker.NARRATOR
    estimated_duration: float = 0.0              # 估算秒数
    # 视觉风格
    visual_style: str = "image_motion"   # 自由字符串，shot 阶段会做 fallback
    # 允许的核心 7 类:
    # code_video / ai_gen / comfy_image / broll / clip_search / screen_capture / reaction
    # / freeze_frame / image_motion (新增 - AI 生图 + Ken Burns)
    # 任何未知值会在 visual engine 层 fallback 到 image_motion
    visual_hint: str = ""                        # 给视觉模块的描述
    # 综艺感
    caption_style: str = "default"               # default/emphasis/inner_os/fullscreen/golden_quote
    sfx: list[str] = Field(default_factory=list)
    intensity: float = 0.5                       # 综艺感强度 0-1
    freeze_at: list[float] = Field(default_factory=list)
    # 三要素打分（编剧自评）
    info_score: float = 0.0
    fun_score: float = 0.0
    opinion_score: float = 0.0
    # 埋点
    hook_type: str | None = None                 # contradiction/curiosity/tribal/correction_bait
    expected_comments: list[str] = Field(default_factory=list)
    # 证据链：source/material -> script segment -> director shot
    evidence_ids: list[str] = Field(default_factory=list)
    material_ids: list[str] = Field(default_factory=list)
    source_urls: list[str] = Field(default_factory=list)
    claim_lineage: ClaimLineage | None = None


class ScriptActionUnit(BaseModel):
    """A phrase/action-level alignment unit inside one script segment.

    Segment remains the production backbone. Action units let the editor bind
    visual material to a short semantic beat such as setup, evidence, counter,
    or takeaway without cutting all video at word-level granularity.
    """
    unit_id: str = Field(default_factory=lambda: new_id("act_"))
    segment_id: str
    order: int
    purpose: str = "explain"                    # hook/setup/evidence/counter/takeaway/action...
    text: str = ""
    keywords: list[str] = Field(default_factory=list)
    preferred_material_types: list[str] = Field(default_factory=list)
    visual_intent: str = ""
    start_ms: int = 0                            # absolute timeline start
    end_ms: int = 0                              # absolute timeline end
    relative_start_ms: int = 0                   # within segment
    relative_end_ms: int = 0                     # within segment
    duration_ms: int = 0
    timing_source: str = "duration_fallback"     # tts_native/forced_alignment/asr_word_timestamps/duration_fallback
    alignment_priority: int = 4                  # lower is better; mirrors timing_source priority
    source: str = "segment_alignment"
    evidence_ids: list[str] = Field(default_factory=list)
    material_ids: list[str] = Field(default_factory=list)
    source_urls: list[str] = Field(default_factory=list)


class Script(BaseModel):
    """完整脚本"""
    script_id: str = Field(default_factory=lambda: new_id("scr_"))
    topic_id: str
    title: str                                   # 视频标题（抖音用）
    hook: str                                    # 3 秒钩子文案
    segments: list[Segment]
    outro: str                                   # 结尾 CTA
    estimated_duration: float = 0.0
    dialogue_mode: Literal["single", "duo", "roundtable"] = "single"
    version: int = 1                             # 同稿多版本
    notes: str = ""                              # 编剧 commentary


class ConversationTurn(BaseModel):
    """Program-level turn structure for duo narration."""
    turn_id: str
    order: int
    speaker: Speaker
    intent: str                                  # hook_question / evidence / challenge...
    stance: str = ""                             # host stance in this beat
    text_goal: str = ""                          # 这一 turn 要完成的口播目标
    evidence_ids: list[str] = Field(default_factory=list)
    material_ids: list[str] = Field(default_factory=list)
    emotion: str = ""
    target_seconds: float = 0.0
    handoff_to: Speaker | None = None


# ============== 评论预测 / 埋点 ==============

class CommentPrediction(BaseModel):
    """观众预测师产出"""
    persona_id: str
    segment_id: str | None = None                # 触发的段落（None = 整体感受）
    comment_text: str
    sentiment: Literal["positive", "negative", "neutral", "controversial"] = "neutral"
    likelihood: float = 0.5                      # 0-1 这种评论出现概率
    discussion_potential: float = 0.5            # 引发讨论的潜力


class HookEdit(BaseModel):
    """埋点工程师产出 - 一次脚本修改"""
    segment_id: str
    action: Literal["amplify", "suppress", "preempt", "plant", "rewrite"]
    rationale: str
    before: str
    after: str
    target_personas: list[str] = Field(default_factory=list)


# ============== 分镜 / Storyboard ==============

class Shot(BaseModel):
    """单个镜头"""
    shot_id: str = Field(default_factory=lambda: new_id("shot_"))
    segment_id: str                              # 属于哪个 segment
    order: int
    duration: float
    visual_engine: str                           # code_video/ai_gen/comfy_image/broll/clip_search...
    visual_prompt: str = ""                      # 给生成器的描述
    action_unit_id: str | None = None            # 脚本级 phrase/action unit（不是素材内部 scene/action unit）
    motion_prompt_plan: dict[str, Any] = Field(default_factory=dict)  # 动效提示词规划：从口播/素材/节奏点扩写出的高级动效 JSON
    motion_spec: dict[str, Any] = Field(default_factory=dict)  # 动效导演输出：给 Remotion/Revideo/Motion Canvas/FFmpeg 的结构化规格
    asset_path: str | None = None                # 渲染后的素材路径
    asset_status: str = "pending"
    # 场景锚点（新增 - director v4）
    scene_anchor_id: str | None = None           # 来自 visual_treatment.scenes
    scene_position: str | None = None            # establish/continue/climax/exit/insert
    # 综艺装饰
    caption_overlay: str | None = None
    sfx_overlay: list[str] = Field(default_factory=list)
    transition_in: str | None = None
    transition_out: str | None = None


class Storyboard(BaseModel):
    """导演产出 - 完整分镜"""
    storyboard_id: str = Field(default_factory=lambda: new_id("sb_"))
    script_id: str
    aspect: Literal["portrait", "landscape", "square"] = "portrait"
    resolution: tuple[int, int] = (1080, 1920)
    fps: int = 30
    shots: list[Shot]
    bgm_track: str | None = None                 # BGM 文件
    bgm_beat_map: list[float] = Field(default_factory=list)  # BGM 节拍点


# ============== 音频 / 视觉 资产 ==============

class VoiceClip(BaseModel):
    """配音资产"""
    voice_id: str = Field(default_factory=lambda: new_id("vc_"))
    segment_id: str
    speaker: Speaker
    text: str                                    # 兼容旧字段：默认等同 display_text
    display_text: str = ""                       # 字幕/画面显示文本
    subtitle_text: str = ""                      # 实际字幕文本：和 TTS 读法保持同一口播契约
    tts_text: str = ""                           # 实际送入 TTS 的文本，供对齐和排错
    tts_language: str = "zh"                     # zh/en/mixed
    tts_voice: str = ""
    audio_path: str
    duration: float
    word_timestamps: list[dict] = Field(default_factory=list)
    word_timestamp_source: str = ""              # tts_native/forced_alignment/asr_word_timestamps/duration_fallback
    alignment_backend: str = ""                  # edge_boundary/whisperx/stable_ts/faster_whisper/funasr...


# ============== 渲染输出 ==============

class RenderOutput(BaseModel):
    output_id: str = Field(default_factory=lambda: new_id("out_"))
    video_path: str
    clean_video_path: str | None = None          # 无字幕版本，字幕/视频分离调试用
    audio_path: str | None = None                # 最终混音音轨
    segment_contract_path: str | None = None
    duration: float
    resolution: tuple[int, int]
    aspect: str
    file_size_bytes: int = 0
    has_subtitles: bool = False
    subtitle_path: str | None = None
    cover_image_path: str | None = None


# ============== 发布 ==============

class PublishRecord(BaseModel):
    record_id: str = Field(default_factory=lambda: new_id("pub_"))
    platform: str                                # douyin/bilibili/xiaohongshu
    status: Literal["scheduled", "uploading", "published", "failed", "draft"] = "draft"
    platform_video_id: str | None = None
    platform_url: str | None = None
    scheduled_at: datetime | None = None
    published_at: datetime | None = None
    error: str | None = None


# ============== 决策追溯（反馈层基础）==============

class Decision(BaseModel):
    """每个 agent 关键决策都打点 - 后期反馈层用这些训练 agent 权重"""
    decision_id: str = Field(default_factory=lambda: new_id("dec_"))
    agent: str                                   # producer/screenwriter/director...
    timestamp: datetime = Field(default_factory=utcnow)
    decision_type: str                           # select_topic/script_version/visual_engine...
    inputs: dict[str, Any] = Field(default_factory=dict)
    chosen: Any = None                           # 实际选择
    alternatives: list[Any] = Field(default_factory=list)
    rationale: str = ""
    confidence: float = 0.5                      # 0-1


class CostEntry(BaseModel):
    """单次计费事件"""
    cost_id: str = Field(default_factory=lambda: new_id("cost_"))
    timestamp: datetime = Field(default_factory=utcnow)
    provider: str                                # claude/happyhorse/kling...
    operation: str                               # llm/video_gen/tts/image
    input_tokens: int = 0
    output_tokens: int = 0
    units: float = 0.0                           # seconds for video, images, etc.
    yuan: float = 0.0                            # 折合人民币
    note: str = ""


class ErrorEntry(BaseModel):
    error_id: str = Field(default_factory=lambda: new_id("err_"))
    timestamp: datetime = Field(default_factory=utcnow)
    agent: str
    severity: Literal["warning", "error", "fatal"] = "error"
    message: str
    traceback: str | None = None


# ============== 主状态 ==============

class PipiState(BaseModel):
    """完整 run state - LangGraph 节点之间共享这个"""
    model_config = {"arbitrary_types_allowed": True}

    # 元信息
    run_id: str = Field(default_factory=lambda: new_id("run_"))
    started_at: datetime = Field(default_factory=utcnow)

    # 配置（不可变）
    config: dict[str, Any] = Field(default_factory=dict)
    brand: dict[str, Any] = Field(default_factory=dict)

    # 用户输入（自治时为空）
    user_brief: str | None = None
    target_platforms: list[str] = Field(default_factory=lambda: ["douyin"])
    target_aspect: Literal["portrait", "landscape"] = "portrait"
    target_length_seconds: int = 180
    content_language: Literal["auto", "zh", "en", "mixed"] = "auto"
    dialogue_mode: Literal["single", "duo", "roundtable"] = "single"
    dialogue_mode_locked: bool = False            # 用户显式指定时，总编/改稿不能洗回 single

    # 各阶段产物
    raw_items: list[SourceItem] = Field(default_factory=list)
    candidate_topics: list[Topic] = Field(default_factory=list)
    selected_topic: Topic | None = None
    research_pack: ResearchPack | None = None
    material_pack: MaterialPack | None = None
    script_plan: dict[str, Any] | None = None
    story_package: dict[str, Any] | None = None
    conversation_plan: list[ConversationTurn] = Field(default_factory=list)
    script_candidates: list[dict[str, Any]] = Field(default_factory=list)
    draft_script: Script | None = None
    script_editor_report: dict[str, Any] = Field(default_factory=dict)
    audience_predictions: list[CommentPrediction] = Field(default_factory=list)
    hook_edits: list[HookEdit] = Field(default_factory=list)
    final_script: Script | None = None
    action_units: list[ScriptActionUnit] = Field(default_factory=list)
    segment_contracts: list[dict[str, Any]] = Field(default_factory=list)
    storyboard: Storyboard | None = None
    voice_clips: list[VoiceClip] = Field(default_factory=list)
    render_output: RenderOutput | None = None
    publish_records: list[PublishRecord] = Field(default_factory=list)

    # Telemetry（追加语义）
    decisions: list[Decision] = Field(default_factory=list)
    costs: list[CostEntry] = Field(default_factory=list)
    errors: list[ErrorEntry] = Field(default_factory=list)

    # 当前阶段
    current_phase: str = "init"
    phase_history: list[dict] = Field(default_factory=list)

    # 暂停 / Checkpoint
    paused_at: str | None = None                 # 节点名
    pending_human_input: dict | None = None
    human_inputs: list[dict] = Field(default_factory=list)

    # ===== 工具方法 =====

    def add_decision(self, **kwargs) -> Decision:
        d = Decision(**kwargs)
        self.decisions.append(d)
        return d

    def add_cost(self, **kwargs) -> CostEntry:
        c = CostEntry(**kwargs)
        self.costs.append(c)
        return c

    def add_error(self, **kwargs) -> ErrorEntry:
        e = ErrorEntry(**kwargs)
        self.errors.append(e)
        return e

    def total_yuan_spent(self) -> float:
        return sum(c.yuan for c in self.costs)

    def transition(self, phase: str) -> None:
        self.phase_history.append({"phase": self.current_phase, "ts": utcnow().isoformat()})
        self.current_phase = phase

    def to_run_dir(self, base: Path) -> Path:
        """每个 run 的目录"""
        d = base / "runs" / self.run_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    def save_snapshot(self, base: Path) -> Path:
        """落地一份 JSON 快照"""
        d = self.to_run_dir(base)
        snap = d / f"state_{self.current_phase}.json"
        snap.write_text(self.model_dump_json(indent=2), encoding="utf-8")
        return snap
