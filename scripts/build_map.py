#!/usr/bin/env python3
"""시도 경계를 단순화해 prototype/map.js로 저장한다.

사용법:  python3 scripts/build_map.py skorea_provinces_geo_simple.json

입력은 southkorea/southkorea-maps의 kostat/2013/json/skorea_provinces_geo_simple.json
(통계청 경계, 2013년 기준, 자유 이용). 작은 섬은 빼고 꼭짓점 수를 줄여 브라우저가
매 프레임 그려도 가볍게 만든다. 좌표는 지도 중심 기준 -1000~1000 정수다.
"""
import json, math, os, sys

SHORT = {"서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구", "인천광역시": "인천", "광주광역시": "광주",
         "대전광역시": "대전", "울산광역시": "울산", "세종특별자치시": "세종", "경기도": "경기", "강원도": "강원",
         "충청북도": "충북", "충청남도": "충남", "전라북도": "전북", "전라남도": "전남", "경상북도": "경북",
         "경상남도": "경남", "제주특별자치도": "제주"}
TOL = 0.012      # 단순화 허용 오차 (도)
MIN_AREA = 0.012  # 이보다 작은 섬은 뺀다 (제곱도)


def area(r):
    return abs(sum(r[i][0] * r[i - 1][1] - r[i - 1][0] * r[i][1] for i in range(len(r)))) / 2


def simplify(pts, tol):
    """Douglas–Peucker."""
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        (ax, ay), (bx, by) = pts[a], pts[b]
        dx, dy = bx - ax, by - ay
        l = math.hypot(dx, dy) or 1e-12
        far, fi = 0, None
        for i in range(a + 1, b):
            d = abs((pts[i][0] - ax) * dy - (pts[i][1] - ay) * dx) / l
            if d > far:
                far, fi = d, i
        if fi is not None and far > tol:
            keep[fi] = True
            stack += [(a, fi), (fi, b)]
    return [p for p, k in zip(pts, keep) if k]


def main():
    geo = json.load(open(sys.argv[1], encoding="utf-8"))
    regs = []
    for f in geo["features"]:
        g = f["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        rings = [p[0] for p in polys if area(p[0]) >= MIN_AREA]  # 바깥 고리만
        out = []
        for r in rings:
            half = len(r) // 2  # 닫힌 고리를 둘로 나눠 단순화
            s = simplify(r[:half + 1], TOL)[:-1] + simplify(r[half:], TOL)[:-1]
            if len(s) >= 4:
                out.append(s)
        regs.append((SHORT[f["properties"]["name"]], out))
    pts = [p for _, rs in regs for r in rs for p in r]
    lon0 = (min(p[0] for p in pts) + max(p[0] for p in pts)) / 2
    lat0 = (min(p[1] for p in pts) + max(p[1] for p in pts)) / 2
    k = math.cos(math.radians(lat0))
    proj = lambda p: ((p[0] - lon0) * k, p[1] - lat0)
    m = max(max(abs(c) for c in proj(p)) for p in pts)
    data = []
    for name, rs in sorted(regs):
        data.append({"n": name, "p": [[round(c / m * 1000) for p in r for c in proj(p)] for r in rs]})
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "prototype", "map.js")
    with open(out, "w", encoding="utf-8") as f:
        f.write("// scripts/build_map.py가 만든 파일. 시도 경계(통계청, 2013년 기준)를 단순화한 것.\n")
        f.write("window.KR_MAP=" + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n")
    print(f"{len(data)}개 시도, 꼭짓점 {sum(len(r) // 2 for d in data for r in d['p'])}개, {os.path.getsize(out)}바이트", file=sys.stderr)


if __name__ == "__main__":
    main()
