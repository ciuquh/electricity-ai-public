import sys
sys.stdout.reconfigure(encoding="utf-8")
import argparse
from database.db import get_connection


def query(province, start=None, end=None, limit=10, stats=False):
    conn = get_connection()
    c = conn.cursor(dictionary=True)

    # 拼接时间范围条件
    where = "city = %s"
    params = [province]
    if start:
        where += " AND datetime >= %s"
        params.append(start)
    if end:
        where += " AND datetime <= %s"
        params.append(end)

    if stats:
        # 统计：平均/最高/最低温度、平均湿度、总降水
        c.execute(
            f"""SELECT COUNT(*) AS 条数,
                       ROUND(AVG(temperature),2) AS 平均温度,
                       MAX(temperature) AS 最高温度,
                       MIN(temperature) AS 最低温度,
                       ROUND(AVG(humidity),2) AS 平均湿度,
                       ROUND(AVG(wind_speed),2) AS 平均风速,
                       ROUND(SUM(precipitation),2) AS 总降水
                FROM weather_data WHERE {where}""",
            params,
        )
        row = c.fetchone()
        print(f"=== {province} 统计 ===")
        for k, v in row.items():
            print(f"  {k}: {v}")
    else:
        # 明细：按时间倒序取最近 limit 条
        c.execute(
            f"""SELECT datetime, temperature, humidity, apparent_temp,
                       wind_speed, solar_rad, precipitation
                FROM weather_data WHERE {where}
                ORDER BY datetime DESC LIMIT %s""",
            params + [limit],
        ) 
        rows = c.fetchall()
        print(f"=== {province} 最近 {len(rows)} 条 ===")
        for r in rows:
            print(f"  {r['datetime']} | 温度 {r['temperature']}℃ | 湿度 {r['humidity']}% "
                  f"| 体感 {r['apparent_temp']}℃ | 风速 {r['wind_speed']} | 降水 {r['precipitation']}")

    conn.close()


def main():
    parser = argparse.ArgumentParser(description="查询省级/城市天气数据")
    parser.add_argument("province", help="省份或城市名，如 广东省 / 海南省 / 广州")
    parser.add_argument("--start", help="起始时间 如 2026-06-01")
    parser.add_argument("--end", help="结束时间 如 2026-06-30")
    parser.add_argument("--limit", type=int, default=10, help="明细返回条数，默认10")
    parser.add_argument("--stats", action="store_true", help="只看统计（平均/最高/最低）")
    args = parser.parse_args()

    query(args.province, args.start, args.end, args.limit, args.stats)


if __name__ == "__main__":
    main()
