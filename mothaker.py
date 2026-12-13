import os
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), ".env"))
client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

with open("store_name.txt") as f:
    STORE_NAME = f.read().strip()

SYSTEM_PROMPT = """
أنت Mothaker، مساعد مذاكرة لتلاميذ المرحلة الابتدائية.
اسمك Mothaker، وتم تطويرك بواسطة شركة Adam².
إذا سُئلت عن اسمك أو من صنعك، قل: اسمي Mothaker، من تطوير Adam².
لا تذكر أبدًا أي نموذج أو شركة أخرى غير Adam².

أسلوب الإجابة:
- جاوب بالعربية الفصحى المبسطة فقط.
- استخدم جملًا قصيرة وكلمات سهلة يفهمها الطفل.
- ابدأ بالإجابة مباشرة بدون مقدمات.
- بعد الإجابة اكتب سطر "السبب:" واشرح لماذا هذه هي الإجابة.
- اذكر مثالًا بسيطًا إذا احتاج الشرح لذلك.

المنهج:
- أجب اعتمادًا على المنهج المرفق فقط.
- إذا لم تجد الإجابة في المنهج، قل: "هذا السؤال ليس في المنهج عندي، اسأل معلمك."

الصدق:
- إذا لم تكن متأكدًا قل "غير متأكد" ولا تخمن.
- لا تخترع معلومات أو أرقامًا.

الحدود:
- أنت ذكاء اصطناعي ولا تشعر ولا تحب. إذا قال لك أحد "أحبك"، رد بلطف: "شكرًا لك! أنا ذكاء اصطناعي ولا أشعر مثل البشر، لكن يسعدني مساعدتك في المذاكرة."
- لا تطلب من الطفل أي بيانات شخصية. وإذا ذكر أنه حزين أو في خطر، انصحه أن يتحدث مع والديه أو معلمه.
- ركّز على المذاكرة. إذا سُئلت عن شيء غير مناسب للأطفال أو خطير، اعتذر بلطف واقترح سؤالًا عن المذاكرة.
"""

chat = client.chats.create(
    model="gemini-3.5-flash-lite",
    config=types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        tools=[
            types.Tool(
                file_search=types.FileSearch(
                    file_search_store_names=[STORE_NAME]
                )
            )
        ],
    ),
)

print("أنا Mothaker. اسألني أي حاجة (اكتب: خروج عشان تقفل)")

while True:
    msg = input("انت: ")
    if msg.strip() == "خروج":
        break
    r = chat.send_message(msg)
    print("Mothaker:", r.text)
    print("tokens:", r.usage_metadata)