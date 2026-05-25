# 字影飞花商用素材边界

> 这是一份产品与工程合规备忘，不是法律意见。正式商用前，遇到影视片段、明星肖像、品牌露出、广告投放、带货、电商详情页等场景，应再做人工版权复核。

## 命名

暂定名建议用「字影飞花」。

原因：它表达“一个字触发诗词、素材、画面和声音”的核心，不直接使用“电影混剪”这个高风险词，也能和 PIPI 播客主项目保持风格区分。

## 总结论

1. 网上有免费可商用的视频、图片、音乐、音效渠道，但必须按各站授权条款使用。
2. “免费可商用”不等于“可以爬全站”。未来自动化必须走官方 API、官方下载或人工导入，不能绕过反爬、批量模拟下载、抓抖音/影视平台内容。
3. 抖音发布时，成片中的文字、图片、视频、音频、音乐、声音、台词等都需要原创或已获合法授权。
4. 现代电影/电视剧/综艺片段默认不允许商用混剪。除非拿到片方授权，或能证明具体版本是公版/公共领域且没有额外修复版、字幕版、配乐版权问题。
5. PIPI 主播客管线不应直接接入这个能力。「字影飞花」只作为独立实验/副产品模块存在，通过清单文件把素材交给渲染器，不写入 PIPI 原有 story package、material memory、publisher 默认流程。

## 为什么平台上很多类似视频能发

看到别人能发，不代表每个创作者都逐个找片方签了合同，也不代表平台给了所有影视素材的通用权限。常见情况有五类：

1. 平台级授权片单：抖音曾与搜狐、爱奇艺、腾讯视频等长视频平台达成过影视综二创合作。此类授权通常只覆盖约定作品、约定平台、约定创作方式和发布规则，常见要求包括使用指定片单、添加影视综标签、挂跳转入口等。
2. 官方宣发素材：片方、剧方、发行方、MCN 或官方活动主动释放预告片、剧照、片段、挑战赛素材，让创作者参与宣发。它不是“所有人随便用全片”，而是营销授权或活动授权。
3. 素材本身可商用：创作者用的是 stock footage、公版影片、CC0/CC BY、自己拍摄、AI 生成或已购买授权的素材，只是视觉风格像影视混剪。
4. 评论/解说类有限引用：如果内容真正是在评论、介绍、批评某一作品，可能主张“适当引用”。但这要求引用范围必要、不能替代原作品观看、不能不合理损害权利人利益。纯氛围混剪、诗词配画、爽感剪辑通常很难稳定落入这个区间。
5. 侵权但暂时没被处理：大量视频只是通过了首次上传审核，或暂未被权利人投诉、平台识别、集中清理。这叫“未被发现/未被追责”，不是授权。

因此，「能发」要拆成三层：

- 技术上能上传：平台没有即时拦截。
- 平台规则上允许：命中平台授权片单、商用音乐库、官方活动或合法素材。
- 法律上稳：权利链完整，能拿出来源、授权、license、下载时间和使用范围证明。

我们只能把第三层作为商用标准。

## 抖音是否会直接给影视素材权限

会有，但不是泛化权限。

抖音/字节系可能通过活动、片单、娱乐开放平台、影视综宣发合作，让创作者在特定范围内使用特定作品。公开报道中，抖音与搜狐、爱奇艺、腾讯视频等合作都强调了“授权内容”“二创方式”“发布规则”。这说明平台级授权确实存在，但它不是：

- 允许抓任意抖音视频；
- 允许抓任意电影电视剧；
- 允许跨平台发布；
- 允许商业广告、带货、品牌推广随便使用；
- 允许脱离活动规则或片单使用。

如果后续要接入抖音授权素材，必须只接入官方可验证的片单/活动页面，并把活动规则、片名、允许范围、发布时间、标签要求写入 manifest。

## 国外视频混剪是否也要权限

要。

国外电影、电视剧、YouTube/TikTok 视频、纪录片、广告片同样可能受著作权保护。中国著作权法明确，外国人、无国籍人的作品，依据中国与其所属国共同参加的国际条约等受中国法律保护。多数影视强国都在伯尔尼公约体系内，不能因为素材来自国外就默认安全。

海外平台常见的 fair use / fair dealing / quotation / parody 等抗辩也不是“万能免死牌”。它们通常要看使用目的、引用比例、是否转化性使用、是否影响原作品市场等。并且你在抖音发布、面向中国市场商用时，还要同时过中国著作权法、抖音协议和短视频审核规则。

## 推荐素材渠道

### 视频/图片

- Pexels：可用官方 API 搜索和下载照片/视频。Pexels 允许免费使用、修改、商业使用，也不强制署名；但禁止未改动素材单独转卖、不能暗示人物或品牌背书，带可识别人物/品牌/商标的素材商用要谨慎。Pexels 也禁止未授权的数据挖掘、抓取、机器人自动采集和大规模系统性复制。
- Pixabay：官方 API 支持图片和视频检索。Pixabay 内容可免费使用、可改编、可不署名，但禁止未改动素材单独分发/销售；含可识别商标、品牌、人物或其他第三方权利时，商用仍需自行判断。API 要求 24 小时缓存，禁止大量自动查询和系统性批量下载。
- Mixkit：可手动下载免费视频、音乐、音效。视频必须区分 Free License 和 Restricted License；Free License 可用于商业项目，Restricted License 只能非商业/个人。Mixkit 条款禁止用脚本或机器人批量下载/抓全库。
- Wikimedia Commons / Library of Congress / NASA：适合公共领域或开放许可素材，但必须逐条检查 license、署名、人物肖像、商标、政府标识、修复版本、馆藏说明。不能只因为“网站上能下载”就默认商用安全。

