"""仮想地球ガチャ：各国のランクとパラメータを data/countries.js にまとめる
入力
  data/raw/<国名>.json : Wikipediaの記事（fetch_data.py）
  data/owid/*.csv      : OWIDの数値データ（fetch_owid.py）
  data/wb/*.csv        : World Bankの国コード一覧と低地の割合（fetch_owid.py）
  data/rank_table.json : 1万回シミュレーションで作ったランクの表（あれば。index.html の確認モードで作る）
出力
  data/countries.js    : const COUNTRIES = [...]; const WORLD = {...}; const RANK_TABLE = {...};
"""
import csv
import json
import math
import re
from pathlib import Path

import pandas as pd

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"

# ---------------------------------------------------------------- 国コード
# 基本情報の表の ccTLD（.jp など）を ISO2 として使う。読めない国・例外だけ手で直す
ISO2_FIX = {"日本": "JP", "ガボン": "GA"}
CCTLD_FIX = {"UK": "GB"}

# ---------------------------------------------------------------- 政治体制
# 記事の最初の一文と元首の肩書きから、4つの型に分ける（上から順に判定）
REGIMES = ["民主制", "君主制", "社会主義", "軍事独裁"]
# 肩書きや一文からは分からないが、2026年時点で軍事政権の国だけ手で直す
REGIME_FIX = {"ブルキナファソ": "軍事独裁", "ニジェール": "軍事独裁",
              "スリランカ": "民主制"}  # 正式名「民主社会主義共和国」の「社会主義」に反応してしまうため

# ---------------------------------------------------------------- 好戦度・因縁
WAR_WORDS = ["戦争", "紛争", "侵攻", "内戦", "侵略", "軍事衝突", "武力衝突", "戦闘"]
# 記事の中でよく使われる別名（因縁を数えるときに使う）
ALIASES = {
    "アメリカ合衆国": ["アメリカ", "米国"], "中華人民共和国": ["中国"], "ロシア連邦": ["ロシア", "ソ連", "ソビエト連邦"],
    "イギリス": ["英国"], "韓国": ["大韓民国"], "北朝鮮": ["朝鮮民主主義人民共和国"], "タイ": ["タイ王国"],
    "南アフリカ共和国": ["南アフリカ"], "中央アフリカ": ["中央アフリカ共和国"], "コモロ連合": ["コモロ"],
    "ミクロネシア": ["ミクロネシア連邦"], "ジョージア": ["グルジア"], "北マケドニア": ["マケドニア"],
    "チェコ": ["チェコ共和国"], "エスワティニ": ["スワジランド"], "ミャンマー": ["ビルマ"],
}

# ---------------------------------------------------------------- ランク
RANK_CUTS = [(0.10, "A"), (0.30, "B"), (0.60, "C"), (0.85, "D"), (1.01, "E")]
FIELDS = ["pop", "tech", "energy", "mineral", "food", "water"]
FIELD_JA = {"pop": "人口", "tech": "技術", "energy": "エネルギー", "mineral": "鉱物", "food": "食料", "water": "水"}
MINERALS = ["iron_ore", "copper", "lithium", "rare_earths"]


def strip_links(s):
    """[[記事|表示]] → 表示、{{...}} と <ref> を取り除く"""
    s = re.sub(r"<ref[^>]*/>|<ref[^>]*>.*?</ref>", "", s)
    s = re.sub(r"\{\{仮リンク\|([^|{}]*)[^{}]*\}\}", r"\1", s)  # {{仮リンク|表示|en|...}} → 表示
    s = re.sub(r"\{\{[^{}]*\}\}", "", s)
    return re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", s).strip()


def infobox(head, key):
    m = re.search(rf"\|\s*{key}\s*=\s*([^\n]*)", head)
    return m.group(1) if m else ""


def parse_area(text):
    """'377,973.68' '10万3000' '272万4,900' '851.2万' などを km² の数に"""
    s = strip_links(text).replace(",", "").replace(" ", "")
    m = re.match(r"([\d.]+)(?:万([\d.]*))?", s)
    if not m:
        return 0.0
    if "万" in m.group(0):
        return float(m.group(1)) * 10000 + float(m.group(2) or 0)
    return float(m.group(1))


def first_sentence(text):
    s = text.split("。")[0]
    for _ in range(3):  # 読み仮名などの（…）を取り除く
        s = re.sub(r"（[^（）]*）|\([^()]*\)", "", s)
    return s


