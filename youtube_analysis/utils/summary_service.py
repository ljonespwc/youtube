from openai import OpenAI
import os
from typing import List
import time
import random

class SummaryService:
    def __init__(self):
        self.client = OpenAI(api_key=os.getenv('OPENAI_API_KEY'))
        self.model = "gpt-3.5-turbo"
        self.max_retries = 3
        self.retry_delay = 1  # seconds

    def create_summary(self, comments: List[str], cluster_size: int) -> str:
        """Generate a summary for a cluster based on sample comments."""
        
        # Prepare the prompt
        prompt = f"""Given these {len(comments)} comments from a cluster of {cluster_size} total comments, 
        provide a 3-4 word summary that captures their main theme. 
        Focus on the subject matter and sentiment. 
        Be concise and specific.

        Comments:
        {chr(10).join('- ' + comment for comment in comments)}
        """

        for attempt in range(self.max_retries):
            try:
                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": "You are a helpful assistant that provides very concise summaries."},
                        {"role": "user", "content": prompt}
                    ],
                    max_tokens=20,
                    temperature=0.3  # Lower temperature for more consistent outputs
                )
                
                summary = response.choices[0].message.content.strip()
                # Remove any quotes or periods from the summary
                summary = summary.replace('"', '').replace('.', '').strip()
                return summary

            except Exception as e:
                if attempt == self.max_retries - 1:
                    print(f"Failed to generate summary after {self.max_retries} attempts: {e}")
                    return "Miscellaneous Comments"
                time.sleep(self.retry_delay * (attempt + 1))

    def summarize_clusters(self, clusters: dict, sample_size: int = 10) -> dict:
        """Generate summaries for multiple clusters."""
        summaries = {}
        
        for cluster_num, cluster_data in clusters.items():
            comments = cluster_data['comments']
            total_size = len(comments)
            
            # Get random sample of comments
            sample_size = min(10, total_size)
            sample_comments = random.sample(comments, sample_size)
            
            summary = self.create_summary(sample_comments, total_size)
            summaries[cluster_num] = summary
            
            # Small delay between clusters to avoid rate limits
            time.sleep(0.5)
            
        return summaries