from openai import OpenAI
import os
from typing import List, Dict
import time
import random
import json
import numpy as np

class SummaryService:
    def __init__(self):
        self.client = OpenAI(api_key=os.getenv('OPENAI_API_KEY'))
        self.model = "gpt-3.5-turbo"
        self.max_retries = 3
        self.retry_delay = 1
        self.MIN_CLUSTER_SIZE = 5
        self.DEFAULT_SUMMARY = "Small Comment Group"
        self.DEFAULT_DESCRIPTION = "Miscellaneous comments"
        
        # System prompt as class constant
        self.SYSTEM_PROMPT = """You are a skilled analyst who creates precise, compelling cluster labels.
        Your labels are always 3-5 words, capture the essence of the discussion, and use active language.
        You focus on the main theme, sentiment, and any consensus among comments."""
        
        self.DESCRIPTION_PROMPT = """You are a skilled analyst who creates concise theme descriptions.
        REQUIREMENTS:
        - One clear sentence only
        - Focus on the strongest/main topic
        - State the dominant sentiment
        - No lists or multiple ideas
        - No comma-separated clauses
        - Maximum 20 words

        Example good descriptions:
        "Users express strong enthusiasm for the host's interview style and deep questioning."
        "Viewers criticize frequent interruptions that disrupt the conversation flow."
        "Comments reflect deep appreciation for the scientific explanations provided."
        """

    def create_description(self, comments: List[str], cluster_size: int) -> str:
        """Generate a one-sentence description for a cluster."""
        if cluster_size <= self.MIN_CLUSTER_SIZE:
            return self.DEFAULT_DESCRIPTION
            
        prompt = f"""Analyze these representative comments and explain their theme in one clear sentence:

        Comments to analyze:
        {chr(10).join('• ' + comment for comment in comments)}
        
        One-sentence description:"""

        for attempt in range(self.max_retries):
            try:
                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": self.DESCRIPTION_PROMPT},
                        {"role": "user", "content": prompt}
                    ],
                    max_tokens=100,
                    temperature=0.1
                )
                
                description = response.choices[0].message.content.strip()
                return description

            except Exception as e:
                if attempt == self.max_retries - 1:
                    return self.DEFAULT_DESCRIPTION
                time.sleep(self.retry_delay * (attempt + 1))

    def _calculate_sample_size(self, cluster_size: int) -> int:
        """
        Calculate appropriate sample size based on cluster size.
        Uses logarithmic scaling to handle large clusters efficiently.
        
        Examples:
        - 5 comments -> 5 samples (all)
        - 20 comments -> 10 samples
        - 100 comments -> 15 samples
        - 500 comments -> 20 samples
        - 1000+ comments -> 25 samples
        """
        if cluster_size <= self.MIN_CLUSTER_SIZE:
            return cluster_size
            
        if cluster_size <= 20:
            return min(10, cluster_size)
            
        # Logarithmic scaling for larger clusters
        log_scale = np.log10(cluster_size)
        max_samples = min(25, int(10 * log_scale))
        return max_samples

    def _create_summary_prompt(self, comments: List[str], total_size: int) -> str:
        """Create an effective prompt for GPT summarization."""
        return f"""Analyze these {len(comments)} representative comments from a group of {total_size} comments.
        Create a compelling 3-5 word label that captures the core discussion.
        
        Guidelines:
        - Be specific and vivid (e.g., "Strong AI Skepticism" not "AI Discussion")
        - Include sentiment if clear (e.g., "Enthusiastic Price Predictions")
        - Use active language
        - Capture any clear consensus
        - No hashtags or special characters
        
        Comments to analyze:
        {chr(10).join('• ' + comment for comment in comments)}
        
        Label (3-5 words only):"""

    def create_summary(self, comments: List[str], cluster_size: int) -> str:
        """Generate a summary for a cluster based on sample comments."""
        if cluster_size <= self.MIN_CLUSTER_SIZE:
            return self.DEFAULT_SUMMARY
            
        prompt = self._create_summary_prompt(comments, cluster_size)

        for attempt in range(self.max_retries):
            try:
                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": self.SYSTEM_PROMPT},
                        {"role": "user", "content": prompt}
                    ],
                    max_tokens=20,
                    temperature=0.1
                )
                
                summary = response.choices[0].message.content.strip()
                # Clean up the summary
                summary = summary.replace('"', '').replace('.', '').strip()
                
                # Verify length
                words = summary.split()
                if len(words) < 3 or len(words) > 5:
                    continue  # Try again if outside desired length
                    
                return summary

            except Exception as e:
                if attempt == self.max_retries - 1:
                    print(f"Failed to generate summary after {self.max_retries} attempts: {e}")
                    return self.DEFAULT_SUMMARY
                time.sleep(self.retry_delay * (attempt + 1))

    def summarize_clusters(self, clusters: Dict[int, Dict]) -> Dict[int, Dict[str, str]]:
        """Generate summaries and descriptions for multiple clusters."""
        results = {}
        
        for cluster_num, cluster_data in clusters.items():
            comments = cluster_data['comments']
            total_size = len(comments)
            
            # Skip small clusters
            if total_size <= self.MIN_CLUSTER_SIZE:
                results[cluster_num] = {
                    'summary': self.DEFAULT_SUMMARY,
                    'description': self.DEFAULT_DESCRIPTION
                }
                continue
                
            # Calculate appropriate sample size
            sample_size = self._calculate_sample_size(total_size)
            sample_comments = random.sample(comments, sample_size)
            
            summary = self.create_summary(sample_comments, total_size)
            description = self.create_description(sample_comments, total_size)
            
            results[cluster_num] = {
                'summary': summary,
                'description': description
            }
            
            # Rate limiting
            time.sleep(0.5)
            
        return results
    
    def identify_cluster_relationships(self, clusters: List[Dict]) -> Dict:
        """
        Analyze clusters to identify hierarchical relationships.
        Returns structured grouping data or None if analysis fails.
        """
        # Format clusters for analysis
        cluster_data = [
            {
                'index': idx,
                'summary': cluster['summary'],
                'description': cluster['description'],
                'size': cluster['size']
            }
            for idx, cluster in enumerate(clusters)
        ]
        
        json_format = '''
        {
            "groups": [
                {
                    "parent_theme": "string",
                    "theme_description": "string",
                    "cluster_indices": [int]
                }
            ]
        }
        '''
        
        prompt = f"""As a thematic analysis expert, examine these comment clusters and identify ONLY strongly related groups.

        STRUCTURE:
        - Identify the strongest thematic relationships between clusters
        - Assign each cluster to AT MOST one parent theme
        - Focus on clear, obvious relationships only

        REQUIREMENTS:
        - Each cluster belongs to ONE parent theme maximum
        - 2-8 clusters per group
        - Parent themes must be distinctly different
        - Not every cluster needs a group
        - Parent theme names should be broader than cluster names but still specific
        
        CLUSTERS TO ANALYZE:
        {json.dumps(cluster_data, indent=2)}

        RETURN ONLY VALID JSON IN THIS EXACT FORMAT:
        {json_format}

        Groups array may be empty if no clear relationships exist.
        Each cluster index can appear only once across all groups."""

        try:
            response = self.client.chat.completions.create(
                model="gpt-4o",
                messages=[
                    {"role": "system", "content": "You are a thematic analysis expert. Respond only with valid JSON."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.1,
                response_format={ "type": "json_object" }
            )
            
            # Parse and validate response
            result = json.loads(response.choices[0].message.content)

            # Handle duplicate indices by keeping first occurrence
            used_indices = set()
            valid_groups = []

            for group in result.get('groups', []):
                # Get indices that haven't been used yet
                new_indices = set(group['cluster_indices']) - used_indices
                
                # If we still have enough clusters for a valid group (minimum 2)
                if len(new_indices) >= 2:
                    # Update the group to only use unused indices
                    group['cluster_indices'] = list(new_indices)
                    valid_groups.append(group)
                    used_indices.update(new_indices)

            # Replace original groups with validated ones
            result['groups'] = valid_groups

            return result
            
        except Exception as e:
            print(f"Error identifying cluster relationships: {e}")
            return None