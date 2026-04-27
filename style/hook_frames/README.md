# 3 秒钩子模板库

每条视频前 3 秒决定 70% 的命运。

## 模板 (供 Director 参考)

### 1. 数字爆点
- 视觉：黑底大红数字 + 闪烁
- 字幕：fullscreen 风格
- 音效：drum_sting + ehh

### 2. 反共识
- 视觉：先正常画面 → freeze_frame 突然定格 + 红字"等等"
- 字幕：golden_quote
- 音效：whoosh + ehh + drum_sting

### 3. 翻车截图
- 视觉：截图淡入 + 抖动 + 圈红高亮
- 字幕：Default + 角色色
- 音效：shake_impact + 罐头惊呼

### 4. 反问钩子
- 视觉：纯色背景 + 问号大字
- 字幕：fullscreen
- 音效：thinking + ding

### 5. 名场面
- 视觉：实拍片段 + 慢放 0.7x + 黄色框
- 字幕：Default
- 音效：xylophone_down + gasp

每个模板的实际渲染由 director storyboard prompt 决定 visual_engine + caption_style 组合。
