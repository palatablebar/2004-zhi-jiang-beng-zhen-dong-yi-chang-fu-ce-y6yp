# 纸浆泵振动异常复测交班手册

先检查本班交接时点和接收单。`profile` 会显示排除原因。需要用自己的证据离线回放时，先按 `sample_data/shift.json` 结构准备文件，再运行 `python -m pump_watch.cli --file 交班.json preview`。实绩和确认时间一同填入，未确认项两者保持为空。

| 现象 | 值班动作 |
| --- | --- |
| 新作业区或异常量程 | 先核验测点与仪器，再登记正确的收单记录 |
| 同修订冲突 | 查原件并提交新修订，两份冲突记录均不能直接选用 |
| 没有可签发作业 | 检查组合完整性及剩余资源，保留既有签发 |
| 签发冲突 | 重读当前签发与预览，再基于该指纹交班 |

回看历史使用 `history` 和 `receipt` 子命令。HTTP 端可用 `GET /api/receipts?after=序号` 分页。SQLite 数据文件随 Compose 命名卷保存，重启后仍可回查。

## 跨班续签

上一班已签发的工作通过 `carried_work` 带入续签预览，每项含 `ticket`、`group`、`status`（`in_progress` 已开工 / `issued_not_started` 已签发未开工）、`units`，未开工单还须带原凭证 `receipt`。

```sh
python -m pump_watch.cli renew --carried 续签.json
python -m pump_watch.cli issue --carried 续签.json --fingerprint 预览指纹 --operator 接班人
```

- 已开工停泵继续占用本班名额，其回路其余单据标记复核，本班不再向该回路派泵。
- 已签发未开工单从候选池预留，不参与按重算分数的重新排序；候补泵分数领先未超过稳定裕度（默认 0.05 分）时只保留，避免频繁改派。
- `renewal.advice` 逐项给出 `保留` / `建议换出`、候补泵、分数差与依据；建议不自动改派，签发仍以预览指纹为准。
- 迟到的实绩与修订不改变原班快照；到实绩确认后的班次，新截点重放会重训模型并重算各泵偏离分。
- 续签签发与普通签发共用凭证表：同一指纹重试返回原凭证，不新增记录。HTTP 端为 `POST /api/plan/renew` 与带 `carried_work` 的 `POST /api/plan/issue`。
