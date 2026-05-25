# PIPI 项目周报记录模块

用途：每天追加研发进展，周五按固定模板生成项目周总结。

## 每天记录

```bash
python3 scripts/weekly_status.py add \
  --tech "影视解说自动剪辑" \
  --poc "Sylvan" \
  --project "PIPI 影视解说 profile" \
  --progress "接入稿子句子到电影语义片段自动选段;补充去重与节奏校验" \
  --next "用完整电影跑一次端到端测试" \
  --issue "爆点片段需要画面级筛选复核" \
  --eta "2026-05-29" \
  --status "调试中" \
  --coord "确认可使用的本地素材路径"
```

也可以走 PIPI CLI：

```bash
python3 cli.py weekly add \
  --tech "影视解说自动剪辑" \
  --poc "Sylvan" \
  --project "PIPI 影视解说 profile" \
  --progress "完成自动选段模块"
```

默认记录文件：

```text
data/weekly_status/daily_records.jsonl
```

## 周报生成

```bash
python3 scripts/weekly_status.py report --week-date today
```

输出：

```text
data/weekly_status/reports/weekly_status_YYYY-MM-DD_YYYY-MM-DD.md
data/weekly_status/reports/weekly_status_YYYY-MM-DD_YYYY-MM-DD.html
data/weekly_status/reports/weekly_status_YYYY-MM-DD_YYYY-MM-DD.csv
```

## 模板字段

- 技术板块
- POC
- 研发进度
- 研发问题或卡点
- 预计交付时间
- 当前状态·
- 需配合事项

`研发进度` 会自动排成：

```text
1. 本周研发进度及完成事项
负责项目：
项目进度：

2. 下周个人重点核心：
```

## 状态规则

- `已完成` -> 绿色
- `调试中` -> 黄色
- `延期` -> 红色

同一技术板块 + POC 在一周内有多条记录时，系统会合并为一行；状态按最高风险汇总：延期 > 调试中 > 已完成。
