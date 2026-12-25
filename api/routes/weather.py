from fastapi import APIRouter, Query
from api.schemas import WeatherIn
from database.repository import WeatherRepository

router = APIRouter()
repo = WeatherRepository()

@router.post("/add")
def add_weather(data: WeatherIn):
    repo.insert(
        dt=data.datetime, city=data.city, temperature=data.temperature,
        humidity=data.humidity, apparent_temp=data.apparent_temp,
        wind_speed=data.wind_speed, wind_direction=data.wind_direction,
        ghi=data.ghi, dni=data.dni, precipitation=data.precipitation
    )
    return {"status": "ok"}

@router.get("/latest")
def latest_weather(city: str = Query(None)):
    return repo.get_latest(city)