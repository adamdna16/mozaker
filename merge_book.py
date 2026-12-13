import os
import glob

files = sorted(glob.glob("ocr_g3/page_*.txt"))

with open("data/arabic_g3.txt", "w", encoding="utf-8") as out:
    for p in files:
        n = int(os.path.basename(p)[5:8])
        out.write(f"\n\n=== صفحة {n} ===\n")
        with open(p, encoding="utf-8") as f:
            out.write(f.read())

print(len(files), "pages merged")