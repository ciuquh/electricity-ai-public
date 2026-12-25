# 电力 AI 预测服务

使用 FastAPI 和 LightGBM 对广东、海南的电价与用电负荷做短期预测。支持单点、单日和日期范围查询，可按 15 分钟或 60 分钟返回结果。项目包含 MySQL 数据结构、模型训练入口，以及可选的知识库检索和 Dify 接入示例。

## 快速开始

需要 Docker Engine 或 Docker Desktop，以及 Docker Compose v2 或更新版本。首次构建需要联网下载基础镜像和 Python 依赖。

```bash
git clone https://github.com/ciuquh/electricity-ai-public.git
cd electricity-ai
cp .env.example .env
```

Windows PowerShell 可用 `Copy-Item .env.example .env`。在 `.env` 中分别为 `MYSQL_ROOT_PASSWORD`、`DB_PASSWORD`、`API_KEY` 填写随机值，然后执行以下命令。命令中的 `-p electricity-ai-dev` 指定独立的 Compose 项目和数据卷。

```bash
docker compose -p electricity-ai-dev -f compose.public.yml up --build --wait
docker compose -p electricity-ai-dev -f compose.public.yml exec -T api python -m jobs.seed_demo
```

打开 [Swagger API 文档](http://127.0.0.1:8000/docs) 或访问 [健康检查](http://127.0.0.1:8000/health)。业务接口需要请求头 `X-API-Key`，值为 `.env` 中的 `API_KEY`。

```bash
curl -H 'X-API-Key: YOUR_API_KEY' http://127.0.0.1:8000/electricity/latest
curl -H 'X-API-Key: YOUR_API_KEY' -H 'Content-Type: application/json' \
  -d '{"date":"yesterday","province":"广东","detail_level":"full"}' \
  http://127.0.0.1:8000/predict/day
```

示例脚本生成最近 14 天的两省合成记录，第二个请求会返回昨天的 96 个示例数据点。请在独立的演示库中运行脚本。端口冲突时可在 `.env` 修改 `API_PUBLIC_PORT`。停止服务可运行 `docker compose -p electricity-ai-dev -f compose.public.yml down`，数据卷会保留。

## 训练和预测

初始化数据库并写入示例数据后，可在容器内训练模型并查询状态。

```bash
docker compose -p electricity-ai-dev -f compose.public.yml exec -T api python -m ml.train
curl -H 'X-API-Key: YOUR_API_KEY' http://127.0.0.1:8000/predict/models/status
curl -H 'X-API-Key: YOUR_API_KEY' -H 'Content-Type: application/json' \
  -d '{"province":"广东","detail_level":"standard"}' \
  http://127.0.0.1:8000/predict/tomorrow
```

每个省份分别训练电价和负荷模型，模型及指标写入模型数据卷。重新训练后用 `docker compose -p electricity-ai-dev -f compose.public.yml restart api` 清除 API 进程内的旧模型缓存。未来日期预测优先读取 Open-Meteo 天气预报，连接失败时可使用库中最近的省级天气。合成数据和由此训练的模型仅用于验证流程。

用真实数据时，参考 [MySQL 数据结构](database/schema.sql) 和 [训练查询](ml/train.py) 导入有授权的历史记录。电力数据应持续覆盖 15 分钟时间点，省份为 `广东` 或 `海南`。天气表的省级记录使用 `广东省` 或 `海南省`，以时间与电力数据关联。至少覆盖 7 天的滞后窗口，并留出更多时间用于训练和验证。Excel 上传接口将文件存入上传卷，数据清洗与入库由部署者完成。

## 可选功能

- **数据采集**。在 Python 3.11 环境执行 `python -m pip install -r requirements.txt`，将 `API_KEY` 和 `API_URL` 导出为当前进程的环境变量，然后运行 `python -m jobs.update_weather` 或 `python -m jobs.update_energy_prices`。任务依赖外部数据源的可用性。
- **知识库**。在 `.env` 设置 `REQUIREMENTS=requirements.txt` 后重建容器，再用 `docker compose -p electricity-ai-dev -f compose.public.yml cp ./documents/. api:/app/rag/documents/` 拷入自有 PDF 或 DOCX。运行 `docker compose -p electricity-ai-dev -f compose.public.yml exec -T api python -m rag.ingest` 建立索引，可通过 `POST /rag/search` 查询。首次运行需要下载或提供嵌入模型。
- **Dify**。可将 [OpenAPI 工具定义](dify_openapi_schema.json) 导入 API 工具并配置 `X-API-Key`，按实际网络修改工具的服务地址。[应用 DSL](dify_app_dsl.yml) 需要已运行的 Dify 和 Ollama 模型。示例 Compose 将 API 绑定到本机回环地址，跨主机或跨容器集成时需单独配置网络。

## 项目结构

| 路径 | 内容 |
| --- | --- |
| `api/` | HTTP 接口、数据上传和请求结构 |
| `config/` | 环境变量和模型特征 |
| `database/` | MySQL 表结构和访问代码 |
| `ml/` | 模型训练和预测 |
| `jobs/` | 示例数据和数据采集任务 |
| `rag/` | 文档索引和向量检索 |
| `tests/` | 端到端 API 冒烟检查 |

本地验证与提交方式见 [贡献指南](CONTRIBUTING.md)。
