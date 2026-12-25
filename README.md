# 电力 AI 预测服务

使用 FastAPI 和 LightGBM 训练不同国家和地区的短期电价与用电负荷模型。支持 15、30 或 60 分钟采样间隔，以及各地区的时区、币种和自定义影响因素。使用者导入自有数据，项目不提供数据集或预训练模型。

[English guide for adding regions](docs/regional-forecast.md)

## 快速开始

需要 Docker Engine 或 Docker Desktop，以及 Docker Compose v2 或更新版本。首次构建需要联网下载基础镜像和 Python 依赖。

```bash
git clone https://github.com/ciuquh/electricity-ai-public.git
cd electricity-ai-public
cp .env.example .env
```

Windows PowerShell 可用 `Copy-Item .env.example .env`。在 `.env` 中分别为 `MYSQL_ROOT_PASSWORD`、`DB_PASSWORD`、`API_KEY` 填写随机值，然后执行以下命令。命令中的 `-p electricity-ai-dev` 指定独立的 Compose 项目和数据卷。

```bash
docker compose -p electricity-ai-dev -f compose.public.yml up --build --wait
```

打开 [Swagger API 文档](http://127.0.0.1:8000/docs) 或访问 [健康检查](http://127.0.0.1:8000/health)。业务接口需要请求头 `X-API-Key`，值为 `.env` 中的 `API_KEY`。

## 添加地区、导入数据并训练

1. 将 [配置示例](config/regions.example.json) 复制到 `config/regions.local.json`，添加地区代码、IANA 时区、币种、采样间隔和影响因素。在 `.env` 设置 `REGIONS_FILE=./config/regions.local.json`，然后重新执行启动命令。
2. 准备自己的 UTF-8 CSV。`datetime` 必须带 UTC 偏移并对齐配置的时间网格。目标列可提供 `load_mw`、`price` 或两者。因素列可填温度、湿度、风光出力、燃料和碳价、跨区净输入、检修容量、当地节假日等数值。
3. 导入并按地区训练。以下命令使用示例地区 `gb`，可替换成自定义地区代码。

```bash
docker compose -p electricity-ai-dev -f compose.public.yml cp ./observations.csv api:/tmp/observations.csv
docker compose -p electricity-ai-dev -f compose.public.yml exec -T api python -m jobs.regional import --region gb /tmp/observations.csv
docker compose -p electricity-ai-dev -f compose.public.yml exec -T api python -m jobs.regional train --region gb
curl -H 'X-API-Key: YOUR_API_KEY' -H 'Content-Type: application/json' \
  -d '{"region":"gb","periods":48}' http://127.0.0.1:8000/forecast
```

训练单项可指定 `--target load_mw` 或 `--target price`。天气预报或计划检修等未来因素可提前导入，目标列留空。`GET /forecast/regions` 显示已配置的地区，`GET /forecast/models/{region}/metrics` 返回留出测试的 MAE、RMSE、WAPE 和前一天、前一周同期基线。详见 [区域预测指南](docs/regional-forecast.md)。

端口冲突时可在 `.env` 修改 `API_PUBLIC_PORT`。可运行 `docker compose -p electricity-ai-dev -f compose.public.yml down` 停止服务，数据卷会保留。

## 广东和海南旧版接口

既有 `/predict/*` 接口继续可用。可在独立演示库内用 `python -m jobs.seed_demo` 临时生成测试记录，再用 `python -m ml.train` 训练旧版模型。新增地区使用 `/forecast` 接口。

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