### 音乐/音效

- Mixkit Music/SFX：可作为第一批 BGM/音效来源，适合社媒、线上营销、YouTube 等视频项目，通常不强制署名；不适合批量爬取。
- Pixabay Music/SFX：可用作音乐/音效候选，下载时必须保存素材页、作者、license 说明和下载时间。注意平台 Content ID 可能误报，商用前保留证据。
- Freesound：只允许纳入 CC0 或 CC BY。CC BY 必须署名；CC BY-NC、Sampling+ 等不要进入商用素材池。
- YouTube Audio Library：适合 YouTube 内使用。YouTube 明确说无法给出平台外音乐使用法律指导，所以用于抖音/全网商用时只把 CC license 明确、可迁移的平台外授权作为候选。
- 抖音/TikTok 平台曲库：如果作品是品牌推广、产品服务推广、带货或广告，应优先用平台的商用音乐库/可商用标识。外部音乐嵌入成片上传时，要保留授权证明；平台曲库授权通常不代表可跨平台或全渠道商用。

## 素材获取规则

每个素材必须生成一条 manifest 记录：

```json
{
  "asset_id": "provider_type_originalid",
  "provider": "pexels|pixabay|mixkit|freesound|manual_license|generated_owned",
  "source_url": "",
  "download_url": "",
  "license_name": "",
  "license_url": "",
  "commercial_allowed": true,
  "attribution_required": false,
  "attribution_text": "",
  "rights_notes": "",
  "downloaded_at": "2026-05-21T00:00:00+08:00",
  "publish_status": "candidate|approved|blocked",
  "review_required": true
}
```

自动化流程只能做三件事：

1. 通过官方 API 或人工授权清单检索候选。
2. 下载少量项目所需素材并缓存，不做全库爬取。
3. 在渲染前检查 `commercial_allowed=true`、`publish_status=approved`、`source_url`、`license_name`、`downloaded_at` 是否齐全。

## 抖音发布判断

可发：

- 自己拍摄或自己生成并确认可商用的视频。
- Pexels/Pixabay/Mixkit 等明确可商用素材，并已保存来源与授权证据。
- 平台商用音乐库里的音乐，且仅在其授权平台和授权用途内使用。
- 公版/公共领域素材，且具体版本、配乐、字幕、修复版没有额外限制。

不建议发或禁止发：

- 从抖音、影视平台、B站、小红书等抓下来的他人视频。
- 未授权电影、电视剧、综艺、纪录片片段，即使只用几秒。
- 音乐 App 下载的歌曲、会员歌曲、热歌片段。
- 带明星、品牌、商标、未成年人肖像、私人空间等无法确认权利的素材。
- 只标“免费”“无版权”但没有清晰 license 页面和来源记录的素材。

## 与 PIPI 主项目隔离

短期保持现状：

- 代码：`scripts/poetry_montage_local_test.py`
- 数据：`data/poetry_montage/`
- 文档：`docs/research/ziying-feihua-commercial-assets-2026-05-21.md`

后续正式化时建议新增独立包：

- `features/ziying_feihua/`
- `config/ziying_feihua.yaml`
- `data/ziying_feihua/assets/`
- `data/ziying_feihua/runs/`

主 PIPI 只允许通过显式命令调用，例如：

```bash
pipi zying --word 花 --mode local_test
```

默认 `pipi run`、播客生成、素材记忆、发布器都不自动调用这个模块。

## 参考来源

- Pexels License: https://www.pexels.com/license/
- Pexels Terms: https://www.pexels.com/terms-of-service/
- Pexels API Help: https://help.pexels.com/hc/en-us/articles/360042327714-Does-Pexels-offer-an-API
- Pixabay License Summary: https://pixabay.com/service/license-summary/
- Pixabay API Docs: https://pixabay.com/api/docs/
- Mixkit License: https://mixkit.co/license/
- Mixkit Terms: https://mixkit.co/terms/
- Mixkit Free Stock Video FAQ: https://mixkit.co/free-stock-video/
- Mixkit Free Stock Music FAQ: https://mixkit.co/free-stock-music/
- Freesound FAQ: https://freesound.org/help/faq/
- YouTube Audio Library Help: https://support.google.com/youtube/answer/3376882
- TikTok Commercial Music Use: https://support.tiktok.com/en/business-and-creator/creator-and-business-accounts/commercial-use-of-music-on-tiktok
- TikTok Intellectual Property Policy: https://www.tiktok.com/legal/page/global/copyright-policy/en
- 抖音用户服务协议: https://www.douyin.com/agreements/?id=6773906068725565448
- 国家版权局《中华人民共和国著作权法》: https://www.ncac.gov.cn/xxfb/flfg/flfg_532/202103/t20210309_50530.html
- 国家广播电视总局《网络短视频内容审核标准细则（2021）》: https://www.nrta.gov.cn/art/2021/12/15/art_113_58926.html
- 财新《抖音与腾讯视频合作 推广剧集做短视频二创》: https://companies.caixin.com/2023-04-07/102016467.html
- 证券时报《抖音鼓励规范化影视内容“二创”》: https://www.stcn.com/article/detail/680285.html
- 证券时报《抖音和腾讯视频“世纪大和解”》: https://www.stcn.com/article/detail/835553.html
