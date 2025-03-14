from openai import OpenAI
import os
from typing import List, Dict
import time
import logging

logger = logging.getLogger(__name__)

class ReplyService:
    def __init__(self):
        self.client = OpenAI(api_key=os.getenv('OPENAI_API_KEY'))
        self.model = "gpt-4o-mini"
        self.max_retries = 3
        self.retry_delay = 1
        
        # System prompts as class constants
        self.ANALYSIS_PROMPT = """You are an expert at analyzing YouTube comments.
        Identify comments that require or invite a response from the content creator.
        Focus on:
        - Direct questions needing answers
        - Constructive feedback worth acknowledging
        - High engagement potential comments
        - Time-sensitive or actionable requests
        - Substantive discussion points
        
        For each comment that needs a reply, explain briefly why."""
        
        self.REPLY_PROMPT = """You are a skilled YouTube content creator assistant.
        Generate authentic, personalized replies to comments that:
        - Address the specific points or questions raised
        - Maintain a consistent, friendly tone
        - Show appreciation for engagement
        - Are concise but thorough
        - Feel personal and genuine
        - Encourage further engagement when appropriate"""

    def analyze_comments_batch(self, video_title: str, comments: List[Dict], batch_size: int = 50) -> List[Dict]:
        """Analyze a batch of comments to identify those needing replies."""
        results = []
        
        for i in range(0, len(comments), batch_size):
            batch = comments[i:i + batch_size]
            
            # Format comments for analysis
            comments_text = "\n".join([
                f"Comment {idx+1} by @{comment.author}:\n{comment.text}"
                for idx, comment in enumerate(batch)
            ])
            
            prompt = f"""Analyze these YouTube comments for the video titled: "{video_title}"

            Identify which comments need replies and explain why.
            Format each response as: "Comment X: [Needs Reply/No Reply] - [Brief reason if needs reply]"

            Comments to analyze:
            {comments_text}

            Analysis:"""

            for attempt in range(self.max_retries):
                try:
                    response = self.client.chat.completions.create(
                        model=self.model,
                        messages=[
                            {"role": "system", "content": self.ANALYSIS_PROMPT},
                            {"role": "user", "content": prompt}
                        ],
                        temperature=0.1
                    )
                    
                    analysis = response.choices[0].message.content
                    
                    # Process each comment in the batch
                    for idx, comment in enumerate(batch):
                        comment_marker = f"Comment {idx+1}:"
                        if comment_marker in analysis:
                            comment_analysis = analysis.split(comment_marker)[1].split("\n")[0]
                            if "Needs Reply" in comment_analysis:
                                priority_score = self._calculate_priority_score(comment, comment_analysis)
                                results.append({
                                    'comment_id': comment.comment_id,
                                    'text': comment.text,
                                    'author': comment.author,
                                    'priority_score': priority_score,
                                    'reason': comment_analysis.split("-")[-1].strip()
                                })
                    
                    break
                    
                except Exception as e:
                    logger.error(f"Error in analyze_comments_batch (attempt {attempt+1}): {str(e)}")
                    if attempt == self.max_retries - 1:
                        raise
                    time.sleep(self.retry_delay * (attempt + 1))
        
        return sorted(results, key=lambda x: x['priority_score'], reverse=True)

    def generate_reply(self, video_title: str, comment: Dict) -> str:
        """Generate a suggested reply for a specific comment."""
        prompt = f"""Generate a reply to this YouTube comment for the video: "{video_title}"

        Comment by @{comment['author']}:
        {comment['text']}

        Additional context:
        - This comment was flagged as needing a reply because: {comment.get('reason', 'it requires attention')}
        - Keep the reply concise but thorough
        - Address all points raised in the comment
        - Maintain a friendly, authentic tone

        Suggested reply:"""

        for attempt in range(self.max_retries):
            try:
                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": self.REPLY_PROMPT},
                        {"role": "user", "content": prompt}
                    ],
                    temperature=0.7
                )
                
                return response.choices[0].message.content.strip()
                
            except Exception as e:
                logger.error(f"Error in generate_reply (attempt {attempt+1}): {str(e)}")
                if attempt == self.max_retries - 1:
                    raise
                time.sleep(self.retry_delay * (attempt + 1))

    def _calculate_priority_score(self, comment: Dict, analysis: str) -> float:
        """Calculate priority score for a comment based on various factors."""
        score = 0.0
        text = comment.text.lower()
        
        # 1. Sentiment Analysis (0-3 points)
        if hasattr(comment, 'sentiment_score') and comment.sentiment_score is not None:
            # Negative comments get higher priority
            if comment.sentiment_score < -0.3:  # Significantly negative
                score += 3.0
            elif comment.sentiment_score < 0:   # Slightly negative
                score += 2.0
            elif comment.sentiment_score > 0.5:  # Very positive
                score += 1.0
        
        # 2. Question Detection (0-2.5 points)
        # Direct questions
        if '?' in text:
            score += 2.0
        # Implicit questions
        question_words = ['what', 'how', 'why', 'when', 'where', 'who', 'can you', 'could you']
        if any(word in text for word in question_words):
            score += 0.5
        
        # 3. Comment Length and Complexity (0-2 points)
        words = text.split()
        # Length score
        if len(words) > 50:
            score += 2.0
        elif len(words) > 25:
            score += 1.5
        elif len(words) > 10:
            score += 1.0
        
        # Complexity score (unique words ratio)
        unique_words = len(set(words))
        if len(words) > 0:  # Avoid division by zero
            complexity_ratio = unique_words / len(words)
            if complexity_ratio > 0.8:
                score += 1.0
        
        # 4. User Engagement Signals (0-2.5 points)
        lower_analysis = analysis.lower()
        if "urgent" in lower_analysis or "time-sensitive" in lower_analysis:
            score += 1.5
        if "high engagement" in lower_analysis:
            score += 1.0
        
        # Additional engagement signals from analysis
        engagement_terms = ['feedback', 'suggestion', 'important', 'please', 'help']
        engagement_score = 0.0
        for term in engagement_terms:
            if term in lower_analysis:
                engagement_score += 0.2  # Up to 1.0 additional points
        score += min(1.0, engagement_score)  # Cap at 1.0
        
        # Normalize final score to 0-10 range
        normalized_score = min(score, 10.0)
        return round(normalized_score, 2) 