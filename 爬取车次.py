import requests
import json
import os
import csv
import time
import random
from datetime import datetime, timedelta
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

BASE_DIR = os.path.dirname(__file__)
CITY_DATA = os.path.join(BASE_DIR, "city_data.json")

QUERY_URL = "https://kyfw.12306.cn/otn/leftTicket/query"
INIT_URL = "https://kyfw.12306.cn/otn/leftTicket/init?linktypeid=dc"
ROUTE_URL = "https://kyfw.12306.cn/otn/czxx/queryByTrainNo"

HUBS = [
    "北京", "上海", "广州", "深圳", "武汉", "成都", "重庆", "西安",
    "南京", "杭州", "长沙", "郑州", "济南", "天津", "沈阳", "哈尔滨",
    "昆明", "贵阳", "南宁", "兰州", "乌鲁木齐", "呼和浩特", "太原",
    "石家庄", "合肥", "福州", "厦门", "南昌", "长春", "大连",
    "青岛", "宁波", "苏州", "无锡", "常州", "徐州", "温州",
    "桂林", "拉萨", "西宁", "银川", "海口",
]


def load_stations():
    with open(CITY_DATA, "r", encoding="utf-8") as f:
        return json.load(f)


def build_headers():
    return {
        "Accept": "*/*",
        "Accept-Encoding": "gzip, deflate, br",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "Referer": "https://kyfw.12306.cn/otn/leftTicket/init?linktypeid=dc",
        "User-Agent": random.choice([
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
        ]),
        "X-Requested-With": "XMLHttpRequest",
    }


def save_progress(completed_pairs, date, failed_pairs=None):
    data = {"date": date, "pairs": [list(x) for x in completed_pairs]}
    if failed_pairs:
        data["failed"] = {str(k): v for k, v in failed_pairs.items()}
    pf = os.path.join(BASE_DIR, f"progress({date}).json")
    with open(pf, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)


def load_progress(date):
    pf = os.path.join(BASE_DIR, f"progress({date}).json")
    if os.path.exists(pf):
        with open(pf, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict) and data.get("date") == date:
                pairs = data.get("pairs", [])
                failed_raw = data.get("failed", {})
                failed = {}
                for k, v in failed_raw.items():
                    try:
                        failed[tuple(eval(k))] = v
                    except Exception:
                        pass
                return set(tuple(x) for x in pairs), failed
    return set(), {}


def init_session(session):
    print("正在初始化会话...")
    try:
        session.get(
            INIT_URL,
            headers=build_headers(),
            verify=False,
            timeout=15,
        )
        print("会话初始化成功")
    except Exception as e:
        print(f"会话初始化警告: {e}，继续尝试...")


def query_trains(session, date, from_code, to_code, retries=3):
    params = {
        "leftTicketDTO.train_date": date,
        "leftTicketDTO.from_station": from_code,
        "leftTicketDTO.to_station": to_code,
        "purpose_codes": "ADULT",
    }
    anti_crawl = False
    for attempt in range(retries):
        try:
            resp = session.get(
                QUERY_URL,
                headers=build_headers(),
                params=params,
                verify=False,
                timeout=20,
            )
            if resp.status_code == 200:
                if not resp.text.strip():
                    wait = 3 + random.random() * 5
                    print(f"    返回空内容，等待{wait:.0f}秒后重试...")
                    time.sleep(wait)
                    init_session(session)
                    continue
                try:
                    data = resp.json()
                except Exception:
                    content = resp.content[:500]
                    if content.lstrip(b'\xef\xbb\xbf').lstrip().startswith(b'<'):
                        print(f"    被反爬，重建会话后重试 {attempt+1}/{retries}")
                        session.cookies.clear()
                        anti_crawl = True
                    else:
                        snippet = resp.text[:200] if resp.text else "(空)"
                        print(f"    JSON解析失败: {snippet}")
                    wait = 3 + random.random() * 3
                    time.sleep(wait)
                    init_session(session)
                    continue
                if data.get("status") and data.get("httpstatus") == 200:
                    return data["data"]["result"]
                else:
                    return []
            elif resp.status_code in (302, 403, 429):
                wait = 10 + random.random() * 10
                print(f"    被拦截(状态码{resp.status_code})，等待{wait:.0f}秒后重试...")
                time.sleep(wait)
                session.cookies.clear()
                init_session(session)
            elif resp.status_code == 404:
                return []
            else:
                print(f"    HTTP {resp.status_code}，重试 {attempt+1}/{retries}")
                time.sleep(3)
        except requests.exceptions.SSLError:
            print(f"    SSL错误，重试 {attempt+1}/{retries}")
            time.sleep(2)
        except requests.exceptions.ConnectionError as e:
            print(f"    连接失败: {e}，重试 {attempt+1}/{retries}")
            time.sleep(3)
        except requests.exceptions.Timeout:
            print(f"    请求超时，重试 {attempt+1}/{retries}")
            time.sleep(2)
        except Exception as e:
            print(f"    请求异常: {type(e).__name__}: {e}")
            time.sleep(3)
    return None if anti_crawl else []


