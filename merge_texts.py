import os
import sys

folder = sys.argv[1]            # فولدر النصوص
output = sys.argv[2]            # الملف الناتج
keyword = sys.argv[3] if len(sys.argv) > 3 else ""   # كلمة في اسم الملف لتحديد الصف

files = sorted(
    f for f in os.listdir(folder)
    if f.endswith(".txt") and keyword in f
)
print("files found:", len(files))

with open(output, "w", encoding="utf-8") as out:
    for name in files:
        out.write(f"\n\n=== {name} ===\n")
        with open(os.path.join(folder, name), encoding="utf-8", errors="ignore") as f:
            out.write(f.read())

with open(output, encoding="utf-8") as f:
    print(f.read()[:400])