# 补充普通股每股宣告股息证据

2026 年 12 月 12 日。适用于[持续研究可靠性方案](continuous-research-reliability-proposal-2026-12-12.md)的企业估值路径。现有 SEC 结构化宣告额继续有效。通过[本地打包脚本](../../apps/api/scripts/pack_dividend_evidence.py)可将已获准的资料加入[证据核对](../../apps/api/app/research_declaration_evidence.py)。默认没有补充包。此能力不自动发现公告，不会发起网络请求，不会注册来源或修改账户权限。

## 使用范围与输入

由负责数据接入的人在仓库外准备一个私有目录，保存 UTF-8 正文和 `manifest.json`。上线前独立核对发行人与证券、官方域名、文件与受理时点，以及采集、推理使用、保存、显示和导出各项授权。只有得到相应授权的资料可以进入输入目录。清单是服务端配置，不能由研究提问、网页正文、搜索摘要或用户传入的 URL 设置。域名校验和摘要校验能检查资料是否与清单一致，不能独立证明来源真实或使用许可有效。

| 材料 | 清单中的 kind | 识别条件 |
| --- | --- | --- |
| 发行人董事会公告 | `issuer_release` | 在已核对的官方域名发布，正文为当次明确宣告或提高季度股息的英文声明。未单列其他日期时，仅在确认公告为宣告当日发布后按公告日记入 |
| SEC 申报正文 | `sec_filing` | 8-K、10-Q、10-K 及对应修订表，校验 CIK、申报号、SEC 归档路径。正文有明确关联到董事会决定的宣告日期 |
| SEC 附件 | `sec_exhibit` | 同上，使用附件自己的原文链接与摘要。只有标题日期、支付日期或文件受理时间不足以确定宣告日 |

输入可使用原始 HTML 或留有来源定位的纯文本。PDF 须先在获准的流程中抽取英文正文，保留原件与转换记录。摘要按实际输入的原始字节计算，包含换行。不要对原文做手工重述，不要把预期金额当输入。敏感标识、访问令牌和查询串不能写入 URL。清单中的路径均相对清单所在目录，禁止父目录穿越或指向目录外的链接。

## 清单示意

以下为虚构示例，替换路径、授权范围、发行人、来源、日期和摘要后使用。可用 `sha256sum` 核对已归档的正文文件。清单中的摘要应来自经过核验的采集记录。

```json
{
  "issuers": [
    {
      "cik": "0000000123",
      "symbol": "EXAMPLE",
      "account_id": "example-account",
      "allowed_hosts": ["ir.example.org"],
      "split_basis": "unadjusted",
      "currency": "USD",
      "share_class": "common",
      "permissions": {"use": true, "store": true, "display": true, "export": false},
      "documents": [
        {
          "kind": "issuer_release",
          "url": "https://ir.example.org/news/2025-02-20",
          "published_at": "2025-02-20",
          "text_path": "captures/board.html",
          "sha256": "<64 位小写十六进制摘要>"
        },
        {
          "kind": "sec_exhibit",
          "form": "8-K",
          "accession": "0000000123-25-000021",
          "url": "https://www.sec.gov/Archives/edgar/data/123/000000012325000021/ex99.htm",
          "published_at": "2025-04-30T16:10:00-04:00",
          "text_path": "captures/ex99.htm",
          "sha256": "<64 位小写十六进制摘要>"
        }
      ]
    }
  ]
}
```

- 每个发行人须明确指定一个账户，或在已核实允许全服务共享的公开材料上省略 `account_id` 并设置 `shared_public` 为 `true`。同一公司和证券不能混用共享与账户专属配置。私有清单、原文及生成文件均不得进版本库。
- `allowed_hosts` 是发行人站点的精确小写主机名列表，不接受通配符。仅有 SEC 文档时可省略。SEC 来源须使用官方 HTTPS 归档直链。文件只支持美元普通股、未复权，来源单位或拆股无法确认时保留缺口。
- 只有 `use`、`store`、`display` 都明确为真才可处理，同时须显式声明 `export`。单份材料可用完整的 `permissions` 收紧导出范围。任何一份参与的证据禁止导出时，相关研究版本也禁止导出。行情和其他来源的限制继续独立生效。
- `published_at` 必须是真实公开时点。支持带时区的 ISO 时间戳，只有日期时从次日开始使用。同一份公告较晚被补录也不能提前引入当时尚未公开的信息。若无法确认宣告日期或发布时间，则不纳入。
- 清单可以只有部分季度。打包成功仅代表输入校验通过，不能据此认定四季完整。当前支持明确的英文季度现金股息形式，其他语言、含糊文本、多股类、月度派息或复杂例外继续待核实。

