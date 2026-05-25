# PIPI 素材抓取路由升级 - 2026-05-25

## 判断

继续增加素材抓取工具是正收益，但不能把每个工具都直接塞进导演层。正确方式是先做统一路由：

```text
provider 抓到候选
-> material_source_router 统一打标签、版权状态、质量分
-> 只有合格素材进入写稿/选材/director
```

这样工具越多，素材越丰富，但主链路不会变乱。

## 本轮已接入

### 1. material_source_router

新增 `core/material_source_router.py`，为每个 `MaterialAsset` 写入：

- `source_type`
  - `official`
  - `open_license`
  - `stock`
  - `public_video_candidate`
  - `user_authorized`
  - `reference_only`
  - `internal`
  - `unknown`
- `publish_status`
  - `ready_publish`
  - `ready_test`
  - `candidate`
  - `blocked`
  - `reference_only`
- `material_quality_score`
- `eligible_for_script`
- `eligible_for_director`

### 2. YouTube Data API + yt-dlp 双层

新增 `apis/youtube_data.py`：

- 先用 YouTube Data API 搜：
  - `videoLicense=creativeCommon`
  - `videoEmbeddable=true`
  - `videoDefinition=high`
  - `videoDuration=short`
- 再把候选交给现有 `yt-dlp` 下载和本地 `ffprobe` 验证。

没有 `YOUTUBE_API_KEY` 时自动跳过，不影响主链路。

### 3. Pexels / Pixabay stock video

保留现有 `apis/stock` 入口，并在 `material_scout` 里增加 stock 视频下载物化：

- `download_stock_videos`
- `max_stock_video_downloads`
- `max_stock_video_mb`

没有 `PEXELS_API_KEY` / `PIXABAY_API_KEY` 时自动返回空，不影响主链路。

### 4. B站 / 抖音作为参考或授权入口

新增 `platform_reference_inputs`：

- B站/抖音链接默认 `reference_only`。
- 不进入发布素材主线。
- 只有显式 `user_authorized: true` 时才可作为授权素材入口继续处理。

### 5. 质量门联动

`core/material_readiness.py` 现在只统计 `eligible_for_director=true` 的 ready 视觉素材。

结果：低质素材、仅参考素材、无授权素材、纯查询线索，不会再被素材门槛误判为“素材够了”。

`agents/material_curator.py` 也只从 `eligible_for_director=true` 的本地视频切片里选素材。

## 当前配置入口

位置：`config/studio.yaml`

```yaml
material_scout:
  youtube_data_api:
    enabled: true
    max_queries: 3
    max_results: 3
  stock_video_search: true
  download_stock_videos: true
  platform_reference_inputs: true
  authorized_platform_urls: []
  source_router:
    min_script_quality: 0.35
    min_director_quality: 0.45
```

## 需要用户提供的 key

可选，不填不会报错：

- `YOUTUBE_API_KEY`
- `PEXELS_API_KEY`
- `PIXABAY_API_KEY`

## 验证

```bash
pytest tests/test_material_source_router.py tests/test_material_scout.py tests/test_material_backfill.py tests/test_material_indexer_curator.py tests/test_director_materials.py tests/test_claim_lineage_quality_repair.py tests/test_quality_guards.py tests/test_scorecard.py tests/test_pipeline_profile.py -q
```

结果：`169 passed`