def classify_regime(name, title, sentence):
    if name in REGIME_FIX:
        return REGIME_FIX[name]
    if "社会主義" in sentence or "国家主席" in title:
        return "社会主義"
    if re.search(r"軍|移行|暫定|最高指導者|主権評議会", title):
        return "軍事独裁"
    if re.search(r"首長|スルタン|スルターン|マリク", title) or "絶対君主" in sentence or "首長国" in sentence:
        return "君主制"
    if re.search(r"国王|公|龍王|天皇", title) and not re.search(r"立憲君主|議会君主", sentence):
        return None  # 君主はいるが一文に体制が書かれていない → 呼び出し側で記事の冒頭を見る
    return "民主制"  # 共和制・立憲君主制（議会が政治を行う国）


def rank_letters(values):
    """193か国の中の順位でA〜E。0やデータなしはE"""
    order = sorted(range(len(values)), key=lambda i: -values[i])
    out = ["E"] * len(values)
    for pos, i in enumerate(order):
        if values[i] <= 0:
            continue
        p = pos / len(values)
        out[i] = next(r for cut, r in RANK_CUTS if p < cut)
    return out


def latest(df, col, codes, min_year=2010, max_year=2026):
    """国ごとに、max_year以前で一番新しい値"""
    d = df[(df.year >= min_year) & (df.year <= max_year) & df[col].notna() & df.code.isin(codes)]
    d = d.sort_values("year").groupby("code").tail(1)
    return dict(zip(d.code, d[col])), dict(zip(d.code, d.year))


def owid(name):
    df = pd.read_csv(DATA / "owid" / f"{name}.csv")
    return df, df.columns[3]