## 构建和启用

在可信 API 环境的 `src/apps/api` 下执行，示例使用已有的外部私有目录。打包时只读取清单和列出的文件。

```bash
capture="$HOME/.local/state/foresightnine/dividend-capture"
.venv/bin/python -m scripts.pack_dividend_evidence "$capture/manifest.json" --check-only
.venv/bin/python -m scripts.pack_dividend_evidence "$capture/manifest.json" "$capture/evidence-v1.json"
```

校验成功返回 0 并显示发行人与文件数量。输出为新的私有文件，权限 0600，不覆盖已存在的包。命令不显示正文、账户、路径或凭据。需要启用时，在目标 API 进程的受控环境中设置 `FORESIGHTNINE_DIVIDEND_EVIDENCE_FILE` 为包的绝对路径。容器部署时使用只读挂载并填写容器内路径。确保读取权限属于相应服务身份。取消该环境变量后，新研究恢复仅依赖原有来源。配置变更按服务已有方式生效，不会自动改写已保存的历史版本。

## 更正与核验

1. 为更正公告建立新文件，保留原文件和清单行。在新行增加 `supersedes_sha256`，值为被更正文件的摘要。要求同一发行人、同一宣告日、同类股息，且更正公开日期晚于原日期。当前同日更正无法在本路径自动替换。保留冲突并另行核查。
2. 更正正文必须能够单独证实原宣告日及新金额。若仅仅是不同页面重复转载，保留一份授权原件即可。不同资料间相互矛盾且无法确认更正关系时，暂停计算相关字段。
3. 构建新版本的证据包，再在独立账户核对原截至时点和后续时点。时点早于更正的原判断保持原始依据。补证完整时，在 `metric_provenance.dividends_per_share_annual_usd` 检查公式、原始合计和 `events_json`。每笔有原文哈希、来源、可见正文归一化字符位置、宣告日、公开时点、金额、币种、支付及登记等可核实日期。归一化位置用于辅助定位，原文复核以摘要对应的私有归档为准。
4. 每期先核对 SEC 结构化普通股宣告额和公告，不重复累加。按四个连续财季计算，最后统一按美分取整。特别股息、期后新宣告和被更正的事件分别标记。已支付金额不能代替已宣告金额。证据不足时检查 `dividend_evidence_pending` 与 `open_gaps`。不得通过填零或简单年化消除缺口。

## 故障处理

| 现象或代码 | 操作 |
| --- | --- |
| `permission_denied`、`permission_escalation`、`ambiguous_scope` | 回到来源授权和账户范围核对。材料不获许可就从输入中移除 |
| `invalid_origin_or_basis`、`invalid_capture_path` | 核对发行人、SEC 归档路径、实际文件位置、币种及复权口径 |
| `digest_mismatch`、`duplicate_document` | 比对采集记录与实际字节，包括换行。相同内容保留一份原件 |
| `no_verifiable_declaration`、`invalid_declaration` | 回查原文和日期，支付、预测或无明示宣告日的 SEC 资料不参与估值。保留未支持的样式供后续评估 |
| `missing_or_forked_revision`、`mismatched_revision` | 核查是否有遗漏的原始文件、错误日期或多个改写同一事件的分支 |
| `declaration_evidence_unverified` 或来源缺失 | 检查服务进程读取权限、包版本、CIK 和代码，以及 SEC 经营数据能否还原连续财季。已有独立可核实的 SEC 事实仍可用 |
| `declaration_missing`、`declaration_inconsistent_sources` 等 | 查对应财季的明细、宣告口径、特别分红与修订。未查明之前保持待核实 |

验收用例见[打包工具测试](../../apps/api/tests/test_pack_dividend_evidence.py)和[宣告事件计算测试](../../apps/api/tests/test_research_declaration_evidence.py)。
