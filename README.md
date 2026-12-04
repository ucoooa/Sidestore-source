# altstore-sources

ucoooa 自行维护的 SideStore 订阅源（AltStore 格式）：每个应用直接从其 GitHub 仓库的最新
release 拉取，有多个商店分包时取 SideStore 版，不依赖其他订阅源，每天自动检查更新。

## 订阅地址

在 AltStore / SideStore / LiveContainer 里添加订阅源：

```
https://raw.githubusercontent.com/ucoooa/altstore-sources/main/apps.json
```

## 工作方式

- `build_source.py` 读取仓库里的 `apps.json`，按每个应用现有的下载地址
  找到对应的 GitHub 仓库，查询最新 release。
- 有新版本时，把新版本的下载地址、大小、发布时间写进去，旧版本保留在
  版本历史里；应用介绍、图标、最低系统版本沿用原来的。
- 同一个 release 里有多个 IPA 时，按原来那个文件的命名规律挑选
  （比如只换 lite 版、不换完整版）。
- 有些仓库的 tag 命名不规则、或者 release 里没有 IPA、或者仓库找不到了，
  那个应用就保持原样，等下次再试。

## 自动更新

`.github/workflows/update.yml` 每天 02:00 UTC（北京时间 10:00）运行
`build_source.py`，有变化就自动提交。也可以在 Actions 页面手动点
**Run workflow** 立即更新。
