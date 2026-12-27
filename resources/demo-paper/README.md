# 演示题包说明 / Paper package template

这个目录是内置的完整功能演示题，也是题包格式的参考实现。

- `paperId`: `demo-academic-01`
- `version`: `1`
- 类型：IELTS Academic
- 内容：4 个听力 Part / 40 题，3 篇阅读 / 40 题，2 项写作
- 听力音频：`assets/listening-part1.mp3` … `listening-part4.mp3`
- 音频检查：`assets/audio-check.mp3`
- 所有内容为原创功能演示材料；听力由 ffmpeg 内置 flite 离线合成，难度未校准。

## 文件职责

| 文件 | 内容 |
|---|---|
| `manifest.json` | `schemaVersion`、`paperId`、`version`、`title`、`examType`、`license`、`assets` |
| `content.json` | `listening`、`reading`、`writing`、`groups` |
| `keys.json` | `itemId -> 评分规则` |
| `review.json` | `{ "items": { itemId: 解析/证据 }, "transcript": [听力原文块] }` |
| `assets/` | 音频、图片等；`manifest.assets[].path` 必须相对本目录且不能越界 |

## 最小字段轮廓

```json
{
  "schemaVersion": 1,
  "paperId": "demo-academic-01",
  "version": "1",
  "title": "Academic Demo 01",
  "examType": "academic",
  "license": {"owner": "author", "usage": "original-demo"},
  "assets": [{"id": "audio-p1", "path": "assets/listening-part1.mp3", "mime": "audio/mpeg"}],
  "listening": {
    "parts": [{"id": "lp1", "groupIds": ["lg1"]}],
    "timeline": [{"id": "seg-lp1", "kind": "audio", "assetId": "audio-p1", "durationMs": 107119}]
  },
  "reading": {"durationMs": 3600000, "passages": [{"id": "rp1", "title": "...", "blocks": [], "groupIds": ["rg1"]}]},
  "writing": {"durationMs": 3600000, "tasks": [{"id": "wt1", "minWords": 150, "blocks": []}]},
  "groups": [],
  "keys": {},
  "review": {}
}
```

`content.json` 中不要写 `keys` / `review`；加载器会把它们合并成完整对象。

## Block / Group / Item

Block 联合类型：

- `paragraph`：`runs`
- `image`：`assetId`、`alt`
- `table`：`rows`，每个单元格 `{runs:[...]}`
- `flow`：`nodes` / `edges`
- `diagram`：`assetId`、`anchors:[{itemId,x,y}]`，坐标在 0–1

`runs` 中：

- `{"type":"text","text":"..."}`
- `{"type":"gap","itemId":"l1"}`

Group：

```json
{
  "id": "lg1",
  "instruction": "Complete the notes...",
  "presentation": "completion",
  "blocks": [],
  "items": [],
  "reusableOptions": false
}
```

`presentation`: `plain` / `judgment` / `matching` / `completion` / `diagram`。

Item：

```json
{"id":"l1","numbers":[1],"prompt":"Contact name","input":"text","wordRule":{"maxWords":2,"numberAllowance":0}}
```

`input`: `text` / `single` / `multi`。多选占两个题号时示例：

```json
{"id":"l15","numbers":[15,16],"prompt":"Which TWO...","input":"multi","maxSelections":2,"options":[...]}
```

## Keys

```json
{
  "l1": {"kind": "text", "accepted": ["Sarah Whitfield"], "caseSensitive": false, "maxScore": 1},
  "l7": {"kind": "single", "correctOptionId": "A", "maxScore": 1},
  "l15": {"kind": "unordered", "correctOptionIds": ["A", "B"], "maxScore": 2}
}
```

文本答案只接受 `accepted` 中的内容；英美拼写/日期/数字变体要显式列入。`wordRule` 由 item 定义，`accepted` 必须都满足字数限制。

## Review / 原文

```json
{
  "items": {
    "r1": {
      "explanation": "...",
      "evidence": [{"blockId": "r1a", "start": 243, "end": 252}]
    },
    "l1": {
      "explanation": "...",
      "audioEvidence": [{"segmentId": "seg-lp1", "startMs": 1000, "endMs": 6000}]
    }
  },
  "transcript": [
    {"id": "tr-p1-04", "type": "paragraph", "runs": [{"type": "text", "text": "Sarah: ..."}], "segmentId": "seg-lp1", "startMs": 0, "endMs": 0}
  ]
}
```

`evidence.start/end` 是 JS UTF-16 偏移，由本目录的 `tools/build_demo.py` 自动从 quote 计算。听力时间来自实际合成音频的行时间。

## 创建新版本

不要原地修改已发布版本。复制目录，修改 `manifest.json` 的 `version`（以及可选的 `title`），再压缩为 ZIP：

```bat
# 目录根部直接包含 manifest.json 等文件
```

导入相同 `paperId + version` 会被拒绝；**修改 version 后另存新版本**。历史 attempt 永远引用原版本。

## 重新构建

```bat
.venv\Scripts\python.exe tools\build_demo.py
.venv\Scripts\python.exe tools\build_audio.py
.venv\Scripts\python.exe tools\build_demo.py
```

`build_audio.py` 需要含 flite 的 ffmpeg；运行软件本身不需要 ffmpeg。
