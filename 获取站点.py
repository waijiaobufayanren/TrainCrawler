import requests
import json
import re
import os

STATION_URL = "https://kyfw.12306.cn/otn/resources/js/framework/station_name.js?station_version=1.9400"
OUTPUT_FILE = os.path.join(os.path.dirname(__file__), "city_data.json")


def download_stations():
    print("正在下载全国站点数据...")
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    }
    resp = requests.get(STATION_URL, headers=headers, timeout=15)
    resp.encoding = "utf-8"

    raw = resp.text
    var_match = re.search(r"var\s+station_names\s*=\s*'(.+?)'", raw, re.DOTALL)
    if not var_match:
        var_match = re.search(r"'([^']*)'", raw)
    if not var_match:
        raise ValueError("无法从返回内容中提取站点数据")

    data_str = var_match.group(1)
    parts = data_str.split("@")

    stations = {}
    for item in parts:
        if not item.strip():
            continue
        fields = item.split("|")
        if len(fields) < 3:
            continue
        short_name = fields[1]
        code = fields[2]
        full_name = fields[1]
        stations[short_name] = code

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(stations, f, ensure_ascii=False, indent=1)

    print(f"站点数据保存完成，共 {len(stations)} 个站点 -> {OUTPUT_FILE}")
    return stations


if __name__ == "__main__":
    download_stations()
