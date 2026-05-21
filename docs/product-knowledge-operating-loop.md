# PIPI Product Knowledge Operating Loop

PIPI 的工程化知识库不再只是研究资料库。它要服务一个更清楚的产品定位：

**PIPI 是可信知识内容的 Evidence-to-Clip 系统。**

## 从研究库到产品大脑

研究资料进入 PIPI 后必须被收敛成四类东西之一：

- `ProductAction`：可排期、可实现、可验收的产品动作。
- `ProductExperiment`：带假设、指标、风险和状态的实验。
- `QualityGate`：发布前必须检查的质量门。
- `WontDo`：明确暂时不做，避免资料越积越散。

## 必填字段

每条外部知识导入后都要有：

- `target_module`：落到 PIPI 哪个模块。
- `priority`：`P0 / P1 / P2 / P3`。
- `metric`：验收指标。
- `effort`：`XS / S / M / L / XL`。
- `status`：`now / next / later / parked / done / wont_do`。
- `risk`：为什么可能伤害当前产品。

## 当前三个 P0

1. 证据链内容生产
   每句话能追溯到来源网页、论文、截图、视频片段或素材资产。

2. 字幕/动效导演层
   字幕断句、画面类型、证据展示、动效节奏要协同，而不是各自随机工作。

3. 发布前质量门
   出片前检查来源可信度、字幕可读性、素材复用、版权/平台风险和人工 override 原因。

## 使用方式

```bash
python cli.py product-kb
```

默认读取：

```text
docs/research/pipi-inspiration-ledger-2026-05-12.jsonl
```

输出：

```text
data/product_knowledge/product_actions.jsonl
data/product_knowledge/product_experiments.jsonl
data/product_knowledge/product_knowledge_summary.json
data/product_knowledge/product_backlog.md
```

这一步的原则是：继续收集资料可以，但每条资料最终都要变成模块、指标、实验、质量门或明确不做。
