import os
import requests
from bs4 import BeautifulSoup
import re
from functools import lru_cache
from time import sleep  # Fix the time import

class EmbeddingService:
    def __init__(self):
        self.api_url = "https://api-inference.huggingface.co/pipeline/feature-extraction/sentence-transformers/all-mpnet-base-v2"
        self.headers = {
            "Authorization": f"Bearer {os.getenv('HF_API_KEY')}",
            "Content-Type": "application/json"
        }

    def clean_text(self, text):
        if not text:
            return ""
            
        # Convert text to string if it isn't already
        text = str(text)
        
        # Remove HTML tags
        soup = BeautifulSoup(markup=text, features="html.parser", from_encoding='utf-8')
        text = soup.get_text(separator=' ')  # Use space as separator between elements
        
        # Convert HTML entities
        text = text.replace('&amp;', '&')
        text = text.replace('&#39;', "'")
        text = text.replace('&quot;', '"')
        
        # Remove URLs
        text = re.sub(r'http\S+', '', text)
        
        # Remove extra whitespace and normalize spaces
        text = ' '.join(text.split())
        
        return text.strip()

    @lru_cache(maxsize=1000)
    def create_embedding(self, text):
        # Clean the text first
        cleaned_text = self.clean_text(text)
        
        try:
            response = requests.post(
                self.api_url,
                headers=self.headers,
                json={"inputs": cleaned_text}
            )
            
            if response.status_code == 503:
                print("Model is loading, waiting to retry...")
                sleep(5)  # Use sleep instead of time.sleep
                return None
            
            if response.status_code != 200:
                print(f"API Error: {response.text}")
                return None
                
            embedding_response = response.json()
            
            # If we get a list directly, that's our embedding vector
            if isinstance(embedding_response, list):
                return embedding_response
            
            print(f"Unexpected API response format: {embedding_response}")
            return None
            
        except Exception as e:
            print(f"Error creating embedding: {e}")
            return None

    def create_embeddings(self, texts):
        return [self.create_embedding(text) for text in texts if text]