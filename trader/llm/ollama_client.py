from dataclasses import dataclass
from trader.llm.providers import chat_ollama


@dataclass(frozen=True)
class OllamaLLMClient:
    base_url: str
    model: str
    timeout_seconds: int = 120

    def chat(self, *, system: str, user: str) -> str:
        return chat_ollama(
            base_url=self.base_url,
            model=self.model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user}
            ],
            timeout_seconds=self.timeout_seconds
        )