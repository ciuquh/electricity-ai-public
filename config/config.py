"""统一配置入口

所有可变配置(密码、路径、地址、鉴权)均走环境变量,默认值仅用于本地开发。
部署时通过 .env 或 docker-compose environment 注入。
"""
import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ============ 数据库 ============
DB_CONFIG = {
    "host": os.environ.get("DB_HOST", "localhost"),
    "port": int(os.environ.get("DB_PORT", "3306")),
    "user": os.environ.get("DB_USER", "ai_user"),
    "password": os.environ.get("DB_PASSWORD", ""),
    "database": os.environ.get("DB_NAME", "electricity_ai"),
}

# ============ 数据目录 ============
RAW_DATA_DIR = os.path.join(BASE_DIR, "data", "raw")
PROCESSED_DATA_DIR = os.path.join(BASE_DIR, "data", "processed")
MODEL_DIR = os.path.join(BASE_DIR, "data", "models")
MODEL_PATH = os.path.join(MODEL_DIR, "price_model.pkl")

# ============ RAG 配置 ============
RAG_DOC_DIR = os.environ.get("RAG_DOC_DIR", os.path.join(BASE_DIR, "rag", "documents"))
RAG_DB_DIR = os.environ.get("RAG_DB_DIR", os.path.join(BASE_DIR, "rag", "chroma_data"))
RAG_MODEL_NAME = os.environ.get("RAG_MODEL_NAME", "BAAI/bge-large-zh-v1.5")

# ============ API 服务 ============
API_HOST = os.environ.get("API_HOST", "0.0.0.0")
API_PORT = int(os.environ.get("API_PORT", "8000"))

# 鉴权: 为空则不校验(仅本地开发), 生产环境必须设置
API_KEY = os.environ.get("API_KEY", "")

# jobs 脚本调用 API 的地址 (中转机→内网服务器时改成内网IP)
API_URL = os.environ.get("API_URL", "http://localhost:8000")

# ============ 外部数据源 ============
AMAP_API_KEY = os.environ.get("AMAP_API_KEY")

CITY_LIST = [
    {"name": "海口", "lat": 20.044, "lon": 110.198},
    {"name": "三亚", "lat": 18.252, "lon": 109.512},
    {"name": "广州", "lat": 23.129, "lon": 113.264},
    {"name": "深圳", "lat": 22.543, "lon": 114.058},
    {"name": "佛山", "lat": 23.021, "lon": 113.122},
]
