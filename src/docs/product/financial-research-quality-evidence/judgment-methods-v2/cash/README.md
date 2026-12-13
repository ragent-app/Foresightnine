# 一般企业现金流拆解：开发验证

方法 `corporate_cash_v1`；2026-12-13。使用先前冻结的 ADP/PAYX SEC 原始 companyfacts，截止 2026-12-11，排除截止日申报。`development-results.json` 保存原始文件 SHA-256、各金额、公式、申报号和标签。无网络调用；这不是独立样本或预测验收。运行方式：

```bash
cd src/apps/api
PYTHONPATH=.:scripts .venv/bin/python scripts/validate_operating_cash_v2.py \
  "$HOME/.local/state/foresightnine/independent-adp-payx-20261213" \
  /tmp/operating-cash-development.json
PYTHONPATH=.:scripts .venv/bin/pytest -p no:cacheprovider -q tests/test_operating_cash.py
```

ADP 截至 2026-09-30 的 TTM 每股研究口径现金流由 11.2785 升至 13.0837 美元，最大贡献为经营现金流 +1.6970 美元/股；PAYX 截至 2026-08-31 的 TTM 由 5.1412 升至 5.6228 美元，最大贡献为经营现金流 +0.4934 美元/股。金额及其他贡献的精确数值、底层来源见结果文件。研究口径为经营现金流减现金资本开支，不等于可分配现金；尚未核实公司自定义自由现金流口径。未核实股本调整和管理层说明，因此未断言变化原因或未来表现。

合成测试覆盖短期历史恢复、连续历史下降、不可归因、缺字段、期间不一致及截止后修订；恢复和持续下降只作为历史观测，不证明未来和因果。营运资本现金贡献已包括在经营现金流中，未重复计入每股拆解。部分 SEC 项目缺失时保留剩余项，不把其他变化解释为特定驱动。尚未完成新公司的盲测，也未完成通过原始叙述核实的短期错位及持续恶化因果解释；这两项仍为质量缺口。
