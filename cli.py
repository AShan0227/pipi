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
from pathlib import Path

import typer
import uvicorn
from rich.console import Console
from rich.table import Table

from core.studio import Studio
from telemetry import configure as configure_log
from telemetry.cost_tracker import summarize_costs

app = typer.Typer(help="Pipi - AI 圈最懂八卦的技术宅 (内容工作室)", no_args_is_help=True)
console = Console()


@app.command(name="run")
def run_cmd(
    brief: str = typer.Option(None, "--brief", "-b", help="今日 brief"),
    aspect: str = typer.Option(None, "--aspect", "-a", help="portrait | landscape"),
    length: int = typer.Option(None, "--length", "-l", help="目标时长 (秒)"),
    duo: bool = typer.Option(False, "--duo", help="双人对话模式"),
    publish: bool = typer.Option(False, "--publish", help="自动发布到平台"),
):
    """跑一次完整 pipeline 出一条视频"""
    configure_log()
    studio = Studio()

    if publish:
        studio.studio_cfg["publishing"]["auto_publish"] = True

    state = studio.make_state(
        user_brief=brief,
        aspect=aspect,
        length=length,
        dialogue_mode="duo" if duo else None,
    )
    console.print(f"[cyan]🎬 启动 run: {state.run_id}[/cyan]")
    console.print(f"   brief: {state.user_brief or '(自治)'}")
    console.print(f"   format: {state.target_aspect} / {state.target_length_seconds}s")
    console.print(f"   mode: {state.dialogue_mode}")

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
def doctor():
    """检查环境"""
    import shutil
    import os
    checks = [
        ("Python", shutil.which("python3") or shutil.which("python")),
        ("ffmpeg", shutil.which("ffmpeg")),
        ("yt-dlp", shutil.which("yt-dlp")),
        ("Node", shutil.which("node")),
        ("claude (CLI)", shutil.which("claude")),
    ]
    env_keys = [
        "PIPI_LLM_BACKEND", "ANTHROPIC_API_KEY", "PEXELS_API_KEY",
        "HAPPYHORSE_API_KEY", "KLING_API_KEY", "REDDIT_CLIENT_ID",
        "PIPI_TITLE_FONT", "PIPI_CAPTION_FONT", "PIPI_WHISPER",
    ]
    table = Table(title="Pipi Doctor")
    table.add_column("Check"); table.add_column("Status")
    for name, val in checks:
        table.add_row(name, f"[green]✓[/] {val}" if val else "[red]✗ 未找到[/]")
    for k in env_keys:
        v = os.getenv(k)
        table.add_row(f"env: {k}", f"[green]✓[/] {v[:40]}" if v else "[yellow]未设置[/]")

    # KB stats
    try:
        from kb.store import get_store
        stats = get_store().stats()
        table.add_row("KB", f"[green]✓[/] items={stats['items']} entities={stats['entities']} narratives={stats['narratives']}")
    except Exception as e:
        table.add_row("KB", f"[yellow]未初始化: {e}[/]")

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


if __name__ == "__main__":
    app()
