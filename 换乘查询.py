#!/usr/bin/env python3
"""
全国铁路换乘查询系统
根据 train_routes.csv 中的列车线路数据，搜索指定出发站和到达站之间
的直达 / 换乘方案，按耗时排序。
"""

import csv
import os
import json
import glob
from collections import defaultdict
from datetime import datetime, timedelta

BASE_DIR = os.path.dirname(__file__)
CITY_DATA = os.path.join(BASE_DIR, "city_data.json")

MIN_TRANSFER_MINUTES = 30
MAX_TRANSFER_MINUTES = 1440


def parse_time(t):
    parts = t.strip().split(':')
    if len(parts) >= 2:
        try:
            return int(parts[0]) * 60 + int(parts[1])
        except ValueError:
            return None
    return None


def format_time(minutes):
    h = (minutes // 60) % 24
    m = minutes % 60
    return f"{h:02d}:{m:02d}"


def format_duration(minutes):
    if minutes < 60:
        return f"{minutes}分钟"
    h = minutes // 60
    m = minutes % 60
    if m == 0:
        return f"{h}小时"
    return f"{h}小时{m}分钟"


def format_day_time(minutes):
    day = minutes // 1440
    h = (minutes % 1440) // 60
    m = minutes % 60
    if day == 0:
        return f"{h:02d}:{m:02d}"
    return f"第{day}天 {h:02d}:{m:02d}"


def next_departure(current_abs, depart_mod, min_wait=MIN_TRANSFER_MINUTES):
    day_minute = current_abs % 1440
    base_day = current_abs // 1440
    if day_minute + min_wait <= depart_mod:
        return base_day * 1440 + depart_mod
    else:
        return (base_day + 1) * 1440 + depart_mod


class TransferFinder:
    def __init__(self, routes_csv=None):
        self.routes_csv = routes_csv or os.path.join(BASE_DIR, "train_routes(2026-08-01).csv")
        self.station_map = {}
        self.code_map = {}
        self.train_type = {}
        self.train_schedule = {}
        self.travel_time = {}
        self.adjacency = defaultdict(list)
        self.all_stations = set()

    def load(self):
        self._load_stations()
        self._load_routes()

    def _load_stations(self):
        if os.path.exists(CITY_DATA):
            with open(CITY_DATA, 'r', encoding='utf-8') as f:
                data = json.load(f)
                self.station_map = data
                self.code_map = {v: k for k, v in data.items()}

    def _load_routes(self):
        print("正在加载列车线路数据...")
        raw = defaultdict(list)
        with open(self.routes_csv, 'r', encoding='utf-8-sig') as f:
            reader = csv.reader(f)
            next(reader)
            # else: first_row 本身就是表头，已跳过
            for row in reader:
                if len(row) < 6:
                    continue
                train_no, seq_str, station, arrive, depart = (
                    row[0], row[1], row[2], row[3], row[4]
                )
                try:
                    seq = int(seq_str)
                except ValueError:
                    continue
                raw[train_no].append((seq, station, arrive, depart))

        train_count = 0
        for train_no, stops in raw.items():
            stops.sort(key=lambda x: x[0])
            train_type = train_no[0] if train_no and train_no[0].isalpha() else 'P'
            self.train_type[train_no] = train_type

            day_offset = 0
            prev_minutes = 0
            processed = []

            for seq, station, arrive_str, depart_str in stops:
                arr = parse_time(arrive_str)
                dep = parse_time(depart_str)

                if arr is not None and arr < prev_minutes:
                    day_offset += 1
                if dep is not None and dep < prev_minutes:
                    day_offset += 1

                arr_abs = arr + day_offset * 1440 if arr is not None else None
                dep_abs = dep + day_offset * 1440 if dep is not None else None

                if dep is not None:
                    prev_minutes = dep

                processed.append((station, dep, arr, dep_abs, arr_abs))
                self.all_stations.add(station)

            self.train_schedule[train_no] = processed
            train_count += 1

            for i, (station, dep_mod, _, _, _) in enumerate(processed):
                if dep_mod is not None:
                    self.adjacency[station].append((train_no, i, dep_mod))

            tt = {}
            for i in range(len(processed)):
                dep_abs = processed[i][3]
                if dep_abs is None:
                    continue
                tt[i] = {}
                for j in range(i + 1, len(processed)):
                    arr_abs = processed[j][4]
                    if arr_abs is not None:
                        tt[i][j] = arr_abs - dep_abs
            self.travel_time[train_no] = tt

        print(f"加载完成: {train_count} 趟列车, {len(self.adjacency)} 个车站\n")

    def _expand_query(self, name):
        matches = []
        for s in self.all_stations:
            if name in s:
                matches.append(s)
        return matches if matches else [name]

    def _build_dest_index(self, dest_set):
        index = defaultdict(list)
        for train_no, stops in self.train_schedule.items():
            train_type = self.train_type[train_no]
            stations = [s[0] for s in stops]
            for dest in dest_set:
                if dest not in stations:
                    continue
                dest_idx = stations.index(dest)
                for i in range(dest_idx):
                    from_station = stations[i]
                    depart_mod = stops[i][1]
                    if depart_mod is None:
                        continue
                    travel = self.travel_time.get(train_no, {}).get(i, {}).get(dest_idx)
                    if travel is None:
                        continue
                    index[from_station].append(
                        (train_no, dest, depart_mod, i, dest_idx, travel, train_type)
                    )
        return index

    def _make_seg(self, train_no, from_s, to_s, depart_abs, travel, seg_type):
        return (train_no, from_s, to_s, depart_abs, depart_abs + travel, travel, seg_type)

    def search(self, origins, destinations, depart_time_str="06:00", max_transfers=2,
               min_wait=None, max_wait=None):
        if min_wait is None:
            min_wait = MIN_TRANSFER_MINUTES
        if max_wait is None:
            max_wait = MAX_TRANSFER_MINUTES

        origin_set = set(origins)
        dest_set = set(destinations)

        depart_base = parse_time(depart_time_str)
        if depart_base is None:
            depart_base = 360

        for o in list(origin_set):
            if o not in self.adjacency:
                origin_set.remove(o)
        for d in list(dest_set):
            if d not in self.all_stations:
                dest_set.remove(d)

        if not origin_set:
            return None, f"未找到出发站: {origins}"
        if not dest_set:
            return None, f"未找到到达站: {destinations}"

        dest_index = self._build_dest_index(dest_set)
        results = []

        MAX_PER_ORIGIN = 100
        MAX_PER_STOP = 30
        MAX_TOTAL = 200

        # ---- 0 次换乘（直达） ----
        for origin in origin_set:
            for train_no, dest, dep_mod, si, di, travel, seg_type in dest_index.get(origin, []):
                next_dep = next_departure(depart_base, dep_mod, min_wait)
                arr_abs = next_dep + travel
                total_time = arr_abs - depart_base
                seg = self._make_seg(train_no, origin, dest, next_dep, travel, seg_type)
                results.append((total_time, 0, [seg]))

        if max_transfers >= 1:
            # ---- 1 次换乘 ----
            for origin in origin_set:
                if len(results) >= MAX_TOTAL:
                    break
                adj = self.adjacency.get(origin, [])
                for t1_no, si1, dep1_mod in adj[:MAX_PER_ORIGIN]:
                    next_dep1 = next_departure(depart_base, dep1_mod, min_wait)
                    t1_type = self.train_type[t1_no]
                    t1_stops = self.train_schedule[t1_no]
                    t1_tt = self.travel_time.get(t1_no, {}).get(si1, {})

                    count = 0
                    for di1, travel1 in t1_tt.items():
                        mid_station = t1_stops[di1][0]
                        if mid_station not in dest_index:
                            continue
                        arr1_abs = next_dep1 + travel1

                        for t2_no, dest, dep2_mod, si2, di2, travel2, t2_type in dest_index[mid_station]:
                            if t1_no == t2_no:
                                continue
                            next_dep2 = next_departure(arr1_abs, dep2_mod, min_wait)
                            wait = next_dep2 - arr1_abs
                            if wait > max_wait:
                                continue
                            arr2_abs = next_dep2 + travel2

                            seg1 = self._make_seg(t1_no, origin, mid_station, next_dep1, travel1, t1_type)
                            seg2 = self._make_seg(t2_no, mid_station, dest, next_dep2, travel2, t2_type)
                            total_time = arr2_abs - depart_base
                            results.append((total_time, 1, [seg1, seg2]))
                            count += 1
                            if count >= MAX_PER_STOP:
                                break

        if max_transfers >= 2:
            # ---- 2 次换乘 ----
            for origin in origin_set:
                if len(results) >= MAX_TOTAL:
                    break
                adj = self.adjacency.get(origin, [])
                for t1_no, si1, dep1_mod in adj[:MAX_PER_ORIGIN]:
                    next_dep1 = next_departure(depart_base, dep1_mod, min_wait)
                    t1_type = self.train_type[t1_no]
                    t1_stops = self.train_schedule[t1_no]
                    t1_tt = self.travel_time.get(t1_no, {}).get(si1, {})

                    for di1, travel1 in t1_tt.items():
                        mid1 = t1_stops[di1][0]
                        arr1 = next_dep1 + travel1
                        seg1 = self._make_seg(t1_no, origin, mid1, next_dep1, travel1, t1_type)

                        mid1_adj = self.adjacency.get(mid1, [])
                        count2 = 0
                        for t2_no, si2, dep2_mod in mid1_adj[:MAX_PER_ORIGIN]:
                            if t2_no == t1_no:
                                continue
                            next_dep2 = next_departure(arr1, dep2_mod, min_wait)
                            wait1 = next_dep2 - arr1
                            if wait1 > max_wait:
                                continue
                            t2_type = self.train_type[t2_no]
                            t2_stops = self.train_schedule[t2_no]
                            t2_tt = self.travel_time.get(t2_no, {}).get(si2, {})

                            for di2, travel2 in t2_tt.items():
                                mid2 = t2_stops[di2][0]
                                if mid2 not in dest_index:
                                    continue
                                arr2 = next_dep2 + travel2
                                seg2 = self._make_seg(t2_no, mid1, mid2, next_dep2, travel2, t2_type)

                                for t3_no, dest, dep3_mod, si3, di3, travel3, t3_type in dest_index[mid2]:
                                    if t3_no in (t1_no, t2_no):
                                        continue
                                    if mid2 == origin or mid1 == dest:
                                        continue
                                    next_dep3 = next_departure(arr2, dep3_mod, min_wait)
                                    wait2 = next_dep3 - arr2
                                    if wait2 > max_wait:
                                        continue
                                    arr3 = next_dep3 + travel3
                                    seg3 = self._make_seg(t3_no, mid2, dest, next_dep3, travel3, t3_type)
                                    total_time = arr3 - depart_base
                                    results.append((total_time, 2, [seg1, seg2, seg3]))
                                    break
                            count2 += 1
                            if count2 >= MAX_PER_STOP:
                                break

        if not results:
            return [], None

        results.sort(key=lambda x: (x[0], x[1]))
        return results[:MAX_TOTAL], None

    def _print_segments(self, path, transfers, travel_time):
        total_wait = 0
        for i, seg in enumerate(path):
            train_no, from_s, to_s, dep, arr, dur, seg_type = seg
            if i == 0:
                print(f"    {format_day_time(dep)}  在 {from_s} 乘坐 {train_no} ({seg_type}字头)")
            else:
                prev_arr = path[i - 1][4]
                wait = dep - prev_arr
                total_wait += wait
                print(f"    {format_day_time(prev_arr)}  到达 {from_s}，等待 {format_duration(wait)} 换乘")
                print(f"    {format_day_time(dep)}  在 {from_s} 乘坐 {train_no} ({seg_type}字头)")
            print(f"    {format_day_time(arr)}  到达 {to_s}  (运行 {format_duration(dur)})")

        if transfers > 0:
            print(f"  换乘等待合计: {format_duration(total_wait)}")
            print(f"  纯运行时间: {format_duration(travel_time - total_wait)}")

    def print_results(self, results):
        total = len(results)
        print(f"\n{'=' * 70}")
        print(f"找到 {total} 条线路 (按耗时排序)")
        print(f"{'=' * 70}")

        if not results:
            print("  (无结果)")
            return

        shown = 0
        page_size = 20
        while shown < total:
            end = min(shown + page_size, total)
            for rank in range(shown, end):
                travel_time, transfers, path = results[rank]
                print(f"\n--- 方案 {rank + 1} ---")
                print(f"  总耗时: {format_duration(travel_time)}")
                print(f"  换乘次数: {transfers} 次")
                print(f"  行程明细:")
                self._print_segments(path, transfers, travel_time)

            shown = end
            if shown >= total:
                break

            remaining = total - shown
            choice = input(f"\n已显示 {shown}/{total} 条，显示更多？(回车继续 {min(page_size, remaining)} 条, 输入数字指定条数, q 退出): ").strip()
            if choice.lower() == 'q':
                break
            if choice.isdigit():
                page_size = int(choice)
            else:
                page_size = 20

    def fuzzy_match(self, name):
        search = name.lower()
        matches = []
        for station in self.adjacency:
            if search in station.lower():
                matches.append(station)
        return matches[:15]

    def suggest(self, name):
        matches = self.fuzzy_match(name)
        if matches:
            print(f"\n与[{name}]相似的站点: {', '.join(matches)}")


def select_stations(finder, prompt, default=None):
    print()
    name = input(f"{prompt}: ").strip()
    if not name:
        return [default] if default else []

    matches = finder.fuzzy_match(name)
    if not matches:
        print(f"未找到与[{name}]匹配的站点")
        return []

    if name in matches:
        expanded = finder._expand_query(name)
        if len(expanded) > 1:
            print(f"自动扩展: {', '.join(expanded)}")
            return expanded
        return [name]

    print(f"\n找到以下匹配站点:")
    for i, m in enumerate(matches, 1):
        print(f"  {i}. {m}")

    while True:
        choice = input(f"输入序号选择 (1-{len(matches)}), 或输入 'a' 全部选择, 或重新输入站名: ").strip()
        if choice.lower() == 'a':
            return matches
        if choice in matches:
            expanded = finder._expand_query(choice)
            if len(expanded) > 1:
                print(f"自动扩展: {', '.join(expanded)}")
                return expanded
            return [choice]
        try:
            idx = int(choice)
            if 1 <= idx <= len(matches):
                selected = matches[idx - 1]
                expanded = finder._expand_query(selected)
                if len(expanded) > 1:
                    print(f"自动扩展: {', '.join(expanded)}")
                    return expanded
                return [selected]
        except ValueError:
            pass
        print("输入无效，请重试")


def main():
    # 查找可用的数据文件
    available = glob.glob(os.path.join(BASE_DIR, "train_routes(*).csv"))
    avail_dates = []
    for f in available:
        name = os.path.basename(f)
        d = name.replace("train_routes(", "").replace(").csv", "")
        avail_dates.append(d)
    avail_dates_sorted = sorted(avail_dates)

    if not avail_dates:
        print("未找到任何 train_routes 数据文件，请先运行 crawl_all_trains.py")
        return

    print("=" * 60)
    print("       全国铁路换乘查询系统")
    print("=" * 60)
    print()

    latest = avail_dates_sorted[-1]
    date_str = input(f"请输入查询日期 (YYYY-MM-DD, 默认 {latest}): ").strip()
    if not date_str:
        date = latest
    else:
        try:
            parts = date_str.replace("/", "-").replace(".", "-").split("-")
            y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
            date = f"{y:04d}-{m:02d}-{d:02d}"
        except Exception:
            date = latest

    # 匹配数据文件：优先精确匹配，否则用最新可用数据
    routes_csv = os.path.join(BASE_DIR, f"train_routes({date}).csv")
    if not os.path.exists(routes_csv):
        date = latest
        routes_csv = os.path.join(BASE_DIR, f"train_routes({date}).csv")

    print(f"\n数据日期: {date}")

    finder = TransferFinder(routes_csv=routes_csv)

    print()
    print("提示: 输入城市名即可，系统会自动匹配该城市的所有车站")
    print("      例如输入 北京 会匹配 北京/北京西/北京南/北京朝阳 等")
    print()

    finder.load()

    while True:
        origins = select_stations(finder, "出发城市")
        if not origins:
            print("已退出")
            break

        destinations = select_stations(finder, "到达城市")
        if not destinations:
            print("已退出")
            break

        depart_time = input("\n最早出发时间 (HH:MM, 默认 06:00): ").strip()
        if not depart_time:
            depart_time = "06:00"

        max_t_str = input("最多换乘次数 (0-3, 默认 2): ").strip()
        try:
            max_transfers = int(max_t_str) if max_t_str else 2
            max_transfers = max(0, min(max_transfers, 3))
        except ValueError:
            max_transfers = 2

        if max_transfers > 0:
            min_w_str = input(f"最少换乘等待时间/分钟 (默认 {MIN_TRANSFER_MINUTES}): ").strip()
            try:
                min_wait = int(min_w_str) if min_w_str else MIN_TRANSFER_MINUTES
            except ValueError:
                min_wait = MIN_TRANSFER_MINUTES

            max_w_str = input(f"最长换乘等待时间/分钟 (默认 {MAX_TRANSFER_MINUTES}, 即24小时): ").strip()
            try:
                max_wait = int(max_w_str) if max_w_str else MAX_TRANSFER_MINUTES
            except ValueError:
                max_wait = MAX_TRANSFER_MINUTES
        else:
            min_wait = MIN_TRANSFER_MINUTES
            max_wait = MAX_TRANSFER_MINUTES

        print(f"\n出发站: {', '.join(origins)}")
        print(f"到达站: {', '.join(destinations)}")
        print(f"正在搜索...")

        results, error = finder.search(origins, destinations, depart_time, max_transfers,
                                       min_wait=min_wait, max_wait=max_wait)
        if error:
            print(f"\n错误: {error}")
            continue

        if not results:
            print(f"\n未找到线路，试试增大换乘次数或换一个出发/到达站")
            continue

        finder.print_results(results)

    print("\n感谢使用!")


if __name__ == "__main__":
    main()
