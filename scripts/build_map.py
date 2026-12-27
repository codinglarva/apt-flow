#!/usr/bin/env python3
"""시도 경계와 서울 구·경기 시군 경계를 단순화해 prototype/map.js로 저장한다.

사용법:  python3 scripts/build_map.py skorea_provinces_geo_simple.json skorea_municipalities_geo.json

입력은 southkorea/southkorea-maps의 kostat/2013/json 아래 두 파일
(통계청 경계, 2013년 기준, 자유 이용). 시군구 파일을 읽으려면 shapely가 필요하다
(수원시 장안구·권선구처럼 구로 나뉜 시를 하나로 합친다). 작은 섬은 빼고 꼭짓점 수를 줄여 브라우저가
매 프레임 그려도 가볍게 만든다. 좌표는 지도 중심 기준 -1000~1000 정수다.
"""
import json, math, os, sys

SHORT = {"서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구", "인천광역시": "인천", "광주광역시": "광주",
         "대전광역시": "대전", "울산광역시": "울산", "세종특별자치시": "세종", "경기도": "경기", "강원도": "강원",
         "충청북도": "충북", "충청남도": "충남", "전라북도": "전북", "전라남도": "전남", "경상북도": "경북",
         "경상남도": "경남", "제주특별자치도": "제주"}
TOL = 0.005      # 단순화 허용 오차 (도)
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


def rings_of(g, tol, min_area):
    polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
    out = []
    for r in (p[0] for p in polys if area(p[0]) >= min_area):  # 바깥 고리만
        half = len(r) // 2  # 닫힌 고리를 둘로 나눠 단순화
        s = simplify(r[:half + 1], tol)[:-1] + simplify(r[half:], tol)[:-1]
        if len(s) >= 4:
            out.append(s)
    return out


def fit(regs, wx=1.0, wy=1.0):
    """(이름, 고리들) 목록을 중심 기준 정수 좌표로. 가로 ±wx, 세로 ±wy 안에 들어오게 맞춘다."""
    pts = [p for _, rs in regs for r in rs for p in r]
    lon0 = (min(p[0] for p in pts) + max(p[0] for p in pts)) / 2
    lat0 = (min(p[1] for p in pts) + max(p[1] for p in pts)) / 2
    k = math.cos(math.radians(lat0))
    proj = lambda p: ((p[0] - lon0) * k, p[1] - lat0)
    m = max(max(abs(proj(p)[0]) / wx, abs(proj(p)[1]) / wy) for p in pts)
    return [{"n": name, "p": [[round(c / m * 1000) for p in r for c in proj(p)] for r in rs]} for name, rs in sorted(regs)]


def sub(path, code, tol, min_area):
    """한 시도 안의 시군구. 구로 나뉜 시는 합친다."""
    from shapely.geometry import shape, mapping
    from shapely.ops import unary_union
    groups = {}
    for f in json.load(open(path, encoding="utf-8"))["features"]:
        pr = f["properties"]
        if not pr["code"].startswith(code):
            continue
        n = pr["name"]
        if code != "11" and "시" in n[:-1]:      # "수원시장안구" → "수원시"
            n = n[:n.index("시", 1) + 1]
        groups.setdefault(n, []).append(shape(f["geometry"]).buffer(0))
    regs = []
    for n, gs in groups.items():
        g = mapping(unary_union([x.buffer(1e-4) for x in gs]).buffer(-1e-4))   # 구 사이의 실틈을 메우고 합친다
        regs.append((n[:-1] if len(n) > 2 else n, rings_of(json.loads(json.dumps(g)), tol, min_area)))
    return fit(regs, .8, .95)


def main():
    geo = json.load(open(sys.argv[1], encoding="utf-8"))
    regs = [(SHORT[f["properties"]["name"]], rings_of(f["geometry"], TOL, MIN_AREA)) for f in geo["features"]]
    data = fit(regs)
    subs = {"서울": sub(sys.argv[2], "11", TOL / 6, MIN_AREA / 400), "경기": sub(sys.argv[2], "31", TOL / 2, MIN_AREA / 60)}
    n = lambda d: sum(len(r) // 2 for x in d for r in x["p"])
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "prototype", "map.js")
    dump = lambda d: json.dumps(d, ensure_ascii=False, separators=(",", ":"))
    with open(out, "w", encoding="utf-8") as f:
        f.write("// scripts/build_map.py가 만든 파일. 시도 경계와 서울 구·경기 시군 경계(통계청, 2013년 기준)를 단순화한 것.\n")
        f.write("window.KR_MAP=" + dump(data) + ";\n")
        f.write("window.KR_SUB=" + dump(subs) + ";\n")
    print(f"{len(data)}개 시도 꼭짓점 {n(data)}개, " + ", ".join(f"{k} {len(v)}곳 {n(v)}개" for k, v in subs.items()) + f", {os.path.getsize(out)}바이트", file=sys.stderr)


if __name__ == "__main__":
    main()
