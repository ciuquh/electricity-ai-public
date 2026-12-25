# 贡献指南

1. 从默认分支创建功能或修复分支，每个 PR 聚焦一个改动。
2. 按 [README](README.md) 启动 Compose 并生成合成数据。
3. 把 `API_KEY` 设为当前 shell 的环境变量，然后运行 `python tests/smoke.py`。自定义端口时同时设置 `SMOKE_API_URL`。
4. 提交 PR，注明改动目的、复现步骤、影响的接口及验证结果。GitHub Actions 会在全新的 MySQL 中重复运行冒烟检查。

报告问题时请附操作系统、Docker Compose 版本、接口路径和脱敏后的错误信息。示例请使用合成数据。
