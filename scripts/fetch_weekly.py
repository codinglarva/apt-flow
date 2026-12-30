#!/usr/bin/env python3
"""한국부동산원 R-ONE 주간 아파트 매매가격지수를 지역 하나씩 받아 prototype/weekly.js로 저장한다.

사용법:  RONE_API_KEY=발급받은키 python3 scripts/fetch_weekly.py 용산구 [지역 ...] [--cached | --refresh]

- 지역 이름은 통계표의 분류 이름 그대로 쓴다 (예: 용산구). 같은 이름이 여럿이면 멈춘다.
- 호출은 지역 목록 1회와 지역마다 1회다. 받은 응답은 fetch_rone.py와 같은 scripts/.cache에 그달 동안 남는다.
  새 주 지수를 받으려면 --refresh를 붙인다.
- R-ONE은 연속 호출을 막으므로 지역을 여럿 받을 때는 --gap(초)으로 간격을 둔다.
"""
import argparse, json, os, sys, time
from datetime import date

import fetch_rone as f

TABLE = "T244183132827305"  # (주) 매매가격지수


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("regions", nargs="+")
    ap.add_argument("--table", default=TABLE)
    ap.add_argument("--top", help="이 시도 아래에서만 지역을 찾는다 (예: 서울. 중구처럼 이름이 겹칠 때)")
    ap.add_argument("--gap", type=float, default=600, help="호출 사이 간격(초)")
    ap.add_argument("--cached", action="store_true", help="R-ONE을 호출하지 않고 이번 달에 받아 둔 응답만으로 저장한다")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "..", "prototype", "weekly.js"))
    ap.add_argument("--refresh", action="store_true", help="이번 달에 받아 둔 응답을 쓰지 않고 새로 받는다 (새 주 지수가 공표된 뒤)")
    a = ap.parse_args()
    if a.cached and a.refresh:
        ap.error("--cached와 --refresh는 함께 쓸 수 없습니다.")
    f.REFRESH = a.refresh
    key = os.environ.get("RONE_API_KEY", "").strip()
    if not key and not a.cached:
        raise SystemExit("RONE_API_KEY 환경변수에 R-ONE 인증키를 넣어 주세요.")
    f.PAUSE = 0
    calls = [0]

    def get(url):
        if a.cached:
            raise SystemExit("받아 둔 응답 없음")
        if calls[0]:
            time.sleep(a.gap)
        calls[0] += 1
        return f.http_get(url)

    out = {}
    try:
        items = f.rows(get, key, "SttsApiTblItm", STATBL_ID=a.table)
        item = f.pick_item(items)
        for name in a.regions:
            hits = [i for i in items if i.get("ITM_TAG") == "분류" and (i.get("ITM_NM") or "").strip() == name and (not a.top or (i.get("ITM_FULLNM") or "").startswith(a.top + ">"))]
            if len(hits) != 1:
                raise SystemExit(f"{name}: 통계표 {a.table}에서 분류 {len(hits)}개가 걸려 하나로 정하지 못했습니다.")
            q = {"STATBL_ID": a.table, "DTACYCLE_CD": "WK", "CLS_ID": hits[0]["ITM_ID"]}
            got = f.rows(get, key, "SttsApiTblData", **q)
            rows = sorted(
                (r["WRTTIME_DESC"], r["DTA_VAL"], str(r["WRTTIME_IDTFR_ID"])) for r in got
                if r.get("DTA_VAL") is not None and r.get("WRTTIME_DESC") and (not item or r.get("ITM_ID") == item["ITM_ID"])
            )
            if not rows:
                raise SystemExit(f"{name}: 받은 값이 없습니다.")
            # cls, last는 update.py가 마지막 주부터 이어 받을 때 쓴다
            out[name] = {"cls": hits[0]["ITM_ID"], "last": rows[-1][2], "weeks": [r[0] for r in rows], "v": [round(float(r[1]), 2) for r in rows]}
            print(f"{name}: {len(rows)}주 ({rows[0][0]} ~ {rows[-1][0]})", file=sys.stderr)
    except OSError as e:  # 인증키가 URL에 들어 있으므로 오류 문구에서 가린다
        raise SystemExit("R-ONE 접속 실패: " + str(e).replace(key, "***"))
    data = {"source": "한국부동산원 R-ONE", "table": a.table, "fetched": date.today().isoformat(), "regions": out}
    with open(a.out, "w", encoding="utf-8") as w:
        w.write("// scripts/fetch_weekly.py가 만든 파일. 손으로 고치지 않는다.\n")
        w.write("window.APT_WEEKLY=" + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n")


if __name__ == "__main__":
    main()
