import os
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from api.routes import predict, weather, electricity, energy, forecast
from config.config import API_KEY, API_HOST, API_PORT

app = FastAPI(
    title="电力AI预测服务",
    description="跨地区电价和电力负荷预测",
    version="1.0.0",
)

# CORS - 生产环境应限定来源,此处保留 * 仅供内网部署使用
ALLOWED_ORIGINS = os.environ.get("CORS_ORIGINS", "*").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============ API Key 鉴权中间件 ============
# 生产环境必须设置 API_KEY,所有 /predict /weather /electricity /energy /rag 接口需带 X-API-Key
# /health /docs /openapi.json 不拦截,便于健康检查和接口调试
@app.middleware("http")
async def verify_api_key(request: Request, call_next):
    if not API_KEY:
        # 未设置密钥,本地开发模式放行
        return await call_next(request)

    path = request.url.path
    # 白名单路径
    if path in ("/", "/health") or path.startswith("/docs") or path.startswith("/openapi"):
        return await call_next(request)

    provided = request.headers.get("X-API-Key", "")
    if provided != API_KEY:
        return JSONResponse(
            status_code=401,
            content={"detail": "无效或缺失的 API Key,请在请求头携带 X-API-Key"}
        )
    return await call_next(request)

app.include_router(forecast.router, prefix="/forecast", tags=["区域电力预测"])
app.include_router(predict.router, prefix="/predict", tags=["预测"])
app.include_router(weather.router, prefix="/weather", tags=["天气"])
app.include_router(electricity.router, prefix="/electricity", tags=["电力"])
app.include_router(energy.router, prefix="/energy", tags=["能源"])

# upload 模块需要 python-multipart,缺失时跳过 (不影响预测功能)
try:
    from api.routes import upload
    app.include_router(upload.router, prefix="/upload", tags=["数据上传"])
except Exception as e:
    print(f"[跳过] 数据上传模块加载失败(需 python-multipart,不影响预测功能): {e}")

# rag模块需要从HuggingFace下载模型, 网络不通或依赖缺失时跳过
try:
    from api.routes import rag
    app.include_router(rag.router, prefix="/rag", tags=["知识库"])
except Exception as e:
    print(f"[跳过] RAG知识库模块加载失败(不影响预测功能): {e}")


@app.get("/")
def root():
    return {
        "service": "电力AI预测服务",
        "docs": "/docs",
        "openapi": "/openapi.json",
        "endpoints": {
            "预测单点": "POST /predict/single",
            "预测一天": "POST /predict/day",
            "预测范围": "POST /predict/range",
            "模型状态": "GET /predict/models/status",
            "数据上传": "POST /upload/excel",
            "健康检查": "GET /health",
        }
    }


@app.get("/health")
def health():
    return {"status": "ok"}
