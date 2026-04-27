"""FastAPI 服务 - REST + SSE 流式 agent 推理过程"""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from core.studio import Studio
from telemetry import configure as configure_log
from telemetry.cost_tracker import summarize_costs


# 内存中持有 run state（生产应该用 Redis/SQLite）
_runs: dict[str, dict] = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_log()
    yield


app = FastAPI(title="Pipi Studio API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"],
)


class RunRequest(BaseModel):
    user_brief: str | None = None
    platforms: list[str] | None = None
    aspect: str | None = None  # portrait/landscape
    length: int | None = None
    dialogue_mode: str | None = None  # single/duo/roundtable


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "pipi"}


@app.get("/api/config/brand")
def get_brand():
    s = Studio()
    return s.brand_cfg


@app.get("/api/config/studio")
def get_studio_cfg():
    s = Studio()
    return s.studio_cfg


@app.post("/api/runs")
def create_run(req: RunRequest) -> dict:
    """同步触发一次 run（小心：会阻塞，长 run 用 /api/runs/stream）"""
    studio = Studio()
    state = studio.make_state(
        user_brief=req.user_brief,
        platforms=req.platforms,
        aspect=req.aspect,
        length=req.length,
        dialogue_mode=req.dialogue_mode,
    )
    result = studio.run(state)
    _runs[result.run_id] = result.model_dump()
    return {
        "run_id": result.run_id,
        "video_path": result.render_output.video_path if result.render_output else None,
        "phase": result.current_phase,
        "errors": [e.model_dump() for e in result.errors],
        "costs": summarize_costs(result),
    }


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict:
    if run_id not in _runs:
        # 尝试从磁盘读
        runs_dir = Path("./data/runs") / run_id
        snaps = sorted(runs_dir.glob("state_*.json"))
        if not snaps:
            raise HTTPException(404, "run not found")
        return json.loads(snaps[-1].read_text(encoding="utf-8"))
    return _runs[run_id]


@app.get("/api/runs")
def list_runs() -> list[dict]:
    runs_dir = Path("./data/runs")
    out = []
    if runs_dir.exists():
        for d in sorted(runs_dir.iterdir(), reverse=True):
            if not d.is_dir():
                continue
            snaps = sorted(d.glob("state_*.json"))
            if snaps:
                try:
                    s = json.loads(snaps[-1].read_text(encoding="utf-8"))
                    out.append({
                        "run_id": s.get("run_id"),
                        "started_at": s.get("started_at"),
                        "current_phase": s.get("current_phase"),
                        "title": (s.get("final_script") or {}).get("title"),
                    })
                except Exception:
                    continue
    return out


@app.post("/api/runs/stream")
async def stream_run(req: RunRequest):
    """SSE 流式 - 把每个 phase 的进展推给前端"""

    async def event_gen():
        studio = Studio()
        state = studio.make_state(
            user_brief=req.user_brief,
            platforms=req.platforms,
            aspect=req.aspect,
            length=req.length,
            dialogue_mode=req.dialogue_mode,
        )
        yield {"event": "start", "data": json.dumps({"run_id": state.run_id})}

        # 简化：把 sync run 包到 thread executor，每过一段时间推快照
        loop = asyncio.get_event_loop()
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=1) as pool:
            fut = loop.run_in_executor(pool, studio.run, state)
            while not fut.done():
                # 每 2 秒读一下最新快照
                await asyncio.sleep(2)
                snaps = sorted(Path("./data/runs", state.run_id).glob("state_*.json"))
                if snaps:
                    snap = json.loads(snaps[-1].read_text(encoding="utf-8"))
                    yield {"event": "phase", "data": json.dumps({
                        "phase": snap.get("current_phase"),
                        "decisions_count": len(snap.get("decisions", [])),
                        "errors_count": len(snap.get("errors", [])),
                    })}
            result = await fut

        yield {"event": "done", "data": json.dumps({
            "run_id": result.run_id,
            "video_path": result.render_output.video_path if result.render_output else None,
            "errors": [e.model_dump(mode="json") for e in result.errors],
        })}

    return EventSourceResponse(event_gen())


# 静态文件（前端 build 后放这里）
web_dist = Path("./ui/web/dist")
if web_dist.exists():
    app.mount("/", StaticFiles(directory=str(web_dist), html=True), name="ui")
