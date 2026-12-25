from fastapi import APIRouter
from database.repository import ElectricityRepository

router = APIRouter()
repo = ElectricityRepository()

@router.get("/latest")
def get_latest(province: str = "广东"):
    """获取最新电力数据"""
    rows = repo.get_latest_prices(province, n=1)
    if rows:
        return rows[0] if isinstance(rows, list) else rows
    return {"message": "no data"}
