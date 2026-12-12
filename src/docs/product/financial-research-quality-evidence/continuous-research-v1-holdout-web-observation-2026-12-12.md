# 持续研究四场景离线页面对照记录

2026-12-12，使用冻结的四场景合成数据，在本机 Chromium 中分别以 1440px 和 390px 视口渲染产品 MarkdownContent 报告组件和 ContinuousComparisonView 主题组件。两侧来自同一快照；报告是快照的 Markdown 导出，不是独立重算。没有真实用户、外部数据、产品模型调用或投资效果测试。

[逐项机器记录](continuous-research-v1-holdout-web-observation-2026-12-12.json)：四场景、两个宽度的报告和主题排序均与输入一致；报告显示引用来源 ID 和授权原文摘录，主题各引用均可打开其合成原文；均无横向溢出或浏览器脚本错误。四例均无待决定提案，检查结果为三个决定按钮均未出现；真实待决定提案的动作另见组件测试和 API 决定边界测试。合成来源没有可点击的外部原文链接，机器记录单独记录该事实。对照不证明真人能理解信息、实际核验耗时或提醒准确率。

数据输入 `continuous-research-v1-holdout-final-2026-12-12.json` SHA-256：`e9f91f912f629b71c454d496741f6cfc092f0498743ce289617f4d7c12a8fdf1`；以下仅重渲染报告生成的临时输入 SHA-256：`5bdaa84677bfbfa7f0f39f4c3b68b2085ea51b453e327a2ca6b1b001e9d687c6`。以下命令使用当前代码，重现时请使用新的输出路径，避免覆盖已有观察。其后依据[隔离阅读](continuous-research-v1-reader-2026-12-12.md)补充了导出报告的归因和期限，重新渲染会改变临时输入的校验值。原始浏览器观察与首次阅读材料保留。

```sh
cd src/apps/api
PYTHONPATH=. .venv/bin/python scripts/render_continuous_holdout.py ../../docs/product/financial-research-quality-evidence/continuous-research-v1-holdout-final-2026-12-12.json > /tmp/fn-holdout-excerpts.json
cd ../web
NODE_PATH=/home/ubuntu/.local/state/fn-reading-1212/node_modules node qa/holdout-view.cjs /tmp/fn-holdout-excerpts.json /tmp/fn-holdout-view-new.json
```
