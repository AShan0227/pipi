"""Pipi CLI 入口

用法：
  pipi run                              # 跑一次自治流程
  pipi run --brief "今天讲 HappyHorse"
  pipi run --aspect portrait --duo
  pipi sources                          # 列出已启用的信息源
  pipi scout                            # 仅抓取，不跑后续
  pipi serve                            # 起 FastAPI 服务
  pipi config show                      # 看 brand.yaml
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from core.env import load_env
from core.pipeline_profile import available_profiles, profile_summary
from core.studio import Studio
from telemetry import configure as configure_log
from telemetry.cost_tracker import summarize_costs

load_env()

app = typer.Typer(help="Pipi - AI 圈最懂八卦的技术宅 (内容工作室)", no_args_is_help=True)
weekly_app = typer.Typer(help="项目周报：每日记录、周五汇总")
console = Console()
WEEKLY_DEFAULT_LEDGER = Path("data/weekly_status/daily_records.jsonl")
WEEKLY_DEFAULT_REPORT_DIR = Path("data/weekly_status/reports")

try:
    import uvicorn
except ImportError:  # pragma: no cover - depends on optional web extra
    uvicorn = None


def _configure_run_timeouts(*, quick: bool, llm_timeout: int | None) -> dict[str, str]:
    """Set sensible LLM timeouts for formal runs vs quick stress tests."""
    if llm_timeout is not None:
        timeout = max(3, int(llm_timeout))
        profile = "custom"
        codex_timeout = max(
            timeout,
            int(os.getenv("PIPI_MIN_CODEX_CLI_TIMEOUT_SECONDS", "180")),
        )
    elif quick:
        timeout = int(os.getenv("PIPI_QUICK_LLM_TIMEOUT_SECONDS", "8"))
        profile = "quick"
        codex_timeout = int(os.getenv("PIPI_QUICK_CODEX_CLI_TIMEOUT_SECONDS", str(timeout)))
        codex_reasoning = os.getenv("PIPI_QUICK_CODEX_REASONING_EFFORT", "none")
    else:
        timeout = int(os.getenv("PIPI_FORMAL_LLM_TIMEOUT_SECONDS", "60"))
        profile = "formal"
        codex_timeout = int(os.getenv("PIPI_FORMAL_CODEX_CLI_TIMEOUT_SECONDS", "300"))
        codex_reasoning = os.getenv("PIPI_FORMAL_CODEX_REASONING_EFFORT", "medium")
    if llm_timeout is not None:
        codex_reasoning = os.getenv("PIPI_CUSTOM_CODEX_REASONING_EFFORT", "medium")

    os.environ["PIPI_OPENAI_TIMEOUT_SECONDS"] = str(timeout)
    os.environ["PIPI_CODEX_CLI_TIMEOUT_SECONDS"] = str(codex_timeout)
    os.environ.setdefault("PIPI_CODEX_REASONING_EFFORT", codex_reasoning)
    os.environ.setdefault("PIPI_LLM_ROUTE_COOLDOWN_SECONDS", "600")
    os.environ.setdefault("PIPI_OPENAI_MAX_ATTEMPTS", "1")
    if quick:
        os.environ["PIPI_AUDIENCE_TIMEOUT_SECONDS"] = os.getenv("PIPI_QUICK_AUDIENCE_TIMEOUT_SECONDS", "20")
    else:
        os.environ.setdefault("PIPI_AUDIENCE_TIMEOUT_SECONDS", "45")
    return {
        "profile": profile,
        "llm_timeout": os.environ["PIPI_OPENAI_TIMEOUT_SECONDS"],
        "codex_cli_timeout": os.environ["PIPI_CODEX_CLI_TIMEOUT_SECONDS"],
        "codex_reasoning": os.environ["PIPI_CODEX_REASONING_EFFORT"],
        "audience_timeout": os.environ["PIPI_AUDIENCE_TIMEOUT_SECONDS"],
    }


@app.command(name="run")
def run_cmd(
    brief: str = typer.Option(None, "--brief", "-b", help="今日 brief"),
    aspect: str = typer.Option(None, "--aspect", "-a", help="portrait | landscape"),
    length: int = typer.Option(None, "--length", "-l", help="目标时长 (秒)"),
    language: str = typer.Option("auto", "--language", help="口播/字幕语言: auto | zh | en | mixed"),
    duo: bool = typer.Option(False, "--duo", help="双人对话模式"),
    publish: bool = typer.Option(False, "--publish", help="自动发布到平台"),
    quick: bool = typer.Option(False, "--quick", help="快速压测模式：LLM 短超时，优先跑完整链路"),
    llm_timeout: int = typer.Option(None, "--llm-timeout", help="覆盖 LLM 超时秒数；正式跑片建议 45-60"),
    no_fallback_mode: bool = typer.Option(False, "--no-fallback-mode", help="正式排错模式：禁用 LLM/配音/视觉保底兜底"),
    profile: str = typer.Option(None, "--profile", help="运行档位: production_core | refine | experimental | custom"),
):
    """跑一次完整 pipeline 出一条视频"""
    configure_log()
    timeout_profile = _configure_run_timeouts(quick=quick, llm_timeout=llm_timeout)
    studio = Studio()
    if profile:
        studio.set_profile(profile)

    if publish:
        studio.studio_cfg["publishing"]["auto_publish"] = True
    if no_fallback_mode:
        studio.studio_cfg.setdefault("pipeline", {})["no_fallback_mode"] = True
        studio.studio_cfg.setdefault("material_gate", {})["block_on_fail"] = True

    state = studio.make_state(
        user_brief=brief,
        aspect=aspect,
        length=length,
        content_language=language,
        dialogue_mode="duo" if duo else None,
    )
    console.print(f"[cyan]🎬 启动 run: {state.run_id}[/cyan]")
    console.print(f"   brief: {state.user_brief or '(自治)'}")
    console.print(f"   format: {state.target_aspect} / {state.target_length_seconds}s")
    console.print(f"   language: {state.content_language}")
    console.print(f"   mode: {state.dialogue_mode}")
    console.print(
        f"   llm: {timeout_profile['profile']} / "
        f"timeout={timeout_profile['llm_timeout']}s / "
        f"codex={timeout_profile['codex_cli_timeout']}s / "
        f"codex_reasoning={timeout_profile['codex_reasoning']} / "
        f"audience={timeout_profile['audience_timeout']}s"
    )
    summary = profile_summary(studio.studio_cfg)
    console.print(
        f"   pipeline: {summary['profile']} / "
        f"nodes={summary['node_count']} / "
        f"clip={'on' if summary['clip_embedding_enabled'] else 'off'} / "
        f"chroma={'on' if summary['chroma_enabled'] else 'off'} / "
        f"motion={summary['motion_provider'] or 'default'}"
    )

    result = studio.run(state)

    # 打印结果
    console.print(f"\n[green]✓ 完成。 phase={result.current_phase}[/green]")
    if result.render_output:
        console.print(f"  📹 视频: {result.render_output.video_path}")
        console.print(f"  ⏱  时长: {result.render_output.duration:.1f}s")
        console.print(f"  📐 分辨率: {result.render_output.resolution}")
    costs = summarize_costs(result)
    console.print(f"  💰 总花费: ¥{costs['total_yuan']}")
    if result.errors:
        console.print(f"  [yellow]⚠ {len(result.errors)} 个错误[/yellow]")
        for e in result.errors[:5]:
            console.print(f"    - [{e.severity}] {e.agent}: {e.message[:120]}")


@app.command(name="film")
def film_cmd(
    video: Path = typer.Option(..., "--video", help="合法本地影视文件路径"),
    subtitle: Path | None = typer.Option(None, "--subtitle", help="可选本地字幕文件 .srt/.vtt/.ass"),
    topic: str = typer.Option("", "--topic", help="解说主题/标题"),
    style: str = typer.Option("剧情解说", "--style", help="剧情解说 | 悬疑解说 | 深度解说 | 爽感解说"),
    length: int = typer.Option(60, "--length", "-l", help="目标成片秒数"),
    aspect: str = typer.Option("portrait", "--aspect", "-a", help="portrait | landscape"),
    spoiler: str = typer.Option("full", "--spoiler", help="none | partial | full"),
    rights: str = typer.Option("personal_review", "--rights", help="personal_review | authorized | licensed | public_domain"),
    no_render: bool = typer.Option(False, "--no-render", help="只跑索引、稿子、片段绑定和版权清单"),
):
    """跑影视解说 profile：本地片源 -> 剧情 beat -> 解说稿 -> 时间码绑定 -> 成片"""
    configure_log()
    from core.film_runner import run_film_explainer

    console.print("[cyan]🎞 启动 film_explainer profile[/cyan]")
    console.print(f"   video: {video}")
    console.print(f"   subtitle: {subtitle or '(none)'}")
    console.print(f"   topic: {topic or '(auto)'}")
    console.print(f"   style: {style} / rights={rights} / render={'off' if no_render else 'on'}")
    result = run_film_explainer(
        video=video,
        subtitle=subtitle,
        topic=topic,
        style=style,
        length=length,
        aspect=aspect,
        spoiler=spoiler,
        rights=rights,
        render=not no_render,
    )
    run_dir = Path(result.config.get("data_dir", "./data")) / "runs" / result.run_id
    console.print(f"\n[green]✓ film_explainer 完成。 phase={result.current_phase}[/green]")
    console.print(f"  📁 目录: {run_dir}")
    if result.final_script:
        console.print(f"  📝 稿子: {run_dir / 'script.md'}")
    if result.story_package:
        for label, key in [
            ("索引", "film_index_path"),
            ("剧情 beat", "film_beats_path"),
            ("片段绑定", "film_clip_bindings_path"),
            ("版权清单", "film_rights_manifest_path"),
        ]:
            if result.story_package.get(key):
                console.print(f"  {label}: {result.story_package[key]}")
    if result.render_output:
        console.print(f"  📹 视频: {result.render_output.video_path}")
        console.print(f"  ⏱  时长: {result.render_output.duration:.1f}s")
    if result.errors:
        console.print(f"  [yellow]⚠ {len(result.errors)} 个提示/错误[/yellow]")
        for e in result.errors[:8]:
            console.print(f"    - [{e.severity}] {e.agent}: {e.message[:160]}")


@app.command()
def sources():
    """列出当前启用的信息源"""
    studio = Studio()
    src_cfg = studio.studio_cfg.get("sources", {})
    table = Table(title="Pipi 信息源")
    table.add_column("Name")
    table.add_column("Enabled")
    table.add_column("Note")
    for name, cfg in src_cfg.items():
        en = "✓" if cfg.get("enabled") else "✗"
        note = ", ".join(f"{k}={v}" for k, v in cfg.items() if k != "enabled")
        table.add_row(name, en, note)
    console.print(table)


@app.command()
def scout(limit: int = 30):
    """只跑 scout，看抓到啥"""
    configure_log()
    from core.state import PipiState
    from agents.scout import run as scout_run

    studio = Studio()
    state = studio.make_state()
    state = scout_run(state)

    table = Table(title=f"Scout 抓到 {len(state.raw_items)} 条")
    table.add_column("Source")
    table.add_column("Title")
    table.add_column("URL")
    for it in state.raw_items[:limit]:
        table.add_row(it.source, (it.title or "")[:60], it.url[:60])
    console.print(table)


@app.command()
def serve(host: str = "0.0.0.0", port: int = 8000, reload: bool = False):
    """启动 API 服务"""
    configure_log()
    if uvicorn is None:
        console.print("[red]缺少 uvicorn，无法启动 API 服务。安装 web 依赖后再试。[/red]")
        raise typer.Exit(1)
    uvicorn.run("ui.api.studio:app", host=host, port=port, reload=reload)


@app.command(name="config")
def show_config(what: str = "brand"):
    """显示当前配置 (brand | studio | personas)"""
    studio = Studio()
    if what == "brand":
        console.print_json(json.dumps(studio.brand_cfg, ensure_ascii=False))
    elif what == "studio":
        console.print_json(json.dumps(studio.studio_cfg, ensure_ascii=False))
    elif what == "personas":
        import yaml
        p = Path("./config/personas.yaml")
        console.print_json(json.dumps(yaml.safe_load(p.read_text()), ensure_ascii=False))
    else:
        console.print(f"Unknown: {what}")


@app.command()
def doctor(
    deep: bool = typer.Option(True, "--deep/--quick", help="是否真实请求网络、Claude 和 TTS"),
):
    """检查环境：网络、LLM、TTS、工具链、关键配置"""
    import shutil
    import socket
    import subprocess
    import sys
    import tempfile
    import urllib.request

    def ok(text: str) -> str:
        return f"[green]✓[/] {text}"

    def warn(text: str) -> str:
        return f"[yellow]⚠[/] {text}"

    def fail(text: str) -> str:
        return f"[red]✗[/] {text}"

    checks = [
        ("Python", shutil.which("python3") or shutil.which("python")),
        ("ffmpeg", shutil.which("ffmpeg")),
        ("yt-dlp", shutil.which("yt-dlp")),
        ("Node", shutil.which("node")),
        ("claude (CLI)", shutil.which("claude")),
    ]
    env_keys = [
        "PIPI_LLM_BACKEND", "PIPI_LLM_PRIORITY", "PIPI_LLM_BACKENDS",
        "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "PIPI_OPENAI_API_KEY",
        "OPENAI_BASE_URL", "OPENAI_MODEL", "PIPI_OPENAI_MODEL",
        "PIPI_FORMAL_LLM_TIMEOUT_SECONDS", "PIPI_QUICK_LLM_TIMEOUT_SECONDS",
        "PIPI_OPENAI_TIMEOUT_SECONDS", "PIPI_OPENAI_MAX_ATTEMPTS",
        "DEEPSEEK_API_KEY", "PIPI_DEEPSEEK_API_KEY", "DEEPSEEK_MODEL", "PIPI_DEEPSEEK_MODEL",
        "QWEN_API_KEY", "DASHSCOPE_API_KEY", "QWEN_MODEL",
        "KIMI_API_KEY", "MOONSHOT_API_KEY", "KIMI_MODEL",
        "PEXELS_API_KEY",
        "HAPPYHORSE_API_KEY", "KLING_API_KEY", "SEEDANCE_API_KEY", "ARK_API_KEY",
        "DREAMINA_ENABLE", "DREAMINA_CLI_PATH", "DREAMINA_MODEL_VERSION",
        "PIPI_DEFAULT_VIDEO_GEN", "REDDIT_CLIENT_ID",
        "PIPI_TITLE_FONT", "PIPI_CAPTION_FONT", "PIPI_WHISPER",
        "PIPI_CLI_TIMEOUT_SECONDS", "PIPI_CLI_MAX_ATTEMPTS",
        "PIPI_AUDIENCE_TIMEOUT_SECONDS", "PIPI_QUICK_AUDIENCE_TIMEOUT_SECONDS",
    ]
    table = Table(title="Pipi Doctor")
    table.add_column("Check"); table.add_column("Status")
    for name, val in checks:
        table.add_row(name, ok(val) if val else fail("未找到"))
    for k in env_keys:
        v = os.getenv(k)
        if v and ("KEY" in k or "TOKEN" in k or "SECRET" in k):
            display = "<set>"
        else:
            display = v or ""
        table.add_row(f"env: {k}", ok(display[:60]) if v else warn("未设置"))

    proxy = os.getenv("HTTPS_PROXY") or os.getenv("HTTP_PROXY") or os.getenv("ALL_PROXY")
    table.add_row("proxy", ok(proxy) if proxy else warn("未设置，若本机需代理请导出 HTTP_PROXY/HTTPS_PROXY"))

    try:
        studio = Studio()
        summary = profile_summary(studio.studio_cfg)
        table.add_row(
            "pipeline profile",
            ok(
                f"{summary['profile']} / clip={'on' if summary['clip_embedding_enabled'] else 'off'} / "
                f"chroma={'on' if summary['chroma_enabled'] else 'off'} / motion={summary['motion_provider']}"
            ),
        )
        table.add_row("available profiles", ok(", ".join(available_profiles() + ["custom"])))
    except Exception as e:
        table.add_row("pipeline profile", fail(str(e)[:180]))

    try:
        from apis.llm import describe_llm_routes
        route_text = ", ".join(
            f"{r['name']}:{'on' if r['configured'] else 'skip'}"
            for r in describe_llm_routes("fast")
        )
        table.add_row("LLM routes", ok(route_text) if route_text else warn("未配置"))
    except Exception as e:
        table.add_row("LLM routes", fail(str(e)[:180]))

    if deep:
        for host in ["news.ycombinator.com", "arxiv.org", "speech.platform.bing.com", "api.anthropic.com"]:
            try:
                ip = socket.gethostbyname(host)
                table.add_row(f"DNS: {host}", ok(ip))
            except Exception as e:
                table.add_row(f"DNS: {host}", fail(str(e)))
        try:
            with urllib.request.urlopen("https://news.ycombinator.com", timeout=10) as resp:
                table.add_row("HTTP: Hacker News", ok(f"status={resp.status}"))
        except Exception as e:
            table.add_row("HTTP: Hacker News", fail(str(e)))

        claude_bin = shutil.which("claude")
        if claude_bin:
            try:
                proc = subprocess.run(
                    [claude_bin, "-p", '只输出 JSON：{"ok":true}', "--output-format", "json", "--model", "haiku"],
                    capture_output=True,
                    text=True,
                    timeout=int(os.getenv("PIPI_DOCTOR_CLAUDE_TIMEOUT", "30")),
                )
                raw = (proc.stdout or proc.stderr or "").strip()
                if raw:
                    try:
                        payload = json.loads(raw)
                        if payload.get("is_error"):
                            status = payload.get("api_error_status")
                            err = str(payload.get("result", ""))[:160]
                            label = f"{status}: {err}" if status else err
                            table.add_row("Claude CLI auth", fail(label))
                        else:
                            table.add_row("Claude CLI auth", ok(f"model={payload.get('model', 'ok')}"))
                    except Exception:
                        if proc.returncode == 0:
                            table.add_row("Claude CLI auth", warn(raw[:160]))
                        else:
                            table.add_row("Claude CLI auth", fail(f"rc={proc.returncode}: {raw[:160]}"))
                else:
                    table.add_row("Claude CLI auth", fail((proc.stderr or "no output")[:160]))
            except Exception as e:
                table.add_row("Claude CLI auth", fail(str(e)))

        try:
            from apis.llm import get_llm

            llm = get_llm("fast")
            payload, meta = llm.chat_json(
                '只输出 JSON：{"ok": true}',
                max_tokens=80,
                temperature=0.0,
            )
            if isinstance(payload, dict):
                table.add_row(
                    "LLM router test",
                    ok(f"route={meta.get('route', meta.get('via'))} model={meta.get('model')}"),
                )
            else:
                table.add_row("LLM router test", warn(f"non-dict response via {meta.get('route')}"))
        except Exception as e:
            table.add_row("LLM router test", fail(str(e)[:220]))

        try:
            tts_out = Path(tempfile.gettempdir()) / "pipi_doctor_edge_tts.mp3"
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "edge_tts",
                    "--voice",
                    "zh-CN-YunjianNeural",
                    "--text",
                    "这是 Pipi 的联网配音测试",
                    "--write-media",
                    str(tts_out),
                ],
                capture_output=True,
                text=True,
                timeout=45,
            )
            if proc.returncode == 0 and tts_out.exists() and tts_out.stat().st_size > 5000:
                table.add_row("Edge TTS", ok(f"{tts_out} ({tts_out.stat().st_size} bytes)"))
            else:
                table.add_row("Edge TTS", fail((proc.stderr or proc.stdout or "no media")[:180]))
        except Exception as e:
            table.add_row("Edge TTS", fail(str(e)))

    # KB stats
    try:
        from kb.store import get_store
        stats = get_store().stats()
        table.add_row("KB", ok(f"items={stats['items']} entities={stats['entities']} narratives={stats['narratives']}"))
    except Exception as e:
        table.add_row("KB", warn(f"未初始化: {e}"))

    console.print(table)


@app.command()
def kb(
    cmd: str = typer.Argument("stats", help="stats | run | brief | search QUERY"),
    arg: str = typer.Argument(None),
):
    """KB 知识库管理: stats/run/brief/search"""
    configure_log()
    if cmd == "stats":
        from kb.store import get_store
        stats = get_store().stats()
        for k, v in stats.items():
            console.print(f"  {k}: {v}")
    elif cmd == "run":
        from kb.daemon import run_once
        run_once(briefing=False)
    elif cmd == "brief":
        from kb.narrative import build_briefing
        b = build_briefing()
        console.print(f"[green]✓[/] {len(b.get('narratives', []))} narratives")
        if b.get("briefing_path"):
            console.print(f"  路径: {b['briefing_path']}")
    elif cmd == "search":
        if not arg:
            console.print("用法: pipi kb search QUERY")
            return
        from kb.search import KBSearch
        results = KBSearch().keyword(arg, limit=10)
        for r in results:
            console.print(f"  [{r['source']}] {r['title']}")
            console.print(f"    {r.get('url', '')}")
    else:
        console.print(f"未知 kb 命令: {cmd}")


@app.command(name="product-kb")
def product_kb(
    ledger: str = typer.Option(
        "docs/research/pipi-inspiration-ledger-2026-05-12.jsonl",
        "--ledger",
        help="PIPI inspiration ledger JSONL",
    ),
    out_dir: str = typer.Option(
        "data/product_knowledge",
        "--out-dir",
        help="输出 ProductAction/ProductExperiment 的目录",
    ),
    top: int = typer.Option(12, "--top", help="显示前 N 个 P0 action"),
):
    """把研究型知识库导入成可执行的 ProductAction / ProductExperiment。"""
    from core.product_knowledge import import_product_knowledge

    paths = import_product_knowledge(ledger, out_dir)
    console.print("[green]✓[/] Product knowledge imported")
    for name, path in paths.items():
        console.print(f"  {name}: {path}")

    action_path = paths["actions"]
    table = Table(title="P0 Now")
    table.add_column("Action")
    table.add_column("Track")
    table.add_column("Metric")
    shown = 0
    for line in Path(action_path).read_text(encoding="utf-8").splitlines():
        if shown >= top:
            break
        payload = json.loads(line)
        if payload.get("priority") == "P0" and payload.get("status") == "now":
            table.add_row(
                payload.get("title", "")[:70],
                payload.get("product_track", ""),
                payload.get("metric", "")[:70],
            )
            shown += 1
    console.print(table)


@weekly_app.command(name="add")
def weekly_add(
    tech: str = typer.Option(..., "--tech", "--tech-block", help="技术板块"),
    poc: str = typer.Option(..., "--poc", help="负责人 / POC"),
    project: str = typer.Option("", "--project", help="负责项目"),
    progress: str = typer.Option("", "--progress", help="本日进展；多条用分号或换行分隔"),
    next_focus: str = typer.Option("", "--next", "--next-focus", help="下周或下一步重点；多条用分号或换行分隔"),
    issue: str = typer.Option("", "--issue", "--issues", help="问题或卡点；多条用分号或换行分隔"),
    eta: str = typer.Option("", "--eta", help="预计交付时间"),
    status: str = typer.Option("调试中", "--status", help="已完成 | 调试中 | 延期"),
    coord: str = typer.Option("", "--coord", "--coordination", help="需配合事项；多条用分号或换行分隔"),
    notes: str = typer.Option("", "--notes", help="补充说明"),
    date: str = typer.Option("today", "--date", help="记录日期 YYYY-MM-DD，默认 today"),
    ledger: Path = typer.Option(WEEKLY_DEFAULT_LEDGER, "--ledger", help="记录 JSONL 路径"),
):
    """追加一条日常研发进展，供周五汇总。"""
    from core.weekly_status import WeeklyStatusRecord, append_record

    path = append_record(
        WeeklyStatusRecord(
            date=date,
            tech_block=tech,
            poc=poc,
            project=project,
            progress=progress,
            next_focus=next_focus,
            issues=issue,
            eta=eta,
            status=status,
            coordination=coord,
            notes=notes,
        ),
        ledger=ledger,
    )
    console.print(f"[green]✓[/] 已记录: {path}")


@weekly_app.command(name="report")
def weekly_report(
    week_date: str = typer.Option("today", "--week-date", help="目标周内任意日期，默认 today"),
    ledger: Path = typer.Option(WEEKLY_DEFAULT_LEDGER, "--ledger", help="记录 JSONL 路径"),
    out_dir: Path = typer.Option(WEEKLY_DEFAULT_REPORT_DIR, "--out-dir", help="周报输出目录"),
    preview: bool = typer.Option(True, "--preview/--no-preview", help="是否在终端打印 Markdown 预览"),
):
    """按模板生成本周项目周总结。"""
    from core.weekly_status import write_weekly_report

    result = write_weekly_report(ledger=ledger, out_dir=out_dir, week_date=week_date)
    if preview:
        console.print(result["preview"])
    console.print(f"[green]✓[/] Markdown: {result['markdown']}")
    console.print(f"[green]✓[/] HTML: {result['html']}")
    console.print(f"[green]✓[/] CSV: {result['csv']}")
    console.print(f"   records={result['records']} rows={result['rows']}")


app.add_typer(weekly_app, name="weekly")


if __name__ == "__main__":
    app()
