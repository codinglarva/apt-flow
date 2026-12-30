#!/usr/bin/env python3
"""prototype/data.js, weekly.js에 새로 공표된 달과 주만 이어 붙인다. 예약 실행(.github/workflows/update.yml)용.

사용법:  RONE_API_KEY=발급받은키 python3 scripts/update.py [--gap 초]

- 호출은 표마다 한 번이다. 저장된 마지막 달(주)부터 요청하면 모든 지역이 한 번에 온다 (1,000건이 넘으면 나눠 받는다).
  주간 → 매매 → 전세 → 전세가율 → 매수 심리 → 거래량 순서로 하나씩, --gap 간격으로 부른다.
- 겹치는 마지막 달(주)의 값이 저장된 값과 다르면 붙이지 않고 실패한다 (지수 기준이 바뀐 경우.
  그때는 fetch_rone.py로 전체를 다시 받는다). 거래량은 뒤늦게 고쳐지므로 최근 두 달을 새 값으로 덮어쓴다.
- 접속이 끊기면 다시 시도하지 않고 멈춘다. 주간은 받은 대로 저장하고, 월간은 필요한 표를 모두 받았을 때만 저장한다.
"""
import argparse, json, os, sys, time
from datetime import date

import fetch_rone as f

HERE = os.path.dirname(os.path.abspath(__file__))


def load(path):
    with open(path, encoding="utf-8") as r:
        head, body = r.read().split("\n", 1)
    name, js = body.split("=", 1)
    return head, name, json.loads(js.rstrip().rstrip(";"))


