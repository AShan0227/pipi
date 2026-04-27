"""Pipi 持续知识库 - 后台抓取/抽取/索引，agent 查询用

主要组件：
- daemon.py     后台守护，每 N 小时跑一轮
- ingest.py     去重 + 归档原始内容
- extract.py    LLM 抽实体/事件
- graph.py      实体关系图
- narrative.py  故事线追踪
- search.py     三层检索 (keyword / entity / semantic)
- store/        SQLite + 可选 ChromaDB + raw JSONL
"""
from kb.search import KBSearch
from kb.ingest import ingest_items
from kb.extract import extract_facts
from kb.narrative import build_briefing

__all__ = ["KBSearch", "ingest_items", "extract_facts", "build_briefing"]
