import json
from database.db import get_connection
from datetime import datetime, timedelta


class WeatherRepository:
    def insert(self, dt, city, **kw):
        conn = get_connection()
        c = conn.cursor()
        c.execute(
            """INSERT IGNORE INTO weather_data
               (datetime, city, temperature, humidity, apparent_temp,
                wind_speed, wind_direction, solar_rad, dni, precipitation)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (dt, city,
             kw.get("temperature"), kw.get("humidity"), kw.get("apparent_temp"),
             kw.get("wind_speed"), kw.get("wind_direction"),
             kw.get("ghi"), kw.get("dni"), kw.get("precipitation"))
        )
        conn.commit()
        conn.close()

    def get_latest(self, city=None):
        """获取最新天气记录,可按城市过滤"""
        conn = get_connection()
        c = conn.cursor(dictionary=True)
        if city:
            c.execute(
                "SELECT * FROM weather_data WHERE city=%s ORDER BY datetime DESC LIMIT 1",
                (city,)
            )
        else:
            c.execute("SELECT * FROM weather_data ORDER BY datetime DESC LIMIT 1")
        row = c.fetchone()
        conn.close()
        return row


class ElectricityRepository:
    def insert(self, dt, province, **kw):
        conn = get_connection()
        c = conn.cursor()
        c.execute(
            """INSERT IGNORE INTO electricity_data
               (datetime, province, load_mw, price, day_ahead_price,
                electricity_consumption, commercial_consumption, factory_consumption,
                tie_line_mw, declared_load,
                maintenance_capacity_mw, maintenance_count)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (dt, province,
             kw.get("load_mw"), kw.get("price"), kw.get("day_ahead_price"),
             kw.get("electricity_consumption"), kw.get("commercial_consumption"),
             kw.get("factory_consumption"), kw.get("tie_line_mw"), kw.get("declared_load"),
             kw.get("maintenance_capacity_mw"), kw.get("maintenance_count"))
        )
        conn.commit()
        conn.close()

    def get_latest_prices(self, province, n=1):
        """获取最近的电价记录"""
        conn = get_connection()
        c = conn.cursor(dictionary=True)
        c.execute(
            """SELECT datetime, price, load_mw FROM electricity_data
               WHERE province=%s AND price IS NOT NULL
               ORDER BY datetime DESC LIMIT %s""",
            (province, n)
        )
        rows = c.fetchall()
        conn.close()
        return rows

    def get_latest_by_field(self, province, field, n=1):
        """获取某个字段的最近n条记录"""
        conn = get_connection()
        c = conn.cursor(dictionary=True)
        c.execute(
            f"""SELECT datetime, {field} FROM electricity_data
                WHERE province=%s AND {field} IS NOT NULL
                ORDER BY datetime DESC LIMIT %s""",
            (province, n)
        )
        rows = c.fetchall()
        conn.close()
        return rows


class EnergyPriceRepository:
    def insert(self, dt, carbon_price_cea=None, carbon_price_gdea=None,
               gas_price_jkm=None, gas_price_hh=None):
        conn = get_connection()
        c = conn.cursor()
        c.execute(
            """INSERT IGNORE INTO energy_prices
               (datetime, carbon_price_cea, carbon_price_gdea, gas_price_jkm, gas_price_hh)
               VALUES (%s,%s,%s,%s,%s)""",
            (dt, carbon_price_cea, carbon_price_gdea, gas_price_jkm, gas_price_hh)
        )
        conn.commit()
        conn.close()

    def get_latest(self):
        conn = get_connection()
        c = conn.cursor(dictionary=True)
        c.execute("SELECT * FROM energy_prices ORDER BY datetime DESC LIMIT 1")
        row = c.fetchone()
        conn.close()
        return row


class PredictionRepository:
    def log(self, predict_datetime, province, input_data, predicted_load, predicted_price):
        conn = get_connection()
        c = conn.cursor()
        c.execute(
            """INSERT INTO prediction_log
               (predict_datetime, province, input_data, predicted_load, predicted_price)
               VALUES (%s,%s,%s,%s,%s)""",
            (predict_datetime, province,
             json.dumps(input_data, ensure_ascii=False, default=str),
             predicted_load, predicted_price)
        )
        conn.commit()
        conn.close()


class PredictionDataRepository:
    """为预测提供数据查询"""

    def get_weather(self, province, dt_str):
        """获取指定时间最近的省级天气"""
        conn = get_connection()
        c = conn.cursor(dictionary=True)
        city = f"{province}省"
        c.execute(
            """SELECT * FROM weather_data
               WHERE city=%s AND datetime <= %s
               ORDER BY datetime DESC LIMIT 1""",
            (city, dt_str)
        )
        row = c.fetchone()
        conn.close()
        return row

    def get_energy_prices(self, dt_str):
        """获取指定时间最近的能源价格"""
        conn = get_connection()
        c = conn.cursor(dictionary=True)
        c.execute(
            """SELECT * FROM energy_prices
               WHERE datetime <= %s
               ORDER BY datetime DESC LIMIT 1""",
            (dt_str,)
        )
        row = c.fetchone()
        conn.close()
        return row

    def get_latest_electricity(self, province, dt_str, fields, n=1):
        """获取最近的电力数据(用于滞后特征)"""
        conn = get_connection()
        c = conn.cursor(dictionary=True)
        field_str = ", ".join(fields)
        c.execute(
            f"""SELECT {field_str} FROM electricity_data
                WHERE province=%s AND datetime <= %s
                ORDER BY datetime DESC LIMIT %s""",
            (province, dt_str, n)
        )
        rows = c.fetchall()
        conn.close()
        return rows

    def get_latest_electricity_by_field(self, province, field, dt_str):
        """获取某字段最近的非空值"""
        conn = get_connection()
        c = conn.cursor(dictionary=True)
        c.execute(
            f"""SELECT datetime, {field} FROM electricity_data
                WHERE province=%s AND {field} IS NOT NULL AND datetime <= %s
                ORDER BY datetime DESC LIMIT 1""",
            (province, dt_str)
        )
        row = c.fetchone()
        conn.close()
        return row
