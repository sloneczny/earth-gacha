"""仮想地球ガチャ用のデータ集め
193か国（課題4のlist.txt）について、
日本語版WikipediaのAPIから次の2つを取ってきて data/raw/ に保存する。
  - head : 記事の冒頭部分（インフォボックス＋最初の段落）のウィキテキスト
  - text : 記事全体のプレーンテキスト
"""
import json
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://ja.wikipedia.org/w/api.php"
HEADERS = {"User-Agent": "VirtualEarthGacha/1.0 (student project for https://tatsy.github.io/1284-sds-prog2/)"}

# 課題4で曖昧さ回避ページになっていた国は、正しい記事名に直す
FIX = {"ジョージア": "ジョージア (国)", "タイ": "タイ王国", "マリ": "マリ共和国",
       "ミクロネシア": "ミクロネシア連邦"}


def load_country_names():
    """課題4の countries.tar.gz から list.txt を読む"""
    tar_path = Path(__file__).resolve().parent.parent / "countries.tar.gz"
    with tarfile.open(tar_path) as tar:
        f = tar.extractfile("countries/list.txt")
        return [line.strip() for line in f.read().decode("utf-8").splitlines() if line.strip()]


def fetch(title):
    params = {
        "action": "query", "format": "json", "formatversion": 2, "redirects": 1,
        "titles": title, "prop": "extracts|revisions|pageprops", "explaintext": 1,
        "ppprop": "disambiguation",
        "rvprop": "content", "rvslots": "main", "rvsection": 0,
    }
    url = API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=HEADERS)
    for attempt in range(6):  # アクセス制限にかかったら、待ってからやり直す
        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                data = json.loads(res.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as e:
            if e.code not in (429, 503) or attempt == 5:
                raise
            wait = int(e.headers.get("Retry-After") or 10 * (attempt + 1))
            print(f"    アクセス制限中（{e.code}）。{wait}秒待ってやり直します…")
            time.sleep(wait)
    page = data["query"]["pages"][0]
    if page.get("missing"):
        raise ValueError(f"記事が見つからない: {title}")
    return {
        "title": page["title"],
        "disambiguation": "disambiguation" in page.get("pageprops", {}),
        "head": page["revisions"][0]["slots"]["main"]["content"],
        "text": page.get("extract", ""),
    }


def main():
    out_dir = Path(__file__).resolve().parent / "data" / "raw"
    out_dir.mkdir(parents=True, exist_ok=True)

    targets = [(name, FIX.get(name, name), False) for name in load_country_names()]

    for i, (name, title, legend) in enumerate(targets, 1):
        path = out_dir / f"{name}.json"
        if path.exists():  # 途中で止まっても、取得済みの国は飛ばして再開できる
            continue
        try:
            info = fetch(title)
        except Exception as e:
            print(f"[{i}/{len(targets)}] 失敗: {name} ({e})")
            continue
        info.update({"name": name, "legend": legend})
        path.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
        mark = "  ※曖昧さ回避ページ" if info["disambiguation"] else ""
        print(f"[{i}/{len(targets)}] {name} → {info['title']}  ({len(info['text']):,}文字){mark}")
        time.sleep(1.5)  # Wikipediaに負担をかけないよう少し待つ

    done = len(list(out_dir.glob("*.json")))
    print(f"完了: {done} / {len(targets)} か国")
    bad = [p.stem for p in out_dir.glob("*.json")
           if json.loads(p.read_text(encoding="utf-8")).get("disambiguation")]
    if bad:
        print("曖昧さ回避ページになった国:", "、".join(bad))


if __name__ == "__main__":
    main()
