import json
import re
import time
from datetime import datetime, timedelta, timezone
import requests
from bs4 import BeautifulSoup

JST = timezone(timedelta(hours=9))
HEADERS = {"User-Agent": "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/120.0.0.0 Mobile Safari/537.36"}

PLACE_MAP = {
    "01": "札幌", "02": "函館", "03": "福島", "04": "新潟", "05": "東京",
    "06": "中山", "07": "中京", "08": "京都", "09": "阪神", "10": "小倉"
}

def get_weekend_dates():
    now = datetime.now(JST)
    # 直近の土曜・日曜（または開催当日）を対象にする
    days_to_sat = (5 - now.weekday()) % 7
    if now.weekday() == 6:  # 日曜日の場合は昨日(土曜)と今日(日曜)
        sat = now - timedelta(days=1)
        sun = now
    elif now.weekday() == 5:  # 土曜日の場合は今日(土曜)と明日(日曜)
        sat = now
        sun = now + timedelta(days=1)
    else:
        sat = now + timedelta(days=days_to_sat)
        sun = sat + timedelta(days=1)
    return [sat.strftime("%Y%m%d"), sun.strftime("%Y%m%d")]

def fetch_race_ids(date_str):
    url = f"https://race.netkeiba.com/top/race_list_sub.html?kaisai_date={date_str}"
    res = requests.get(url, headers=HEADERS, timeout=15)
    res.encoding = "EUC-JP"
    soup = BeautifulSoup(res.text, "html.parser")
    race_ids = []
    for a in soup.find_all("a", href=True):
        m = re.search(r"race_id=(\d{12})", a["href"])
        if m and m.group(1) not in race_ids:
            race_ids.append(m.group(1))
    return race_ids

def parse_race(race_id, date_str):
    # 出馬表・オッズ取得
    shutuba_url = f"https://race.netkeiba.com/race/shutuba.html?race_id={race_id}"
    res = requests.get(shutuba_url, headers=HEADERS, timeout=15)
    res.encoding = "EUC-JP"
    soup = BeautifulSoup(res.text, "html.parser")

    title_el = soup.select_one(".RaceName")
    if not title_el:
        return None
    title = title_el.get_text(strip=True)

    grade = "一般"
    if soup.select_one(".Icon_GradeType1"): grade = "G1"
    elif soup.select_one(".Icon_GradeType2"): grade = "G2"
    elif soup.select_one(".Icon_GradeType3"): grade = "G3"
    elif any(k in title for k in ["特別", "ステークス", "S", "賞", "杯"]): grade = "特別"

    data01 = soup.select_one(".RaceData01")
    data01_text = data01.get_text(" ", strip=True) if data01 else ""
    time_m = re.search(r"(\d{2}:\d{2})発走", data01_text)
    start_time = time_m.group(1) if time_m else "15:00"
    dist_m = re.search(r"(芝|ダ|障)\d+m", data01_text)
    course_info = dist_m.group(0) if dist_m else "芝2000m"

    place = PLACE_MAP.get(race_id[4:6], "中央")
    r_num = f"{int(race_id[10:12])}R"
    formatted_date = f"{date_str[:4]}-{date_str[4:6]}-{date_str[6:8]} {start_time}"

    horses = []
    for row in soup.select("tr.HorseList"):
        waku_el = row.select_one("td[class^='Waku'] span")
        umaban_el = row.select_one("td[class^='Umaban']")
        name_el = row.select_one(".HorseName a")
        jockey_el = row.select_one(".Jockey a")
        odds_el = row.select_one("span[id^='odds-']")
        if not (umaban_el and name_el):
            continue
        try:
            num = int(umaban_el.get_text(strip=True))
            frame = int(waku_el.get_text(strip=True)) if waku_el and waku_el.get_text(strip=True).isdigit() else ((num - 1) // 2 + 1)
            odds_str = odds_el.get_text(strip=True) if odds_el else "99.9"
            odds = float(odds_str) if re.match(r"^\d+(\.\d+)?$", odds_str) else 99.9
            horses.append({
                "num": num,
                "frame": min(frame, 8),
                "name": name_el.get_text(strip=True),
                "jockey": jockey_el.get_text(strip=True) if jockey_el else "未定",
                "odds": odds
            })
        except Exception:
            continue

    if not horses:
        return None

    # 確定結果の取得（レース終了後）
    result_url = f"https://race.netkeiba.com/race/result.html?race_id={race_id}"
    res_r = requests.get(result_url, headers=HEADERS, timeout=15)
    res_r.encoding = "EUC-JP"
    soup_r = BeautifulSoup(res_r.text, "html.parser")
    top3 = []
    for tr in soup_r.select("#All_Result_Table tbody tr")[:3]:
        rank_el = tr.select_one(".Rank")
        uma_el = tr.select_one("td.Num.Txt_C")
        if rank_el and uma_el and rank_el.get_text(strip=True) in ["1", "2", "3"]:
            top3.append(int(uma_el.get_text(strip=True)))

    status = "SETTLED" if len(top3) == 3 else "PENDING"

    return {
        "id": race_id,
        "date": formatted_date,
        "place": place,
        "raceNum": r_num,
        "grade": grade,
        "name": title,
        "course": f"{place} {course_info}",
        "status": status,
        "resultTop3": top3 if len(top3) == 3 else None,
        "horses": horses
    }

def main():
    all_races = []
    for d in get_weekend_dates():
        rids = fetch_race_ids(d)
        for rid in rids:
            race_obj = parse_race(rid, d)
            if race_obj:
                all_races.append(race_obj)
            time.sleep(0.6)

    output = {
        "updatedAt": datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S"),
        "races": all_races
    }
    with open("races_latest.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    main()
