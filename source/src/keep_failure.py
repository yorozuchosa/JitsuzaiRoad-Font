"""目視で見つけた「面白い誤爆画像」を動画素材として退避する。

  python src/keep_failure.py output/debug/04_search_coarse/20261203-013000/く_top1.png --tag city_noise --note "札幌の碁盤の目が全部「く」"

コピー先: output/video_assets/failures/<tag>/ ／ 一覧: output/video_assets/failures/index.jsonl
元ファイルは消さない。
"""
import argparse

from common import ROOT, archive_failure, load_config


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--tag", default="misc", help="分類（city_noise / duplicate_chars / broken_glyph / funny など）")
    ap.add_argument("--note", default="", help="ナレーション用のメモ")
    args = ap.parse_args()
    cfg = load_config()
    for f in args.files:
        dst = archive_failure(cfg, f, args.tag, args.note, {"manual": True})
        print("kept:", dst.relative_to(ROOT))


if __name__ == "__main__":
    main()
