from openai import OpenAI
from bs4 import BeautifulSoup
import re
from functools import lru_cache
import os

class EmbeddingService:
    def __init__(self):
        api_key = os.getenv('OPENAI_API_KEY')
        if not api_key:
            raise ValueError("OPENAI_API_KEY not found in environment variables")
        
        self.client = OpenAI(api_key=api_key)
        self.model = "text-embedding-3-small"
        self.dimensions = 1536
        self.batch_size = 50

    def clean_text(self, text):
        if not text:
            return ""
            
        text = str(text)
        
        # Only use BeautifulSoup if there might be HTML tags
        if '<' in text and '>' in text:
            soup = BeautifulSoup(text, features="html.parser")
            text = soup.get_text(separator=' ')
        
        # Convert HTML entities
        text = text.replace('&amp;', '&')
        text = text.replace('&#39;', "'")
        text = text.replace('&quot;', '"')
        
        # Remove URLs
        text = re.sub(r'http\S+', '', text)
        
        # Remove extra whitespace and normalize spaces
        return ' '.join(text.split()).strip()

    @lru_cache(maxsize=1000)
    def create_embedding(self, text):
        """Single text embedding - used for search queries"""
        cleaned_text = self.clean_text(text)
        if not cleaned_text:
            return None
            
        try:
            response = self.client.embeddings.create(
                model=self.model,
                input=[cleaned_text],
                dimensions=self.dimensions
            )
            return response.data[0].embedding
        except Exception as e:
            print(f"Error creating embedding: {str(e)}")
            return None

    def process_in_batches(self, texts, callback=None):
        """Main method for batch processing texts"""
        all_embeddings = []
        cleaned_texts = [self.clean_text(text) for text in texts if text]
        
        for i in range(0, len(cleaned_texts), self.batch_size):
            batch = cleaned_texts[i:i + self.batch_size]
            try:
                response = self.client.embeddings.create(
                    model=self.model,
                    input=batch,
                    dimensions=self.dimensions
                )
                all_embeddings.extend([data.embedding for data in response.data])
                
                if callback:
                    progress = min(100, round((i + len(batch)) / len(texts) * 100))
                    callback(progress)
                    
                print(f"Processed batch {i//self.batch_size + 1} of {(len(cleaned_texts) + self.batch_size - 1)//self.batch_size}")
            except Exception as e:
                print(f"Failed to process batch starting at index {i}: {e}")
                return None
                
        return all_embeddings