# altstore-sources

两个 AltStore 订阅源去重合并后的结果，每天自动更新。

## 订阅地址

在 AltStore / SideStore / LiveContainer 里添加订阅源：

```
https://raw.githubusercontent.com/ucoooa/altstore-sources/main/apps.json
```

## 合并来源

- `ucuw/rules` 的 `apps.json`
- `bebound/AltGallery` 的 `all-apps-proxy.json`

## 合并规则

- 按 `bundleIdentifier` 去重，同一应用合并双方的版本历史，保留最新版本
- 顶层的 `version` / `versionDate` / `downloadURL` 等字段按最新版本补齐
- `news` 沿用 AltGallery 的内容

## 自动更新

`.github/workflows/update.yml` 每天 02:00 UTC（北京时间 10:00）运行 `merge.py`
重新拉取两个上游并重新合并，有变化就自动提交。也可以在 Actions 页面手动点
**Run workflow** 立即更新。