def main():
    # ---- Wikipediaの記事
    wb = {r["iso2"]: r for r in csv.DictReader(open(DATA / "wb" / "countries.csv", encoding="utf-8"))}
    countries = []
    for path in sorted((DATA / "raw").glob("*.json")):
        d = json.loads(path.read_text(encoding="utf-8"))
        head, text, name = d["head"], d["text"], d["name"]
        m = re.search(r"ccTLD\s*=\s*\[\[\.([a-z]{2})\]\]", head)
        iso2 = ISO2_FIX.get(name) or CCTLD_FIX.get(m.group(1).upper(), m.group(1).upper())
        raw_title = infobox(head, "元首等肩書")
        title = strip_links(raw_title)
        if "最高指導者" in raw_title:  # イランは注釈の中に「最高指導者」と書かれている
            title += "（最高指導者）"
        sentence = first_sentence(text)
        regime = classify_regime(name, title, sentence)
        if regime is None:  # 国王などがいるが、一文に体制が書かれていない国
            regime = "民主制" if re.search(r"立憲君主|議会君主|英連邦王国", text[:600]) else "君主制"
        countries.append({
            "name": name, "iso2": iso2.lower(), "iso3": wb[iso2]["iso3"],
            "area": parse_area(infobox(head, "面積値")),
            "regime": regime, "_title": title, "_text": text,
        })
    codes = {c["iso3"] for c in countries}

    # ---- OWID
    pop_df = pd.read_csv(DATA / "owid" / "population.csv")
    proj = "population__sex_all__age_all__variant_medium__projected"
    est = "population__sex_all__age_all__variant_estimates"
    pop, _ = latest(pop_df, proj, codes)
    pop2050, _ = latest(pop_df, proj, codes, min_year=2050, max_year=2050)

    gdp_df, gdp_col = owid("gdp_per_capita")
    gdppc, _ = latest(gdp_df, gdp_col, codes)
    mad_df, mad_col = owid("gdp_per_capita_maddison")
    mad, _ = latest(mad_df, mad_col, codes)
    # Maddison を World Bank の単位に揃える比率（両方ある国の中央値）
    ratio = pd.Series([gdppc[k] / mad[k] for k in gdppc if k in mad and mad[k] > 0]).median()

    energy = {k: 0.0 for k in codes}
    for src in ["oil", "gas", "coal"]:
        df, col = owid(src)
        vals, _ = latest(df, col, codes)
        for k, v in vals.items():
            energy[k] += v

    cereal_df, cereal_col = owid("cereal")
    cereal, _ = latest(cereal_df, cereal_col, codes)

    water_df, water_col = owid("water_per_capita")
    water_pc, water_year = latest(water_df, water_col, codes)
    h = pop_df[pop_df[est].notna()]
    pop_hist = dict(zip(zip(h.code, h.year), h[est]))  # (国コード, 年) → その年の人口

    mineral_share = {k: {} for k in codes}
    for mname in MINERALS:
        df, col = owid(f"mineral_{mname}")
        world_rows = df[df.entity == "World"].sort_values("year")
        for k, v in latest(df, col, codes)[0].items():
            year_world = world_rows[world_rows.year <= 2026][col].iloc[-1]
            mineral_share[k][mname] = 100.0 * v / year_world

    low = {r["iso3"]: float(r["lowland_pct"]) for r in csv.DictReader(open(DATA / "wb" / "lowland.csv", encoding="utf-8"))}

    for c in countries:
        k = c["iso3"]
        c["pop"] = float(pop.get(k, 0))
        # 人口の伸び率（国連推計の2026→2050年を1年あたりに直したもの）
        c["growth"] = math.log(pop2050[k] / c["pop"]) / 24 if pop2050.get(k) and c["pop"] else 0.0
        c["gdppc_data"] = k in gdppc
        if k in gdppc:
            c["gdppc"] = float(gdppc[k])
        elif k in mad:
            c["gdppc"] = float(mad[k] * ratio)
        else:
            c["gdppc"] = None  # あとで最低値を入れる
        c["energy"] = float(energy.get(k, 0))
        c["minerals"] = {m: round(mineral_share[k].get(m, 0.0), 3) for m in MINERALS}
        c["mineral"] = sum(c["minerals"].values())
        c["food"] = float(cereal.get(k, 0))
        if k in water_pc:
            p = pop_hist.get((k, int(water_year[k])), c["pop"])
            c["water"] = float(water_pc[k] * p)
        else:
            c["water"] = 0.0
        c["lowland"] = low.get(k, 0.0)
    gmin = min(c["gdppc"] for c in countries if c["gdppc"] is not None)
    for c in countries:
        if c["gdppc"] is None:
            c["gdppc"] = gmin

    # ---- 好戦度：戦争関係の単語の割合を、193か国の中の順位で0〜1に
    for c in countries:
        n = sum(c["_text"].count(w) for w in WAR_WORDS)
        c["_war_rate"] = n / max(len(c["_text"]), 1) * 10000
    order = sorted(countries, key=lambda c: c["_war_rate"])
    for i, c in enumerate(order):
        c["war"] = round(i / (len(order) - 1), 3)

    # ---- 因縁：相手の国名が自分の記事に出てくる回数（1万字あたり）。2国で平均して0〜1に
    names = {c["name"]: i for i, c in enumerate(countries)}
    alias_to = {}
    for c in countries:
        for a in [c["name"]] + ALIASES.get(c["name"], []):
            alias_to[a] = names[c["name"]]
    kata = r"[ァ-ヶー・]"
    pattern = re.compile(rf"(?<!{kata})(" + "|".join(sorted(map(re.escape, alias_to), key=len, reverse=True)) + rf")(?!{kata})")
    n = len(countries)
    rate = [[0.0] * n for _ in range(n)]
    for i, c in enumerate(countries):
        for m in pattern.finditer(c["_text"]):
            j = alias_to[m.group(1)]
            if j != i:
                rate[i][j] += 1
        for j in range(n):
            rate[i][j] *= 10000 / max(len(c["_text"]), 1)
    pair = {}
    for i in range(n):
        for j in range(i + 1, n):
            v = (rate[i][j] + rate[j][i]) / 2
            if v > 0:
                pair[(i, j)] = v
    top = sorted(pair.values())[int(len(pair) * 0.99)]  # 上位1%を1とする
    for c in countries:
        c["grudge"] = {}
    for (i, j), v in pair.items():
        g = round(min(1.0, v / top), 2)
        if g >= 0.02:
            countries[i]["grudge"][j] = g
            countries[j]["grudge"][i] = g

    # ---- ランク
    metric = {"pop": "pop", "tech": "gdppc", "energy": "energy", "mineral": "mineral", "food": "food", "water": "water"}
    for f in FIELDS:
        vals = [c[metric[f]] if (f != "tech" or c["gdppc_data"]) else 0 for c in countries]
        for c, r in zip(countries, rank_letters(vals)):
            c.setdefault("rank", {})[f] = r

    # ---- 世界全体の値（193か国の合計）
    world = {
        "pop": sum(c["pop"] for c in countries),
        "energy": sum(c["energy"] for c in countries),
        "food": sum(c["food"] for c in countries),
        "water": sum(c["water"] for c in countries),
        # 技術レベルの換算に使う「現実のトップ」：人口1000万人以上の国の最大値
        # （シンガポールやアイルランドのような小さな国で決まらないように）
        "top_gdppc": max(c["gdppc"] for c in countries if c["pop"] >= 1e7 and c["gdppc_data"]),
        "top_name": max((c for c in countries if c["pop"] >= 1e7 and c["gdppc_data"]), key=lambda c: c["gdppc"])["name"],
    }

    # ---- 書き出し
    out = []
    for c in countries:
        out.append({
            "name": c["name"], "iso2": c["iso2"], "regime": c["regime"],
            "pop": round(c["pop"]), "growth": round(c["growth"], 5), "gdppc": round(c["gdppc"], 1), "area": round(c["area"], 1),
            "energy": round(c["energy"], 2), "minerals": c["minerals"], "food": round(c["food"]),
            "water": round(c["water"]), "lowland": round(c["lowland"], 2), "war": c["war"],
            "grudge": {str(k): v for k, v in sorted(c["grudge"].items())}, "rank": c["rank"],
        })
    rank_path = DATA / "rank_table.json"
    rank_table = json.loads(rank_path.read_text(encoding="utf-8")) if rank_path.exists() else None
    js = ("// build_params.py が自動で作るファイル（手で編集しない）\n"
          f"const COUNTRIES = {json.dumps(out, ensure_ascii=False, separators=(',', ':'))};\n"
          f"const WORLD = {json.dumps(world, ensure_ascii=False)};\n"
          f"const RANK_TABLE = {json.dumps(rank_table, ensure_ascii=False)};\n")
    (DATA / "countries.js").write_text(js, encoding="utf-8")
    print(f"data/countries.js を書き出しました（{len(out)}か国、{len(js) // 1024}KB、ランク表: {'あり' if rank_table else 'なし'}）\n")

    report(countries, world, ratio)


