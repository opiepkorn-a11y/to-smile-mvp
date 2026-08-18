# main.py

from fastapi import FastAPI

app = FastAPI()

@app.get("/")
def startseite():
    return {"status": "To Smile MVP läuft"}
