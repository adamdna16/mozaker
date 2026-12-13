import os
from dotenv import dotenv_values

path = os.path.join(os.path.dirname(__file__), ".env")
print("file exists:", os.path.exists(path))
print("variable names:", list(dotenv_values(path).keys()))