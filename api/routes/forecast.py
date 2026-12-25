from fastapi import APIRouter, HTTPException
from pydantic import AwareDatetime, BaseModel, Field

from config.regions import regions
from ml.regional import forecast, model_path, read_model

router = APIRouter()


class ForecastRequest(BaseModel):
    region: str
    start: AwareDatetime | None = None
    periods: int = Field(default=1, ge=1, le=96)


def get_region(code: str):
    region = regions().get(code)
    if region is None:
        raise HTTPException(status_code=404, detail=f"Unknown region: {code}")
    return region


@router.get("/regions")
def list_regions():
    return {code: {**region.model_dump(), "trained": model_path(code).is_file()}
            for code, region in regions().items()}


@router.get("/models/{code}/metrics")
def metrics(code: str):
    region = get_region(code)
    try:
        return read_model(code, region)["metrics"]
    except FileNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.post("")
def predict(data: ForecastRequest):
    region = get_region(data.region)
    try:
        return forecast(data.region, region, data.start, data.periods)
    except FileNotFoundError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
