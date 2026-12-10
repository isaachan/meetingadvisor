# loadtest 计划脚本（待实现）

本目录用于压测编排脚本。**当前为占位文档，脚本尚未实现**（本轮只做方案与文档）。
完整设计见 [../README.md](../README.md)；脚本清单与职责见其 §12。

实现时约定：

- 本模块自带独立 `pyproject.toml` 与 venv，遵循仓库"模块独立"原则，不 import 服务端源码；回放直接复用 client 的 `recorder.uplink.SourceUplink` 协议行为或按其契约重写。
- 所有产物（`data/`、`reports/`）本地留存，不入 Git、不写生产。
- 只连 bench 的假 auth/假日历/假 bot，不触碰真实飞书/OAuth。
