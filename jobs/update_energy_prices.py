# 定时更新碳价和天然气价格 (国内版)
# =================================
# 数据源:
#   - GDEA碳价: akshare energy_carbon_gz (广东碳市场, 元/吨)
#   - CEA碳价: 爬取tanpaifang.com (全国碳市场, 元/吨)
#   - JKM天然气: yfinance JKM=F (亚洲LNG, USD/MMBtu)
#   - HH天然气: yfinance NG=F (Henry Hub, USD/MMBtu)
#
# Windows: schtasks /create /tn "更新能源价格" /tr "python D:\\ai_project\\jobs\\update_energy_prices.py" /sc minute /mo 15 /f
# Linux  : */15 * * * * cd /app && python -m jobs.update_energy_prices
import sys
sys.stdout.reconfigure(encoding="utf-8")

import requests
import re
import yfinance as yf
import akshare as ak
import pandas as pd
from datetime import datetime
from bs4 import BeautifulSoup
from config.config import API_URL, API_KEY

LOCAL_API = API_URL
HEADERS = {"X-API-Key": API_KEY} if API_KEY else {}

# Yahoo Finance tickers
YF_TICKERS = {
    "JKM=F": "gas_price_jkm",    # 亚洲LNG基准 USD/MMBtu
    "NG=F":  "gas_price_hh",     # Henry Hub天然气 USD/MMBtu
}


def fetch_yfinance_price(ticker_symbol):
    try:
        # 方法1: fast_info
        info = yf.Ticker(ticker_symbol).fast_info
        price = info.last_price
        if price and price > 0:
            return round(float(price), 4)
        # 方法2: download最近1天
        hist = yf.download(ticker_symbol, period="5d", progress=False)
        if len(hist) > 0:
            close = hist["Close"].iloc[-1]
            # 处理MultiIndex
            if hasattr(close, 'item'):
                close = close.item()
            elif hasattr(close, 'iloc'):
                close = close.iloc[-1]
            if pd.notna(close) and float(close) > 0:
                return round(float(close), 4)
    except Exception as e:
        print(f"  {ticker_symbol} 获取失败: {e}")
    return None


def fetch_gdea_price():
    # 从akshare获取广东GDEA碳价
    try:
        df = ak.energy_carbon_gz()
        df['日期'] = pd.to_datetime(df['日期'])
        latest = df.sort_values('日期').iloc[-1]
        price = float(latest['收盘价'])
        date = latest['日期'].strftime('%Y-%m-%d')
        print(f"  GDEA ({date}): {price:.2f} 元/吨")
        return price
    except Exception as e:
        print(f"  GDEA获取失败: {e}")
    return None


def fetch_cea_price():
    # 从tanpaifang.com爬取全国CEA碳价
    try:
        import os
        # 清除代理环境变量
        for key in ['http_proxy', 'https_proxy', 'HTTP_PROXY', 'HTTPS_PROXY']:
            os.environ.pop(key, None)

        url = "http://www.tanpaifang.com/tanshichang/"
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
        proxies = {'http': None, 'https': None}
        res = requests.get(url, headers=headers, timeout=15, proxies=proxies)
        res.encoding = 'utf-8'

        # 提取最新的收盘价
        matches = re.findall(r'收盘价([\d.]+)元/吨', res.text)
        if matches:
            price = float(matches[0])
            print(f"  CEA: {price:.2f} 元/吨")
            return price
    except Exception as e:
        print(f"  CEA爬取失败: {e}")
    return None


def update():
    now = datetime.now().strftime("%Y-%m-%d %H:%M:00")
    print(f"[{now}] 开始获取能源价格...")

    payload = {"datetime": now}

    # 1. yfinance天然气
    for ticker, field in YF_TICKERS.items():
        price = fetch_yfinance_price(ticker)
        if price is not None:
            payload[field] = price
            print(f"  {ticker:10s} → {field}: {price}")

    # 2. GDEA碳价
    gdea = fetch_gdea_price()
    if gdea is not None:
        payload["carbon_price_gdea"] = gdea

    # 3. CEA碳价
    cea = fetch_cea_price()
    if cea is not None:
        payload["carbon_price_cea"] = cea

    # POST到本地API
    try:
        res = requests.post(f"{LOCAL_API}/energy/add", json=payload, headers=HEADERS, timeout=10)
        result = res.json()
        print(f"  API写入: {result}")
    except Exception as e:
        print(f"  API写入失败 (FastAPI是否在运行? API_KEY是否一致?): {e}")

    print(f"[{now}] 完成\n")


if __name__ == "__main__":
    update()
