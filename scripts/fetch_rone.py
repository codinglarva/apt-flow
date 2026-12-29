#!/usr/bin/env python3
"""한국부동산원 R-ONE 월간 아파트 매매가격지수를 받아 prototype/data.js로 저장한다.

사용법:  RONE_API_KEY=발급받은키 python3 scripts/fetch_rone.py [--table 통계표ID]

- 표준 라이브러리만 쓴다. 인증키는 환경변수로만 받고 파일에 남기지 않는다.
- 통계표 ID는 개편 때 바뀔 수 있어 이름으로 찾는다. 후보가 하나로 좁혀지지 않으면
  후보 목록을 보여주고 멈추므로, 그중 하나를 --table로 지정해 다시 실행한다.
- 호출 사이에 쉬어 가며 받는다 (통계표 목록 1~수 회, 항목 1회, 지역·서울 구마다 1~2회).
- R-ONE은 짧은 시간에 여러 번 호출하면 한동안 연결을 거부한다. 받은 응답은 그달 동안
  scripts/.cache에 남기므로, 중간에 끊기면 시간을 두고 다시 실행해 남은 부분만 받는다.
  그달에 새 지수가 공표된 뒤에는 --refresh로 받아 둔 응답을 버리고 새로 받는다.
"""
import argparse, hashlib, json, os, re, sys, time, urllib.parse, urllib.request
from datetime import date

BASE = "https://www.reb.or.kr/r-one/openapi/"
REGIONS = ["서울", "경기", "인천", "세종", "부산", "대구", "전국"]  # 없으면 실패로 본다
EXTRA = ["광주", "대전", "울산", "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주"]  # 지도용. 못 받으면 빼고 저장한다
SUB = {"서울": "구", "경기": "시"}  # 이 시도는 구(시) 단위도 받는다. 못 받은 곳은 빼고 저장한다
SUB_METRICS = {"vol": ["서울"]}  # 구 단위까지 받는 지표
PAUSE = 5.0  # 호출 간격(초)
REFRESH = False  # True면 받아 둔 응답을 읽지 않고 새로 받는다 (--refresh)
# 시도 단위로 함께 받는 지표: 전세지수, 전세가율(%), 매매수급동향(매수 심리), 거래량(호수). (통계표, 항목 ID)
METRICS = {"rent": ("A_2024_00050", None), "ratio": ("A_2024_00072", None), "sent": ("A_2024_00076", None), "vol": ("A_2024_00554", 100001)}
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache")


