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
        self.max_text_length = 8000  # OpenAI's limit is 8191 tokens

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
        text = ' '.join(text.split()).strip()
        
        # Truncate if too long
        if len(text) > self.max_text_length:
            text = text[:self.max_text_length]
        
        return text

    def validate_batch(self, batch):
        """Validate and clean batch of texts"""
        valid_texts = []
        for text in batch:
            if not text or len(text) > self.max_text_length:
                print(f"Skipping invalid text (length: {len(text)})")
                continue
            valid_texts.append(text)
        return valid_texts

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
            
            # Validate batch
            valid_batch = self.validate_batch(batch)
            if not valid_batch:
                print(f"Skipping empty batch at index {i}")
                continue
                
            try:
                response = self.client.embeddings.create(
                    model=self.model,
                    input=valid_batch,
                    dimensions=self.dimensions
                )
                
                # Add None for any skipped texts in the batch
                batch_embeddings = []
                batch_idx = 0
                for text in batch:
                    if text in valid_batch:
                        batch_embeddings.append(response.data[batch_idx].embedding)
                        batch_idx += 1
                    else:
                        batch_embeddings.append(None)
                
                all_embeddings.extend(batch_embeddings)
                
                if callback:
                    progress = min(100, round((i + len(batch)) / len(texts) * 100))
                    callback(progress)
                    
                print(f"Processed batch {i//self.batch_size + 1} of {(len(cleaned_texts) + self.batch_size - 1)//self.batch_size}")
            except Exception as e:
                print(f"Failed to process batch starting at index {i}: {e}")
                # Instead of returning None, print problematic texts
                for idx, text in enumerate(batch):
                    print(f"Text {i + idx} length: {len(text)}")
                    if len(text) > 100:  # Print start and end of long texts
                        print(f"Start: {text[:50]}...")
                        print(f"End: ...{text[-50:]}")
                return None
                
        return all_embeddings