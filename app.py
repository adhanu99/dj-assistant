import os, io, wave, hmac, subprocess
import httpx
from fastapi import FastAPI, Request, Response
from piper import PiperVoice

KEY = os.environ["GROQ_API_KEY"]
SECRET = os.environ["DEVICE_TOKEN"]
H = {"Authorization": f"Bearer {KEY}"}
voice = PiperVoice.load("/app/voice.onnx")
RATE = voice.config.sample_rate
app = FastAPI()

def to_wav(pcm):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
        w.writeframes(pcm)
    return b.getvalue()

@app.get("/")
def health():
    return {"ok": True}

@app.post("/talk")
async def talk(req: Request):
    if not hmac.compare_digest(req.headers.get("x-token", ""), SECRET):
        return Response(status_code=401)
    pcm = await req.body()
    if len(pcm) < 3200:
        return Response(status_code=400)
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.post("https://api.groq.com/openai/v1/audio/transcriptions",
            headers=H, files={"file": ("a.wav", to_wav(pcm), "audio/wav")},
            data={"model": "whisper-large-v3-turbo"})
        if r.status_code != 200:
            return Response(f"stt error {r.status_code}", status_code=502)
        text = r.json().get("text", "").strip()
        if not text:
            return Response(status_code=204)

        r = await c.post("https://api.groq.com/openai/v1/chat/completions",
            headers=H, json={
              "model": "llama-3.1-8b-instant",
              "messages": [
                {"role": "system", "content": "You are DJ, a voice assistant. Answer in max 2 short sentences."},
                {"role": "user", "content": text}]})
        if r.status_code != 200:
            return Response(f"llm error {r.status_code}", status_code=502)
        reply = r.json()["choices"][0]["message"]["content"]

    raw = b"".join(voice.synthesize_stream_raw(reply))
    out = subprocess.run(
        ["ffmpeg", "-f", "s16le", "-ar", str(RATE), "-ac", "1", "-i", "pipe:0",
         "-f", "s16le", "-ar", "44100", "-ac", "2", "pipe:1"],
        input=raw, capture_output=True).stdout
    return Response(out, media_type="application/octet-stream")
