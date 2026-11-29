# 纸浆泵振动异常复测

浆线设备员使用本工程处理纸浆循环泵。模型输出偏离健康群（分），再结合现场证据决定本班资源去向。

## 运行

```sh
docker compose up --build -d
docker compose exec -T app pytest -q
docker compose exec -T app python -m pump_watch.cli audit
docker compose exec -T app python -m pump_watch.cli preview
docker compose exec -T app python -m pump_watch.cli export
```

提供 CLI 和 HTTP API。 接口说明见 `/docs`。Docker 以外可安装 `requirements.txt` 并设置 `PYTHONPATH=src`。不联网下载模型或样本。演练样本由确定性程序合成，与任何真实客户、资产和生产记录无关。

## 交班

- 低负荷停机边缘读数转复采。
- 同回路不能同时停泵，备用机计入约束。
- 跨班续签：已开工停泵继续占本班名额并封锁同回路；已签发未开工单预留名额，重算分数后仅以 `renewal.advice` 提示换单依据，不自动改派。迟到实绩不改写原班快照，成熟后的班次重训重算。
- 在预览中检查复核卡、模型留出验证和已安排数量。签发须传该预览指纹以及当前签发指纹。重复签发回读原凭证，旧版本与并行写入发生冲突时保留最新记录。
- `GET /api/profile` 查看隔离记录，`GET /api/model/audit` 查看训练与留出验证，`GET /api/tickets/{ticket}` 回查观测源。`GET /api/plan` 预览，`POST /api/plan/renew` 续签预览，`POST /api/plan/issue` 签发（携带 `carried_work` 即续签签发）。`GET /api/export` 下载清单，`GET /api/compare?capacity=0` 回读额度变更在各区域的调入调出。单据依据显示测量扰动对预测的影响。

[业务契约](docs/SPEC.md) · [模块与测试](docs/DEPTH.md) · [交班与回放](docs/OPERATIONS.md)
