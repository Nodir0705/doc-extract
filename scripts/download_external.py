"""Download external real-world receipt datasets into data/external/.

    python scripts/download_external.py uzbek cord sroie cdek

- uzbek: Adilov001/receipt-ocr (GitHub). Real Uzbek fiscal receipts, ~80 photos + JSON ground truth.
         NO LICENSE in the repo -> use only for private evaluation, never redistribute.
- cord:  naver-clova-ix/cord-v2 (Hugging Face, CC-BY-4.0). Indonesian receipts, line-item labels.
         Only the test split (100 receipts, 234 MB) - enough for evaluation.
- sroie: Voxel51/scanned_receipts (Hugging Face, CC-BY-4.0). ICDAR-2019 SROIE scanned receipts,
         labels: company, address, date, total.
- cdek:  cdek-ocr/receipt-ocr-ru (Hugging Face, MIT). Real photos of Russian receipts, labels: seller,
         INN, date, total, items. Only val (DEV) and test (SEALED), ~490 MB; the train split is not used.

Already-downloaded files are skipped, so the script can be re-run after a network failure.
"""

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

OUT = Path("data/external")


def fetch(url: str, dest: Path, retries: int = 8) -> None:
    if dest.exists() and dest.stat().st_size > 0:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")      # write to .part first: no half files on failure
    for attempt in range(1, retries + 1):
        have = tmp.stat().st_size if tmp.exists() else 0
        # HTTP Range header: ask the server only for the bytes we don't have yet (resume).
        req = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                resumed = r.status == 206                 # 206 Partial Content = server supports resume
                with open(tmp, "ab" if resumed else "wb") as f:
                    while chunk := r.read(1 << 20):
                        f.write(chunk)
            tmp.rename(dest)
            return
        except urllib.error.HTTPError as e:
            if e.code == 416:                             # range not satisfiable: already complete
                tmp.rename(dest)
                return
            raise
        except (OSError, urllib.error.URLError) as e:
            wait = min(60, 2 ** attempt)                  # exponential backoff: 2, 4, 8 ... seconds
            print(f"  network error ({e}); retry {attempt}/{retries} in {wait}s", flush=True)
            time.sleep(wait)
    raise RuntimeError(f"failed to download {url}")


def list_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.load(r)


def uzbek() -> None:
    repo = "Adilov001/receipt-ocr"
    tree = list_json(f"https://api.github.com/repos/{repo}/git/trees/HEAD?recursive=1")["tree"]
    files = [x["path"] for x in tree if x["type"] == "blob" and x["path"].startswith("data/")]
    for i, path in enumerate(files, 1):
        fetch(f"https://raw.githubusercontent.com/{repo}/HEAD/{path}", OUT / "uzbek" / path.removeprefix("data/"))
        print(f"uzbek {i}/{len(files)} {path}", flush=True)


def hf_dataset(name: str, repo: str, keep) -> None:
    info = list_json(f"https://huggingface.co/api/datasets/{repo}")
    files = [s["rfilename"] for s in info["siblings"] if keep(s["rfilename"])]
    for i, path in enumerate(files, 1):
        fetch(f"https://huggingface.co/datasets/{repo}/resolve/main/{path}", OUT / name / path)
        print(f"{name} {i}/{len(files)} {path}", flush=True)


if __name__ == "__main__":
    for name in sys.argv[1:] or ["uzbek", "cord", "sroie"]:
        if name == "uzbek":
            uzbek()
        elif name == "cord":
            hf_dataset("cord", "naver-clova-ix/cord-v2", lambda p: p.startswith("data/test-") or p == "README.md")
        elif name == "cord-val":     # 100 receipts used as DEV data (CORD test stays untouched)
            hf_dataset("cord", "naver-clova-ix/cord-v2", lambda p: p.startswith("data/validation-"))
        elif name == "sroie":
            hf_dataset("sroie", "Voxel51/scanned_receipts", lambda p: p.startswith("data/") or p.endswith(".json"))
        elif name == "cdek":         # Russian receipts: val = DEV, test = SEALED
            hf_dataset("cdek-ocr-ru", "cdek-ocr/receipt-ocr-ru",
                       lambda p: p.startswith(("data/val-", "data/test-")) or p == "README.md")
        print(f"done: {name}", flush=True)
