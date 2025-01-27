import os
import requests
from functools import lru_cache

class EmbeddingService:
    def __init__(self):
        self.api_url = "https://api-inference.huggingface.co/models/sentence-transformers/all-MiniLM-L6-v2"
        self.headers = {"Authorization": f"Bearer {os.getenv('HF_API_KEY')}"}

    @lru_cache(maxsize=1000)
    def create_embedding(self, text):
        response = requests.post(
            self.api_url, 
            headers=self.headers, 
            json={"inputs": text}
        )
        return response.json()

    def create_embeddings(self, texts):
        return [self.create_embedding(text) for text in texts]