def save(path, head, name, data):
    with open(path, "w", encoding="utf-8") as w:
        w.write(head + "\n" + name + "=" + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n")


def r2(v):
    return round(float(v), 2)


def by_name(got, item_id=None):
    """월간 응답 → (시도 {이름: {달: 값}}, 구·시 {시도: {이름: {달: 값}}})."""
    got = [r for r in got if r.get("DTA_VAL") is not None and (item_id is None or r.get("ITM_ID") == item_id)]
    if len({r.get("ITM_ID") for r in got}) > 1:
        raise SystemExit("항목이 여럿이라 값을 정하지 못했습니다.")
    items = {r["CLS_ID"]: {"ITM_TAG": "분류", "ITM_ID": r["CLS_ID"], "ITM_FULLNM": r.get("CLS_FULLNM") or r.get("CLS_NM")} for r in got}
    val = {}
    for r in got:
        val.setdefault(r["CLS_ID"], {}).update(f.month_values([r]))
    top = {n: val[c] for n, c in f.pick_regions(items.values()).items()}
    sub = {t: {n: val[c] for n, c in f.pick_subs(items.values(), t).items()} for t in f.SUB}
    return top, sub


def last_idx(a):
    return next((i for i in range(len(a) - 1, -1, -1) if a[i] is not None), -1)


def nxt(m):
    y, mo = int(m[:4]), int(m[5:])
    return f"{y + mo // 12}-{mo % 12 + 1:02d}"


def update_weekly(fetch, wk):
    """저장된 가장 이른 마지막 주부터 모든 지역을 한 번에 받아, 지역마다 뒤에 이어 붙인다."""
    regs = wk["regions"]
    got = fetch(STATBL_ID=wk["table"], DTACYCLE_CD="WK", START_WRTTIME=min(d["last"] for d in regs.values()))
    if len({r.get("ITM_ID") for r in got}) > 1:
        raise SystemExit("주간: 항목이 여럿이라 값을 정하지 못했습니다.")
    plan = []
    for name, d in regs.items():
        rows = sorted((r["WRTTIME_DESC"], r2(r["DTA_VAL"]), str(r["WRTTIME_IDTFR_ID"])) for r in got if r.get("CLS_ID") == d["cls"] and r.get("DTA_VAL") is not None)
        rows = [r for r in rows if r[0] >= d["weeks"][-1]]
        if not rows or rows[0][0] != d["weeks"][-1] or rows[0][1] != d["v"][-1]:
            raise SystemExit(f"주간 {name}: {d['weeks'][-1]} 값이 저장된 값과 달라 붙이지 않았습니다.")
        plan.append((d, rows[1:]))
    for d, rows in plan:
        for w, v, i in rows:
            d["weeks"].append(w), d["v"].append(v)
            d["last"] = i
    ends = sorted({d["weeks"][-1] for d in regs.values()})
    print(f"주간 {len(regs)}곳: {max(len(r) for _, r in plan)}주 추가 (~ {ends[-1]})", file=sys.stderr)
    return any(r for _, r in plan)


def update_monthly(fetch, data):
    """새 달이 있으면 data를 고치고 True. 필요한 표를 다 받기 전에는 data를 건드리지 않는다."""
    months, last = list(data["months"]), data["months"][-1]
    mid = lambda m: m.replace("-", "")
    top, sub = by_name(fetch(STATBL_ID=data["table"], DTACYCLE_CD="MM", START_WRTTIME=mid(last)))
    stored = [(n, a, top.get(n, {})) for n, a in data["regions"].items()]
    stored += [(f"{t} {n}", a, sub.get(t, {}).get(n, {})) for t, d in data.get("sub", {}).items() for n, a in d.items()]
    bad = [n for n, a, s in stored if s.get(last) is None or r2(s[last]) != a[-1]]
    if bad:
        raise SystemExit(f"매매지수 {last} 값이 저장된 값과 다릅니다: {', '.join(bad[:5])} 등 {len(bad)}곳. 붙이지 않았습니다.")
    add = []
    while all(s.get(nxt(months[-1])) is not None for _, _, s in stored):
        months.append(nxt(months[-1]))
        add.append(months[-1])
    print(f"매매지수: {len(add)}개월 추가" + (f" (~ {months[-1]})" if add else ""), file=sys.stderr)
    todo = [lambda: [a.extend(r2(s[m]) for m in add) for _, a, s in stored]]

    for k, (table, item_id) in f.METRICS.items():
        me = data.get("metrics", {}).get(k)
        if not me:
            continue
        series = list(me["regions"].items()) + [(f"{t} {n}", a) for t, d in me.get("sub", {}).items() for n, a in d.items()]
        have = max(last_idx(a) for _, a in series)
        if have >= len(months) - 1:  # 매매지수와 같은 달까지 이미 있다
            continue
        back = 1 if k == "vol" else 0  # 거래량은 고쳐진 값을 받으려고 한 달 더 앞에서 시작한다
        first = max(0, have - back)  # 응답에 들어 있는 첫 달
        q = {"STATBL_ID": table, "DTACYCLE_CD": "MM", "START_WRTTIME": mid(months[first])}
        if item_id:
            q["ITM_ID"] = item_id
        t2, s2 = by_name(fetch(**q), item_id)
        got = lambda n: (s2.get(n.split(" ")[0], {}).get(n.split(" ")[1], {}) if " " in n else t2.get(n, {}))
        plan = []
        for n, a in series:
            s, li = got(n), last_idx(a)
            if li + 1 < first:  # 광주·전남 거래량처럼 오래전에 끊긴 곳은 그대로 둔다. 한두 달 늦은 곳은 이어 붙인다
                plan.append((a, li, {}))
                continue
            if li >= first and (s.get(months[li]) is None or (k != "vol" and r2(s[months[li]]) != a[li])):
                raise SystemExit(f"{k} {n} {months[li]} 값이 저장된 값과 달라 붙이지 않았습니다.")
            new, j = {}, max(first, li - back)
            while 0 <= j < len(months) and s.get(months[j]) is not None:
                new[j] = r2(s[months[j]])
                j += 1
            plan.append((a, li, new))
        ends = [max([li] + list(new)) for _, li, new in plan]
        top_end = min(ends[: len(me["regions"])])
        if k in ("rent", "ratio", "sent") and add and me["to"] == len(data["months"]) - 1 and top_end < len(months) - 1:
            print(f"::warning::{k}({table})에 {months[-1]}이 아직 없어 월간 자료를 붙이지 않았습니다.", file=sys.stderr)
            return False
        print(f"{k}({table}): ~ {months[max(ends)]}", file=sys.stderr)

        def apply(me=me, plan=plan, top_end=top_end):
            for a, _, new in plan:
                a.extend([None] * (len(months) - len(a)))
                for j, v in new.items():
                    a[j] = v
            me["to"] = top_end
        todo.append(apply)

    before = json.dumps(data, sort_keys=True)
    for t in todo:
        t()
    for me in data.get("metrics", {}).values():  # 이번에 받지 않은 지표도 길이를 맞춘다
        for a in list(me["regions"].values()) + [a for d in me.get("sub", {}).values() for a in d.values()]:
            a.extend([None] * (len(months) - len(a)))
    data["months"] = months
    if json.dumps(data, sort_keys=True) == before:
        return False
    data["fetched"] = date.today().isoformat()
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--gap", type=float, default=600, help="호출 사이 간격(초)")
    ap.add_argument("--dir", default=os.path.join(HERE, "..", "prototype"))
    a = ap.parse_args()
    key = os.environ.get("RONE_API_KEY", "").strip()
    if not key:
        raise SystemExit("RONE_API_KEY 환경변수에 R-ONE 인증키를 넣어 주세요.")
    f.CACHE, f.PAUSE = None, 0
    calls = [0]

    def get(url):
        if calls[0]:
            time.sleep(a.gap)
        calls[0] += 1
        return f.http_get(url)

    fetch = lambda **q: f.rows(get, key, "SttsApiTblData", **q)
    failed = []
    for path, fn in ((os.path.join(a.dir, "weekly.js"), update_weekly), (os.path.join(a.dir, "data.js"), update_monthly)):
        head, name, data = load(path)
        try:
            if fn(fetch, data):
                data["fetched"] = date.today().isoformat()
                save(path, head, name, data)
                print(f"저장: {os.path.normpath(path)}", file=sys.stderr)
        except OSError as e:  # 인증키가 URL에 들어 있으므로 오류 문구에서 가린다. 다시 시도하지 않는다
            raise SystemExit("R-ONE 접속 실패, 여기서 멈춥니다: " + str(e).replace(key, "***"))
        except SystemExit as e:
            print(f"::error::{e}", file=sys.stderr)
            failed.append(path)
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
