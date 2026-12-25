# Regional electricity forecasting

Bring your own observations and inputs. The service ships no datasets or trained regional models. It supports 15-, 30-, and 60-minute load and price forecasts.

## Configure a market

Copy [regions.example.json](../config/regions.example.json) to `config/regions.local.json` and add a region code with a display name, IANA time zone, three-letter currency, sampling interval, and optional numeric factors. For example:

```json
{
  "jp-kansai": {
    "name": "Kansai",
    "timezone": "Asia/Tokyo",
    "currency": "JPY",
    "interval_minutes": 30,
    "factors": ["temperature_c", "renewable_generation_mw", "fuel_price", "outage_capacity_mw", "is_holiday"]
  }
}
```

Set `REGIONS_FILE=./config/regions.local.json` in `.env` and rerun `docker compose -p electricity-ai-dev -f compose.public.yml up --build --wait`. When running Python outside Docker, use `REGION_CONFIG_FILE` to point to the configuration. Keep each region you use in the JSON file. Retrain a region after changing its configuration.

## Prepare and import your data

A UTF-8 CSV needs `datetime`, `load_mw` and/or `price`, and may include the configured factors. For example, a header could be:

```csv
datetime,load_mw,price,temperature_c,renewable_generation_mw,fuel_price,outage_capacity_mw,is_holiday
```

- Each timestamp is an interval start and must include an ISO 8601 offset or `Z`. For example, `2025-10-26T01:30:00+01:00` and `2025-10-26T01:30:00+00:00` are distinct intervals. Timestamps must align with the market's configured interval on the UTC clock.
- Set `utc_grid_offset_minutes` if records are regularly offset from UTC clock boundaries. For hourly observations that fall on `:30` UTC, set it to `30`. The default is `0`.
- Use MW for load and the configured currency per MWh for price. Negative prices are supported. Factors must be numeric and use consistent units. Possible inputs include temperature, humidity, wind, solar irradiance, fuel and carbon prices, renewable generation, scheduled outages, imports, and holiday flags. Local calendar features are calculated automatically.
- Provide at least 21 days' worth of observations per target, with sufficient coverage for day and week lags. Use more history to evaluate seasonal changes and exceptional market conditions.
- Provide factor values as they would be known at forecast time. For weather, use archived forecasts if available. An evaluation using observed weather measures performance given that weather. Leave unknown values blank. Import future schedules or weather forecasts as rows with empty target fields. Imports merge supplied fields for the same region and UTC timestamp.

```bash
docker compose -p electricity-ai-dev -f compose.public.yml cp ./observations.csv api:/tmp/observations.csv
docker compose -p electricity-ai-dev -f compose.public.yml exec -T api python -m jobs.regional import --region jp-kansai /tmp/observations.csv
docker compose -p electricity-ai-dev -f compose.public.yml exec -T api python -m jobs.regional train --region jp-kansai
```

Use `--target load_mw` or `--target price` to train a single target. Training records the model and its evaluation together. The API reads the latest saved version on request.

## Forecast and evaluate

- `GET /forecast/regions` lists configured markets and model availability.
- `POST /forecast` accepts `region`, optional offset-aware `start`, and `periods` in the market's interval. The default start is the first interval after the latest actual observation. Start within 24 hours of that observation and request at most 24 elapsed hours. The response includes local timestamps with UTC offsets and lists factors missing at any requested interval.
- `GET /forecast/models/{region}/metrics` returns the held-out scores for each trained target.

```bash
curl -H 'X-API-Key: YOUR_API_KEY' -H 'Content-Type: application/json' \
  -d '{"region":"jp-kansai","periods":48}' http://127.0.0.1:8000/forecast
```

Training, early-stopping validation, and testing use separate chronological periods of about 60%, 20% and 20%, split by UTC date. The newest load or price lag for a prediction is 24 elapsed hours old. The test period simulates rolling forecasts as earlier observations become available. LightGBM and the previous-day and previous-week same-interval baselines are scored on identical eligible test rows. The report includes MAE and RMSE in the target's units, and WAPE as a percentage of the sum of absolute actual values. An all-zero target makes WAPE undefined.

With the test Compose services running, execute `python tests/regional_e2e.py` from the repository root with `API_KEY` set in your shell. The test generates temporary synthetic observations, imports them into MySQL, trains local models, then checks the forecast and evaluation APIs. Its results apply to the simulated scenarios. Run the evaluation again using the market data you intend to forecast. On Windows, the test runner needs the Python `tzdata` package if the local Python environment lacks an IANA time-zone database.