def parse_train_info(raw_str):
    fields = raw_str.split("|")
    if len(fields) < 35:
        return None
    return {
        "train_no": fields[3],
        "internal_train_no": fields[2],
        "from_station": fields[6],
        "to_station": fields[7],
        "depart_time": fields[8],
        "arrive_time": fields[9],
        "duration": fields[10],
        "start_station_code": fields[4],
        "end_station_code": fields[5],
        "train_type": fields[3][0] if fields[3] else "",
    }


def query_train_route(session, internal_train_no, from_code, to_code, date, retries=3):
    params = {
        "train_no": internal_train_no,
        "from_station_telecode": from_code,
        "to_station_telecode": to_code,
        "depart_date": date,
    }
    for attempt in range(retries):
        try:
            resp = session.get(
                ROUTE_URL,
                headers=build_headers(),
                params=params,
                verify=False,
                timeout=20,
            )
            if resp.status_code == 200:
                if not resp.text.strip():
                    time.sleep(2)
                    continue
                try:
                    data = resp.json()
                except Exception:
                    content = resp.content[:500]
                    if content.lstrip(b'\xef\xbb\xbf').lstrip().startswith(b'<'):
                        print(f"    被反爬，重试 {attempt+1}/{retries}")
                        session.cookies.clear()
                        time.sleep(3 + random.random() * 3)
                    else:
                        snippet = resp.text[:200] if resp.text else "(空)"
                        print(f"    JSON解析失败: {snippet}")
                        time.sleep(2)
                    continue
                if data.get("status") and data.get("data", {}).get("data"):
                    return data["data"]["data"]
            elif resp.status_code in (302, 403, 429):
                session.cookies.clear()
                time.sleep(3 + random.random() * 3)
            else:
                time.sleep(2)
        except Exception as e:
            time.sleep(2)
    return []


