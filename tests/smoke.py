"""Exercise the service running against a clean database with synthetic data."""

import json
import os
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def call(path, *, key=None, payload=None):
    headers = {"X-API-Key": key} if key else {}
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode("utf-8")
    base_url = os.environ.get("SMOKE_API_URL", "http://127.0.0.1:8000")
    request = Request(base_url + path, headers=headers, data=body)
    with urlopen(request, timeout=15) as response:
        return json.load(response)


def main():
    key = os.environ["API_KEY"]
    assert call("/health") == {"status": "ok"}
    try:
        call("/electricity/latest")
    except HTTPError as error:
        assert error.code == 401
    else:
        raise AssertionError("Request without API key was accepted")

    schema = call("/openapi.json")
    assert "/predict/day" in schema["paths"]
    assert "/upload/excel" in schema["paths"]

    latest = call("/electricity/latest", key=key)
    assert latest["price"] > 0
    date = latest["datetime"][:10]
    result = call("/predict/day", key=key, payload={
        "date": date, "province": "\u5e7f\u4e1c", "detail_level": "full",
    })
    assert result["data_source"] == "数据库历史实际值", result
    assert len(result["predictions"]) == 96
    assert call("/weather/latest", key=key)["temperature"] > 0
    assert call("/energy/latest", key=key)["gas_price_jkm"] == 12


if __name__ == "__main__":
    main()
