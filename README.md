# card-archive · 卡片档案馆

把 `gh-zh-card` 攒下的卡片汇成一个**可浏览的本地画廊**（单文件 HTML，双击即开）。

## 它回答什么

「上个月看过什么、哪张值得再看」—— 卡片散在 `daily/<date>/` 的十几个目录里，
翻起来靠 cd。这个工具把全部卡片读回来，按维度过滤、点开看详情。

```bash
python archive.py build                # 扫源目录，出 index.html + index.json
python archive.py edit --key owner/repo --theme "主题" --prospects "前景"
python archive.py refresh              # 抓一次现在的星数（匿名额度 60/小时）
```

打开 `index.html`：按**日期 / 风格 / 作者 / 标签 / 来源**过滤，搜名字，点开看详情。

## 维度分两类（界线很清楚）

**数据能证明的 —— 自动读，不猜：**

| 维度 | 从哪来 |
|---|---|
| 日期 | 目录名 |
| 作者 / 仓库 | payload |
| 风格 | `.card.json` 里**实际渲过的那套**（不是猜的） |
| 标签 | payload 的 topics |
| 星数 | `.card.json`（发布时）+ `refresh`（现在 → 增星） |
| 来源 | `stats_fetched_at`（有 / 无） |
| 适配 | `for_who`（适合谁）+ 实际风格 |

**要人判断的 —— 可编辑字段，工具不编：**

| 维度 | 怎么填 |
|---|---|
| 主题 | `archive.py edit --key … --theme "…"` |
| 发展前景 | `archive.py edit --key … --prospects "…"` |

`build` 永远不会覆盖这两个字段（`index.json` 的 `overlay` 分开放着）。

## 诚实的边界

- **只收走过闸门的卡**（有 `.card.json` 的）。没走 `card_build` 的卡进不来 —— 想收，
  先把那张卡过一遍闸门。
- `refresh` 走匿名额度（60 次/小时），抓不到就留空，**不猜数字**。
- 图片用 `file://` 打开，**只在本地看**（卡片 PNG 不进这个仓库）。
- 星数「增」= 现在 − 发布时；发布前的历史卡没有 `stats_fetched_at`，来源一栏会如实写「无来源」。

## 自检

```bash
python archive.py --selftest   # 9 条：读卡/写 HTML/字段齐/日期/人工字段不被覆盖/坏档案跳过
```
