from fastapi import APIRouter
from api.schemas import EnergyPriceIn
from database.repository import EnergyPriceRepository

router = APIRouter()
repo = EnergyPriceRepository()

@router.post("/add")
def add_energy_price(data: EnergyPriceIn):
    repo.insert(
        dt=data.datetime,
        carbon_price_cea=data.carbon_price_cea,
        carbon_price_gdea=data.carbon_price_gdea,
        gas_price_jkm=data.gas_price_jkm,
        gas_price_hh=data.gas_price_hh
    )
    return {"status": "ok"}

@router.get("/latest")
def latest_energy_price():
    return repo.get_latest()
