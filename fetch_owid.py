"""仮想地球ガチャ用のデータ集め（数値データ）
OWID（Our World in Data）のグラフのCSVと、World Bank のデータを取ってきて保存する。
  data/owid/<名前>.csv : OWIDのCSV（列は entity, code(ISO3), year, 値）
  data/wb/lowland.csv  : 標高5m未満の土地の割合（%、国ごとの最新値）
  data/wb/countries.csv: World Bank の国コード一覧（ISO2 と ISO3 の対応）
"""
import csv
import json
import time
import urllib.request
from pathlib import Path

HEADERS = {"User-Agent": "VirtualEarthGacha/1.0 (student project)"}
OWID = "https://ourworldindata.org/grapher/{}.csv?useColumnShortNames=true"
MINERALS = "minerals.csv?metric=reserves&mineral={}&useColumnShortNames=true"
WB = "https://api.worldbank.org/v2/"

# 保存名: OWIDのグラフ名（とオプション）
CHARTS = {
    "population": "population-with-un-projections",   # 2026年の値（国連の推計）を使う
    "gdp_per_capita": "gdp-per-capita-worldbank",     # 1人あたりGDP（購買力平価、2021年国際ドル）
    "gdp_per_capita_maddison": "gdp-per-capita-maddison",  # 上が欠けている国（北朝鮮など）の補い用
    "oil": "oil-production-by-country",               # TWh
    "gas": "gas-production-by-country",               # TWh
    "coal": "coal-production-by-country",             # TWh
    "cereal": "cereal-production",                    # トン
    "water_per_capita": "renewable-water-resources-per-capita",  # m³/人
}
MINERAL_NAMES = {"iron_ore": "iron_ore", "copper": "copper",
                 "lithium": "lithium", "rare_earths": "rare_earths"}  # 埋蔵量（トン）


def get(url):
    req = urllib.request.Request(url, headers=HEADERS)
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as res:
                return res.read()
        except Exception as e:
            if attempt == 3:
                raise
            print(f"    失敗（{e}）。やり直します…")
            time.sleep(5 * (attempt + 1))


def save_owid(out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    urls = {name: OWID.format(slug) for name, slug in CHARTS.items()}
    urls.update({f"mineral_{name}": "https://ourworldindata.org/grapher/" + MINERALS.format(m)
                 for name, m in MINERAL_NAMES.items()})
    for name, url in urls.items():
        data = get(url)
        (out_dir / f"{name}.csv").write_bytes(data)
        lines = data.decode("utf-8").splitlines()
        print(f"OWID  {name:22s} {len(lines) - 1:6d}行  列: {lines[0]}")
        time.sleep(1)


def wb_json(path):
    """World Bank API（JSON）を全ページ読む"""
    rows, page = [], 1
    while True:
        sep = "&" if "?" in path else "?"
        meta, items = json.loads(get(f"{WB}{path}{sep}format=json&per_page=20000&page={page}"))
        rows += items or []
        if page >= meta["pages"]:
            return rows
        page += 1


def save_wb(out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)

    # 国コードの一覧（地域のまとまりは除く）
    countries = [c for c in wb_json("country") if c["region"]["value"].strip() != "Aggregates"]
    with open(out_dir / "countries.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["iso3", "iso2", "name"])
        for c in countries:
            w.writerow([c["id"], c["iso2Code"], c["name"]])
    print(f"WB    countries              {len(countries):6d}行")

    # 標高5m未満の土地の割合：国ごとに一番新しい年の値
    latest = {}
    for r in wb_json("country/all/indicator/AG.LND.EL5M.ZS"):
        if r["value"] is None:
            continue
        code, year = r["countryiso3code"], int(r["date"])
        if code and (code not in latest or year > latest[code][0]):
            latest[code] = (year, r["value"])
    with open(out_dir / "lowland.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["iso3", "year", "lowland_pct"])
        for code, (year, v) in sorted(latest.items()):
            w.writerow([code, year, v])
    print(f"WB    lowland                {len(latest):6d}行")


def main():
    base = Path(__file__).resolve().parent / "data"
    save_owid(base / "owid")
    save_wb(base / "wb")
    print("完了")


if __name__ == "__main__":
    main()
