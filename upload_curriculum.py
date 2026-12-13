import os
import time
from dotenv import load_dotenv
from google import genai

load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), ".env"))
client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

store = client.file_search_stores.create(
    config={"display_name": "arabic-curriculum"}
)
print("store created:", store.name)

op = client.file_search_stores.upload_to_file_search_store(
    file="data/arabic.pdf",
    file_search_store_name=store.name,
    config={"display_name": "arabic"},
)

while not op.done:
    print("indexing... please wait")
    time.sleep(5)
    op = client.operations.get(op)

with open("store_name.txt", "w") as f:
    f.write(store.name)

print("done. saved store name in store_name.txt")