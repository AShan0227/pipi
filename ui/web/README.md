# Web UI（Phase 2）

Next.js / Vite + React 前端待开发。

## 设计要点
- **多 agent 推理过程可视化**：实时流式展示每个 agent 在做什么
- **时间线编辑器**：每段 segment 的视觉/字幕/音效可拖拽调整
- **观众预测面板**：5 种人格预测的评论实时展示
- **决策树**：点开任意 phase 看 agent 怎么想的
- **A/B 对比**：变体并排试看
- **数据回流面板**（Phase 3）：发布后真实指标 vs 预测

## 启动
```bash
cd ui/web
pnpm install
pnpm dev    # http://localhost:3000
# 后端 API: http://localhost:8000 (FastAPI)
```

## API 文档
- POST /api/runs - 同步出片
- POST /api/runs/stream - SSE 流式
- GET /api/runs - 列出历史 run
- GET /api/runs/{id} - 查询单个 run
- GET /api/config/brand - 取 brand.yaml
