from openai import OpenAI
import os
from typing import List, Dict
import time
import random

class SummaryService:
    def __init__(self):
        api_key = os.getenv('OPENAI_API_KEY')
        if not api_key:
            raise ValueError("OPENAI_API_KEY not found in environment variables")
            
        self.client = OpenAI(api_key=api_key)
        self.model = "gpt-3.5-turbo"
        self.max_retries = 3
        self.retry_delay = 1
        self.max_sample_size = 10
        
        # System prompt as class constant
        self.SYSTEM_PROMPT = "You are a helpful assistant that provides very concise summaries."
        self.DEFAULT_SUMMARY = "Miscellaneous Comments"

    def _create_prompt(self, comments: List[str], cluster_size: int) -> str:
        """Create the prompt for GPT summarization."""
        return f"""Given these {len(comments)} comments from a cluster of {cluster_size} total comments, 
        provide a 3-4 word summary that captures their main theme. 
        Focus on the subject matter and sentiment. 
        Be concise and specific.

        Comments:
        {chr(10).join('- ' + comment for comment in comments)}
        """

    def create_summary(self, comments: List[str], cluster_size: int) -> str:
        """Generate a summary for a cluster based on sample comments."""
        prompt = self._create_prompt(comments, cluster_size)

        for attempt in range(self.max_retries):
            try:
                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": self.SYSTEM_PROMPT},
                        {"role": "user", "content": prompt}
                    ],
                    max_tokens=20,
                    temperature=0.3
                )
                
                summary = response.choices[0].message.content.strip()
                return summary.replace('"', '').replace('.', '').strip()

            except Exception as e:
                if attempt == self.max_retries - 1:
                    print(f"Failed to generate summary after {self.max_retries} attempts: {e}")
                    return self.DEFAULT_SUMMARY
                time.sleep(self.retry_delay * (attempt + 1))

    def summarize_clusters(self, clusters: Dict[int, Dict], sample_size: int = None) -> Dict[int, str]:
        """Generate summaries for multiple clusters."""
        if sample_size is None:
            sample_size = self.max_sample_size
            
        summaries = {}
        
        for cluster_num, cluster_data in clusters.items():
            comments = cluster_data['comments']
            total_size = len(comments)
            
            # Get random sample of comments
            actual_sample_size = min(sample_size, total_size)
            sample_comments = random.sample(comments, actual_sample_size)
            
            summary = self.create_summary(sample_comments, total_size)
            summaries[cluster_num] = summary
            
            # Rate limiting
            time.sleep(0.5)
            
        return summaries