def report(countries, world, ratio):
    """主要国のランク一覧などを表示して、妥当か確かめる"""
    show = ["日本", "アメリカ合衆国", "中華人民共和国", "インド", "ロシア連邦", "ドイツ", "イギリス", "フランス",
            "ブラジル", "インドネシア", "サウジアラビア", "イラン", "オーストラリア", "カナダ", "チリ", "ナイジェリア",
            "エジプト", "韓国", "北朝鮮", "シンガポール", "モルディブ", "ツバル", "バングラデシュ", "オランダ"]
    by = {c["name"]: c for c in countries}
    print(f"{'国':<10}{'人口':>4}{'技術':>4}{'エネ':>4}{'鉱物':>4}{'食料':>4}{'水':>4}   体制    好戦度  国土(km²)  低地%")
    for s in show:
        c = by[s]
        r = c["rank"]
        print(f"{s:<10}" + "".join(f"{r[f]:>5}" for f in FIELDS) +
              f"   {c['regime']:<6}{c['war']:>6.2f}{c['area']:>12,.0f}{c['lowland']:>7.1f}")

    print("\nランクごとの国数:", {FIELD_JA[f]: "".join(f"{x}{sum(c['rank'][f] == x for c in countries)} " for x in "ABCDE") for f in FIELDS})

    print("\n政治体制:", {r: sum(c["regime"] == r for c in countries) for r in REGIMES})
    for r in REGIMES[1:]:
        print(f"  {r}: " + "、".join(c["name"] for c in countries if c["regime"] == r))

    print("\n好戦度の高い国:", "、".join(f"{c['name']}({c['war']:.2f})" for c in sorted(countries, key=lambda c: -c["war"])[:12]))
    print("好戦度の低い国:", "、".join(c["name"] for c in sorted(countries, key=lambda c: c["war"])[:10]))

    pairs = sorted({(min(i, j), max(i, j), g) for i, c in enumerate(countries) for j, g in c["grudge"].items()}, key=lambda t: -t[2])
    print("\n因縁の強い組み合わせ:", "、".join(f"{countries[i]['name']}×{countries[j]['name']}({g})" for i, j, g in pairs[:15]))
    for s in ["日本", "サウジアラビア"]:
        i = list(by).index(s)
        g = sorted(by[s]["grudge"].items(), key=lambda t: -t[1])[:6]
        print(f"  {s}の因縁:", "、".join(f"{countries[j]['name']}({v})" for j, v in g))

    print("\n面積が読めなかった国:", [c["name"] for c in countries if c["area"] <= 0] or "なし")
    print("面積の大きい国:", "、".join(f"{c['name']} {c['area']:,.0f}" for c in sorted(countries, key=lambda c: -c["area"])[:5]))
    print("1人あたりGDPを補った国:", "、".join(f"{c['name']} {c['gdppc']:,.0f}" for c in countries if not c["gdppc_data"]),
          f"（Maddison→World Bank の比率 {ratio:.2f}）")
    print(f"\n世界（193か国の合計）: 人口 {world['pop'] / 1e8:.1f}億人、エネルギー {world['energy']:,.0f} TWh、"
          f"穀物 {world['food'] / 1e8:.1f}億トン、淡水 {world['water'] / 1e12:.1f}兆m³、"
          f"現実のトップの1人あたりGDP {world['top_gdppc']:,.0f}ドル（{world['top_name']}）")
    print("人口の伸び率（年）:", "、".join(f"{s} {by[s]['growth'] * 100:+.2f}%" for s in ["日本", "アメリカ合衆国", "中華人民共和国", "インド", "ナイジェリア", "韓国"]))


if __name__ == "__main__":
    main()