def http_get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "apt-flow/0.1"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def rows(get, key, endpoint, **query):
    """한 엔드포인트의 모든 페이지를 모은다. 이번 달에 이미 받은 응답은 캐시에서 읽는다."""
    tag = hashlib.sha1(json.dumps([endpoint, query], sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
    cache = os.path.join(CACHE, f"{date.today():%Y-%m}_{endpoint}_{tag}.json") if CACHE else None
    if cache and os.path.exists(cache) and not REFRESH:
        with open(cache, encoding="utf-8") as f:
            return json.load(f)
    out, size = [], 1000
    for page in range(1, 200):
        q = {"KEY": key, "Type": "json", "pIndex": page, "pSize": size, **query}
        j = get(BASE + endpoint + ".do?" + urllib.parse.urlencode(q))
        res = j.get("RESULT")
        if res and res.get("CODE") != "INFO-000":
            if res.get("CODE") == "INFO-200":  # 데이터 없음
                break
            raise SystemExit(f"R-ONE 오류 ({endpoint}): {res.get('CODE')} {res.get('MESSAGE')}")
        got = (j.get(endpoint) or [{}, {}])[1].get("row", [])
        out += got
        if len(got) < size:
            break
        time.sleep(PAUSE)
    time.sleep(PAUSE)
    if cache:
        os.makedirs(CACHE, exist_ok=True)
        with open(cache, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False)
    return out


def find_table(tables):
    """월간·아파트·매매가격지수 통계표 후보."""
    hits = [
        t for t in tables
        if t.get("DTACYCLE_CD") == "MM"
        and "매매가격지수" in t.get("STATBL_NM", "")
        and "아파트" in t.get("STATBL_NM", "")
        and not re.search(r"실거래|규모|연령|가격대|계절|중위|평균", t["STATBL_NM"])
    ]
    return hits


def pick_regions(items):
    """분류 항목에서 지역 → 분류 ID. 같은 이름이 여럿이면 경로가 가장 짧은 것."""
    best = {}
    for i in items:
        if i.get("ITM_TAG") != "분류":
            continue
        full = i.get("ITM_FULLNM") or i.get("ITM_NM") or ""
        name = full.split(">")[-1].strip().replace("(구)", "")  # 거래량 표는 통합 전 이름을 '(구)광주'로 적는다
        if name in REGIONS + EXTRA and (name not in best or len(full) < best[name][0]):
            best[name] = (len(full), i["ITM_ID"])
    return {k: v[1] for k, v in best.items()}


def pick_subs(items, top):
    """시도 아래 구(시) → 분류 ID. 이름은 지도와 같게 '구', '시'를 뗀다(중구는 그대로)."""
    out = {}
    for i in items:
        full = i.get("ITM_FULLNM") or ""
        if i.get("ITM_TAG") == "분류" and full.startswith(top + ">") and full.endswith(SUB[top]) and "(구)" not in full:
            name = full.split(">")[-1].strip()
            out[name if len(name) <= 2 else name[:-1]] = i["ITM_ID"]
    return out


def pick_item(items):
    vals = [i for i in items if i.get("ITM_TAG") != "분류"]
    for i in vals:
        if "지수" in i.get("ITM_NM", ""):
            return i
    return vals[0] if vals else None


def build(series):
    """지역별 {YYYY-MM: 값}을 모든 지역에 값이 있는 연속 구간으로 맞춘다."""
    common = set.intersection(*(set(m for m, v in s.items() if v is not None) for s in series.values()))
    if not common:
        raise SystemExit("모든 지역에 공통으로 값이 있는 월이 없습니다.")
    months = sorted(common)
    # 끝에서부터 빈 달 없이 이어지는 구간만 쓴다
    def nxt(m):
        y, mo = int(m[:4]), int(m[5:])
        return f"{y + mo // 12}-{mo % 12 + 1:02d}"
    start = len(months) - 1
    while start > 0 and nxt(months[start - 1]) == months[start]:
        start -= 1
    months = months[start:]
    return months, {r: [round(float(s[m]), 2) for m in months] for r, s in series.items()}


def collect(get, key, table=None):
    if not table:
        tables = rows(get, key, "SttsApiTbl")
        hits = find_table(tables)
        if len(hits) != 1:
            print("통계표를 하나로 정하지 못했습니다. --table로 지정해 주세요. 후보:", file=sys.stderr)
            for t in hits or [t for t in tables if "매매가격지수" in t.get("STATBL_NM", "")]:
                print(f"  {t['STATBL_ID']}  [{t.get('DTACYCLE_CD')}] {t['STATBL_NM']}", file=sys.stderr)
            raise SystemExit(2)
        table, table_name = hits[0]["STATBL_ID"], hits[0]["STATBL_NM"]
    else:
        table_name = table
    items = rows(get, key, "SttsApiTblItm", STATBL_ID=table)
    regions, item = pick_regions(items), pick_item(items)
    missing = [r for r in REGIONS if r not in regions]
    if missing:
        raise SystemExit(f"통계표 {table}에서 지역을 찾지 못함: {', '.join(missing)}")
    series, subs = {}, {}
    jobs = [(n, None) for n in REGIONS + EXTRA] + [(n, t) for t in SUB for n in pick_subs(items, t)]
    for name, top in jobs:
        core = name in REGIONS and not top
        ids = pick_subs(items, top) if top else regions
        if name not in ids:
            print(f"{name}: 통계표에 없어 건너뜀", file=sys.stderr)
            continue
        q = {"STATBL_ID": table, "DTACYCLE_CD": "MM", "CLS_ID": ids[name]}
        if item:
            q["ITM_ID"] = item["ITM_ID"]
        try:
            got = rows(get, key, "SttsApiTblData", **q)
        except SystemExit as e:
            if core:
                raise
            print(f"{name}: {e} (건너뜀)", file=sys.stderr)
            continue
        except OSError as e:
            if core:
                raise
            print(f"{name}부터 접속이 끊겨 나머지 지역은 빼고 저장합니다. 시간을 두고 다시 실행하면 이어서 받습니다.", file=sys.stderr)
            break
        s = month_values(got)
        if not s:
            if core:
                raise SystemExit(f"{name}: 받은 값이 없습니다.")
            print(f"{name}: 받은 값이 없어 건너뜀", file=sys.stderr)
            continue
        if top:
            subs.setdefault(top, {})[name] = s
        else:
            series[name] = s
        print(f"{name}: {len(s)}개월 ({min(s)} ~ {max(s)})", file=sys.stderr)
    # 지도용 지역은 필수 지역이 정한 기간을 줄이지 못한다. 그 기간을 다 채우지 못하면 뺀다
    months, _ = build({r: series[r] for r in REGIONS})
    for name in [r for r in series if r not in REGIONS]:
        if any(series[name].get(m) is None for m in months):
            print(f"{name}: {months[0]} ~ {months[-1]} 중 빈 달이 있어 뺌", file=sys.stderr)
            del series[name]
    months, regs = build(series)
    sub = {}
    for top, d in subs.items():
        for name, s in d.items():
            if any(s.get(m) is None for m in months):
                print(f"{top} {name}: {months[0]} ~ {months[-1]} 중 빈 달이 있어 뺌", file=sys.stderr)
            else:
                sub.setdefault(top, {})[name] = [round(float(s[m]), 2) for m in months]
    return {
        "source": "한국부동산원 R-ONE",
        "table": table,
        "tableName": table_name,
        "item": item.get("ITM_NM") if item else None,
        "fetched": date.today().isoformat(),
        "months": months,
        "regions": regs,
        "sub": sub,
    }


def month_values(got):
    s = {}
    for r in got:
        t = re.sub(r"\D", "", str(r.get("WRTTIME_IDTFR_ID", "")))
        if len(t) == 6 and r.get("DTA_VAL") is not None:
            s[f"{t[:4]}-{t[4:]}"] = r["DTA_VAL"]
    return s


def collect_metrics(get, key, months, names):
    """매매지수와 같은 달·같은 지역으로 맞춘 다른 지표. 한 지역이라도 못 채우면 그 지표는 뺀다."""
    out = {}
    for k, (table, item_id) in METRICS.items():
        try:
            items = rows(get, key, "SttsApiTblItm", STATBL_ID=table)
            regions = pick_regions(items)
            item_id = item_id or (pick_item(items) or {}).get("ITM_ID")
            vals, start, end = {}, 0, len(months) - 1
            for name in names:
                if name not in regions:
                    raise SystemExit(f"{name} 없음")
                q = {"STATBL_ID": table, "DTACYCLE_CD": "MM", "CLS_ID": regions[name]}
                if item_id:
                    q["ITM_ID"] = item_id
                s = month_values(rows(get, key, "SttsApiTblData", **q))
                # 세종 전세가율처럼 한 달 늦게 시작하면 그 달을 null로 두고 시작 달을 미룬다
                lead = next((i for i, m in enumerate(months) if s.get(m) is not None), len(months))
                # 끝이 비어도(거래량은 한 달 늦게 나오고, 광주·전남은 2026-07부터 전남광주로 합쳐졌다) null로 두고 마지막 달을 당긴다
                last = next((i for i in range(len(months) - 1, -1, -1) if s.get(months[i]) is not None), -1)
                gaps = [m for m in months[lead : last + 1] if s.get(m) is None]
                if gaps or lead > 12:
                    raise SystemExit(f"{name}에 빈 달 {len(gaps) + lead + len(months) - 1 - last}개")
                start, end = max(start, lead), min(end, last)
                vals[name] = [None if s.get(m) is None else round(float(s[m]), 2) for m in months]
        except SystemExit as e:
            print(f"{k}({table}): {e}, 이 지표는 뺌", file=sys.stderr)
            continue
        out[k] = {"table": table, "from": start, "to": end, "regions": vals}
        sub = {}
        for top in SUB_METRICS.get(k, []):  # 구 단위는 받은 곳만 넣는다. 빈 달 규칙은 시도와 같다
            for name, cid in pick_subs(items, top).items():
                try:
                    s = month_values(rows(get, key, "SttsApiTblData", STATBL_ID=table, DTACYCLE_CD="MM", CLS_ID=cid, **({"ITM_ID": item_id} if item_id else {})))
                except (SystemExit, OSError):
                    continue
                lead = next((i for i, m in enumerate(months) if s.get(m) is not None), len(months))
                last = next((i for i in range(len(months) - 1, -1, -1) if s.get(months[i]) is not None), -1)
                if lead > 12 or any(s.get(m) is None for m in months[lead : last + 1]):
                    continue
                sub.setdefault(top, {})[name] = [None if s.get(m) is None else round(float(s[m]), 2) for m in months]
        if sub:
            out[k]["sub"] = sub
        print(f"{k}({table}): {len(vals)}곳", file=sys.stderr)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--table", help="통계표 ID (생략하면 이름으로 찾는다)")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "..", "prototype", "data.js"))
    ap.add_argument("--cached", action="store_true", help="R-ONE을 호출하지 않고 이번 달에 받아 둔 응답만으로 저장한다")
    ap.add_argument("--refresh", action="store_true", help="이번 달에 받아 둔 응답을 쓰지 않고 새로 받는다 (새 달 지수가 공표된 뒤)")
    ap.add_argument("--metrics", action="store_true", help="전세지수·전세가율·매수 심리·거래량도 시도 단위로 받는다 (지역마다 호출 4번이 더 든다)")
    a = ap.parse_args()
    if a.cached and a.refresh:
        ap.error("--cached와 --refresh는 함께 쓸 수 없습니다.")
    global REFRESH
    REFRESH = a.refresh
    key = os.environ.get("RONE_API_KEY", "").strip()
    if not key and not a.cached:
        raise SystemExit("RONE_API_KEY 환경변수에 R-ONE 인증키를 넣어 주세요.")
    try:
        def no_call(url):
            raise SystemExit("받아 둔 응답 없음")
        get = no_call if a.cached else http_get
        data = collect(get, key, a.table)
        if a.metrics:
            data["metrics"] = collect_metrics(get, key, data["months"], list(data["regions"]))
    except OSError as e:  # 인증키가 URL에 들어 있으므로 오류 문구에서 가린다
        raise SystemExit("R-ONE 접속 실패: " + str(e).replace(key, "***") + "\n받은 부분은 scripts/.cache에 남겼습니다. 시간을 두고 다시 실행하세요.")
    with open(a.out, "w", encoding="utf-8") as f:
        f.write("// scripts/fetch_rone.py가 만든 파일. 손으로 고치지 않는다.\n")
        f.write("window.APT_DATA=" + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n")
    print(f"저장: {os.path.normpath(a.out)} ({data['months'][0]} ~ {data['months'][-1]}, {len(data['months'])}개월)", file=sys.stderr)


if __name__ == "__main__":
    main()
