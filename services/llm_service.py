import httpx

class LocalLLM:

    def __init__(self, model="qwen2.5-coder:7b"):
        self.url = "http://localhost:11434/api/generate"
        self.model = model

    async def generate(self, prompt: str, format: str | None = None):

        payload = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": 0},
        }
        if format:
            payload["format"] = format

        async with httpx.AsyncClient(timeout=120) as client:
            response = await client.post(self.url, json=payload)

        return response.json()["response"]