def save_routes_csv(routes_dict, stations, date):
    route_csv = os.path.join(BASE_DIR, f"train_routes({date}).csv")
    reverse_stations = {v: k for k, v in stations.items()}
    rows = [
        ["车次", "站序", "站名", "到站时间", "出发时间", "停留时长"]
    ]
    for train_display, stops in routes_dict.items():
        for i, stop in enumerate(stops):
            station_code = stop.get("station_train_code", "")
            station_name = reverse_stations.get(station_code, stop.get("station_name", ""))
            rows.append([
                train_display,
                i + 1,
                station_name,
                stop.get("arrive_time", ""),
                stop.get("start_time", ""),
                stop.get("stopover_time", ""),
            ])
    with open(route_csv, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerows(rows)


def load_route_progress(date):
    rpf = os.path.join(BASE_DIR, f"route_progress({date}).json")
    if os.path.exists(rpf):
        with open(rpf, "r", encoding="utf-8") as f:
            return set(json.load(f))
    return set()


def save_route_progress(queried, date):
    rpf = os.path.join(BASE_DIR, f"route_progress({date}).json")
    with open(rpf, "w", encoding="utf-8") as f:
        json.dump(list(queried), f)


def crawl_routes(trains_dict, date, stations):
    internal_to_display = {}
    for info in trains_dict.values():
        key = info["internal_train_no"]
        if key and key not in internal_to_display:
            internal_to_display[key] = info

    if not internal_to_display:
        print("\n没有可用的内部编号，无法查询途经站")
        return {}

    queried = load_route_progress(date)
    session = requests.Session()
    init_session(session)

    all_routes = {}
    to_query = [k for k in internal_to_display if k not in queried]

    print(f"\n=== 开始查询途经站 ===")
    print(f"共需查询 {len(to_query)} 趟车次 (已跳过 {len(queried)} 趟已完成)")

    for i, key in enumerate(to_query):
        info = internal_to_display[key]
        display = info["train_no"]
        print(f"[{i+1}/{len(to_query)}] {display}", end=" ")

        stops = query_train_route(
            session,
            key,
            info["start_station_code"],
            info["end_station_code"],
            date,
        )
        if stops:
            all_routes[display] = stops
            names = [s.get("station_name", "?") for s in stops]
            print(f"=> {len(stops)}站: {' -> '.join(names)}")
        else:
            print("=> 无数据")

        queried.add(key)

        if (i + 1) % 20 == 0:
            save_route_progress(queried, date)
            save_routes_csv(all_routes, stations, date)

        time.sleep(0.8 + random.random() * 1.5)

    save_route_progress(queried)
    save_routes_csv(all_routes, stations, date)
    return all_routes


MAX_FAIL = 3

def crawl(date, origin_hubs, dest_hubs, stations):
    all_trains = load_existing_trains(date)
    completed, failed = load_progress(date)
    session = requests.Session()

    init_session(session)

    total_pairs = len(origin_hubs) * len(dest_hubs)
    skipped = 0
    new_count = 0
    fail_streak = 0

    print(f"\n出发枢纽: {len(origin_hubs)} 个, 到达枢纽: {len(dest_hubs)} 个")
    print(f"总查询组合: {total_pairs}, 已加载车次: {len(all_trains)}")
    print(f"查询日期: {date}\n")

    for i, origin in enumerate(origin_hubs):
        o_code = stations.get(origin)
        if not o_code:
            print(f"[{i+1}/{len(origin_hubs)}] 跳过(未找到站点): {origin}")
            continue

        for j, dest in enumerate(dest_hubs):
            d_code = stations.get(dest)
            if not d_code:
                continue

            pair = (origin, dest)
            if pair in completed:
                skipped += 1
                continue

            if failed.get(pair, 0) >= MAX_FAIL:
                skipped += 1
                continue

            if origin == dest:
                completed.add(pair)
                skipped += 1
                continue

            done = skipped + new_count
            print(f"[{done}/{total_pairs}] {origin}({o_code}) -> {dest}({d_code})", end=" ")

            raw_list = query_trains(session, date, o_code, d_code)

            if raw_list is None:
                failed[pair] = failed.get(pair, 0) + 1
                fail_streak += 1
                tag = "永久跳过" if failed[pair] >= MAX_FAIL else f"({failed[pair]}/{MAX_FAIL})"
                print(f"=> 反爬失败, 未标记完成 {tag}")
                if fail_streak >= 3:
                    print(f"    连续{fail_streak}次反爬，切换全新会话...")
                    session = requests.Session()
                    session.cookies.clear()
                    init_session(session)
                    fail_streak = 0
                    time.sleep(3 + random.random() * 3)
                save_progress(completed, date, failed)
                continue

            new_count += 1
            fail_streak = 0

            added = 0
            for raw in raw_list:
                info = parse_train_info(raw)
                if info and info["train_no"] not in all_trains:
                    all_trains[info["train_no"]] = info
                    added += 1

            print(f"=> {len(raw_list)}趟, 新增{added}, 累计{len(all_trains)}")

            completed.add(pair)

            if new_count % 10 == 0:
                save_progress(completed, date, failed)
                save_csv(all_trains, date)

            time.sleep(1.5 + random.random() * 2)

    save_progress(completed, date, failed)
    save_csv(all_trains, date)
    return all_trains


def load_existing_trains(date):
    trains = {}
    ocsv = os.path.join(BASE_DIR, f"all_trains({date}).csv")
    if os.path.exists(ocsv):
        with open(ocsv, "r", encoding="utf-8-sig") as f:
            reader = csv.reader(f)
            next(reader, None)
            for row in reader:
                if len(row) < 10:
                    continue
                trains[row[0]] = {
                    "train_no": row[0],
                    "train_type": row[1],
                    "internal_train_no": row[2],
                    "from_station": row[3],
                    "to_station": row[4],
                    "start_station_code": row[5],
                    "end_station_code": row[6],
                    "depart_time": row[7],
                    "arrive_time": row[8],
                    "duration": row[9],
                }
    return trains


def save_csv(trains_dict, date):
    output_csv = os.path.join(BASE_DIR, f"all_trains({date}).csv")
    rows = [
        ["车次", "类型", "内部编号", "出发站", "到达站", "始发站", "终到站", "出发时间", "到达时间", "历时"]
    ]
    for info in trains_dict.values():
        rows.append([
            info["train_no"],
            info["train_type"],
            info["internal_train_no"],
            info["from_station"],
            info["to_station"],
            info["start_station_code"],
            info["end_station_code"],
            info["depart_time"],
            info["arrive_time"],
            info["duration"],
        ])
    with open(output_csv, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerows(rows)


def main():
    if not os.path.exists(CITY_DATA):
        print("city_data.json 不存在，请先运行 get_stations.py 下载站点数据")
        return

    stations = load_stations()

    valid_hubs = [h for h in HUBS if h in stations]
    missing = [h for h in HUBS if h not in stations]
    if missing:
        print(f"以下枢纽站未在数据库中找到，已跳过: {missing}")

    print(f"\n有效枢纽站: {len(valid_hubs)} 个")
    print(f"预计查询组合: {len(valid_hubs)} x {len(valid_hubs)} = {len(valid_hubs)**2}")

    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    date = input(f"\n请输入查询日期 (直接回车默认 {tomorrow}): ").strip()
    if not date:
        date = tomorrow
    try:
        parts = date.replace("/", "-").replace(".", "-").split("-")
        y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
        date = f"{y:04d}-{m:02d}-{d:02d}"
    except Exception:
        print(f"日期格式错误: {date}，请使用 YYYY-MM-DD 格式")
        return

    trains = crawl(date, valid_hubs, valid_hubs, stations)

    print(f"\n=== 爬取完成 ===")
    print(f"共获取全国车次: {len(trains)} 趟")
    print(f"结果已保存至: all_trains({date}).csv")

    train_types = {}
    for t in trains.values():
        tp = t["train_type"]
        train_types[tp] = train_types.get(tp, 0) + 1
    print("车次类型分布:")
    for tp, cnt in sorted(train_types.items()):
        print(f"  {tp}字头: {cnt} 趟")

    do_routes = input("\n是否查询每趟车次的途经站? (y/n, 默认 n): ").strip().lower()
    if do_routes == "y":
        routes = crawl_routes(trains, date, stations)
        print(f"\n途经站查询完成，共获取 {len(routes)} 趟车次途经信息")
        print(f"结果已保存至: train_routes({date}).csv")

    input("\n按回车退出...")


if __name__ == "__main__":
    main()
