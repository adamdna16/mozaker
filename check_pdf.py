import pymupdf

doc = pymupdf.open("data/arabic_g3.pdf")
total = len(doc)

with_text = 0
for i in range(total):
    if len(doc[i].get_text().strip()) > 50:
        with_text += 1

print("pages:", total)
print("pages with real text:", with_text)