import requests
import time
import re
from pathlib import Path
from bs4 import BeautifulSoup

root = Path(__file__).parent


def get(key, url):
    f = root / key
    if not f.exists():
        time.sleep(0.85)
        r = requests.get(url, timeout=(6, 18))
        r.raise_for_status()
        f.write_text(r.content.decode("utf-8"), encoding="utf-8")
    return BeautifulSoup(f.read_text(encoding="utf-8"), "html.parser")


if __name__ == "__main__":
    get("academy", "https://tftacademy.com/tierlist/comps")
    base = "https://www.pivottft.com"
    listing = get("list", base + "/comps/")
    assert "Set 19" in listing.title.text and "19.2b" in listing.title.text
    links = dict.fromkeys(
        t["href"]
        for t in listing.select("a[href]")
        if re.fullmatch(r"/comps/[\w-]+/", t["href"])
    )
    for i, path in enumerate(links, 1):
        try:
            page = get(path.split("/")[2] + ".html", base + path)
            print(i, path, page.title.text, flush=True)
        except requests.HTTPError as exc:
            print(exc)
            if exc.response.status_code in (403, 429):
                break
        except requests.RequestException as exc:
            print(exc)
