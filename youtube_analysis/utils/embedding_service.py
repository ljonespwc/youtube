from openai import OpenAI
import numpy as np
from bs4 import BeautifulSoup
import re
from functools import lru_cache
import os

class EmbeddingService:
    def __init__(self):
        api_key = os.getenv('OPENAI_API_KEY')
        if not api_key:
            raise ValueError("OPENAI_API_KEY not found in environment variables")
        
        # Print first and last 4 chars of API key for debugging
        print(f"Using API key: {api_key[:4]}...{api_key[-4:]}")
        
        self.client = OpenAI(api_key=api_key)
        self.model = "text-embedding-3-small"
        self.dimensions = 1536
        self.batch_size = 50  # Set batch size

    def clean_text(self, text):
        if not text:
            return ""
            
        # Convert text to string if it isn't already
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
        text = ' '.join(text.split())
        
        return text.strip()

    @lru_cache(maxsize=1000)
    def create_embedding(self, text):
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

    def create_embeddings(self, texts, batch_size=100):
        """Batch process multiple texts for efficiency"""
        cleaned_texts = [self.clean_text(text) for text in texts if text]
        all_embeddings = []
        
        for i in range(0, len(cleaned_texts), batch_size):
            batch = cleaned_texts[i:i + batch_size]
            try:
                response = self.client.embeddings.create(
                    model=self.model,
                    input=batch,
                    dimensions=self.dimensions
                )
                all_embeddings.extend([data.embedding for data in response.data])
                print(f"Processed batch {i//batch_size + 1} of {(len(cleaned_texts) + batch_size - 1)//batch_size}")
            except Exception as e:
                print(f"Error in batch {i//batch_size + 1}: {str(e)}")
                return None
        
        return all_embeddings
    
    def create_embeddings_batch(self, texts):
        """Process multiple texts in a single API call"""
        cleaned_texts = [self.clean_text(text) for text in texts if text]
        try:
            response = self.client.embeddings.create(
                model=self.model,
                input=cleaned_texts,
                dimensions=self.dimensions
            )
            return [data.embedding for data in response.data]
        except Exception as e:
            print(f"Error in batch embedding creation: {e}")
            return None
        
    def process_in_batches(self, texts, callback=None):
        """Process texts in batches with optional progress callback"""
        all_embeddings = []
        
        for i in range(0, len(texts), self.batch_size):
            batch = texts[i:i + self.batch_size]
            batch_embeddings = self.create_embeddings_batch(batch)
            
            if batch_embeddings:
                all_embeddings.extend(batch_embeddings)
                if callback:
                    progress = min(100, round((i + len(batch)) / len(texts) * 100))
                    callback(progress)
            else:
                # Handle batch failure
                print(f"Failed to process batch starting at index {i}")
                
        return all_embeddings