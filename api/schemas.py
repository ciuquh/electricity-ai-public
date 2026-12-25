from pydantic import BaseModel
from typing import Optional, List


# ============ 预测请求 ============

class PredictSingleIn(BaseModel):
    """单点预测: 指定日期+时间(15分钟粒度)"""
    datetime: str           # 2026-07-16 14:30 或 明天 14:30
    province: str = "广东"   # 广东 / 海南


class PredictDayIn(BaseModel):
    """单天预测: 96个点(15分钟)或24个点(60分钟)"""
    date: str               # 2026-07-16 或 明天 或 后天
    province: str = "广东"
    interval: int = 15       # 粒度: 15 或 60 (分钟)
    detail_level: str = "summary"  # summary(8点) / standard(24点) / full(96点)


class PredictRangeIn(BaseModel):
    """日期范围预测: 从start_date到end_date, 每天按interval粒度"""
    start_date: str         # 2026-07-16 或 明天
    end_date: str           # 2026-07-20 或 后天
    province: str = "广东"
    interval: int = 15       # 粒度: 15 或 60 (分钟)
    detail_level: str = "summary"  # summary(8点) / standard(24点) / full(96点)


class PredictTomorrowIn(BaseModel):
    """明天预测: 无需传日期, 自动预测明天"""
    province: str = "广东"
    interval: int = 15       # 粒度: 15 或 60 (分钟)
    detail_level: str = "summary"  # summary(8点) / standard(24点) / full(96点)


# ============ 数据写入 ============

class WeatherIn(BaseModel):
    datetime: str
    city: str
    temperature: float = None
    humidity: float = None
    apparent_temp: float = None
    wind_speed: float = None
    wind_direction: float = None
    ghi: float = None
    dni: float = None
    precipitation: float = None


class EnergyPriceIn(BaseModel):
    datetime: str
    carbon_price_cea: float = None
    carbon_price_gdea: float = None
    gas_price_jkm: float = None
    gas_price_hh: float = None
