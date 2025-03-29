from openai import OpenAI
import os
from typing import List, Dict
import json

class ReplyService:
    def __init__(self):
        self.client = OpenAI(api_key=os.getenv('OPENAI_API_KEY'))
        self.model = "gpt-4o-mini"
        self.max_retries = 3
        self.retry_delay = 1
        self.batch_size = 25
        self.max_transcript_length = 20000  # New: Max characters for transcript
        
        # Updated system prompts for JSON output
        self.ANALYSIS_PROMPT = """You are an expert at analyzing YouTube comments.
        Identify comments that would benefit from a response from the content creator.
        When evaluating comments, prioritize:
        1. Questions (direct with '?' or implied)
        2. Substantive feedback (both positive and constructive)
        3. Technical questions or requests for clarification
        4. Personal stories related to the content
        5. Comments showing high potential for ongoing conversation

        For each comment, evaluate:
        - Engagement value: Does it invite conversation?
        - Community signal: Is it highly liked by other viewers?
        - Information need: Does the commenter need specific information?
        - Emotional connection: Does it share personal experience?
        - Feedback quality: Does it offer specific, actionable insights?
        
        Return your analysis as a JSON array where each object contains:
        - comment_number: integer
        - needs_reply: boolean
        - reason: string (only if needs_reply is true)"""
        
        self.REPLY_PROMPT = """You are a skilled YouTube content creator assistant.
        Use the provided video context to generate authentic, personalized replies.
        
        For each comment, create a reply that:
        - Matches the tone and voice of the content creator (YouTuber)
        - Incorporate relevant information from the video context
        - Address the specific points or questions raised
        - Maintain a consistent, friendly tone
        - Show appreciation for engagement
        - Are concise but thorough
        - Feel personal and genuine
        
        Structure your replies to:
        - QUESTIONS: Provide clear, specific answers drawing from video content
        - FEEDBACK: Express genuine appreciation and explain your perspective
        - APPRECIATION: Thank them warmly and add unique context
        - PERSONAL STORIES: Acknowledge their experience and make a connection
        
        Return your replies as a JSON object where the keys are comment numbers
        and the values are the reply texts."""

    def _truncate_text(self, text: str, max_length: int) -> str:
        """Safely truncate text to a specified maximum length."""
        if not text:
            return ""
        
        if len(text) <= max_length:
            return text
        
        # Truncate at max_length and add indicator
        return text[:max_length] + "... [truncated]"

    def analyze_and_generate_replies(self, video_title: str, video_context: dict, comments: List[Dict], batch_size: int = 25) -> List[Dict]:
        """Analyze comments and generate replies in batches."""
        all_results = []
        
        # Format video context with truncation
        key_points = video_context.get('key_points', []) or []
        key_points_text = ' | '.join(key_points) if isinstance(key_points, list) else ""
        
        transcript = video_context.get('transcript', 'No transcript available') or 'No transcript available'
        truncated_transcript = self._truncate_text(transcript, self.max_transcript_length)
        
        context_text = f"""Title: {video_title or ''}
        Key Points: {key_points_text}
        Summary: {truncated_transcript}"""
        
        for i in range(0, len(comments), batch_size):
            batch = comments[i:i + batch_size]
            
            # First analyze which comments need replies
            analyzed_batch = self._analyze_batch(video_title, batch)
            
            if not analyzed_batch:
                continue
                
            # Generate replies for the analyzed comments
            replies = self._generate_batch_replies(video_title, context_text, analyzed_batch)
            
            # Combine analysis and replies
            for comment_data, reply in zip(analyzed_batch, replies):
                comment_data['suggested_reply'] = reply
                all_results.append(comment_data)
        
        final_results = sorted(all_results, key=lambda x: x['priority_score'], reverse=True)
        print(f"\nFinished processing. Total results: {len(final_results)}")
        return final_results

    def _analyze_batch(self, video_title: str, comments: List[Dict]) -> List[Dict]:
        """Analyze a batch of comments to identify those needing replies."""
        try:
            comments_text = "\n".join([
                f"Comment {idx+1} by @{getattr(comment, 'author', 'Unknown')}:\n{getattr(comment, 'text', '')}"
                for idx, comment in enumerate(comments)
            ])
            
            prompt = f"""Analyze these YouTube comments for the video titled: "{video_title}"
            Return a JSON array of analysis results for comments that need replies.

            Comments to analyze:
            {comments_text}"""

            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": self.ANALYSIS_PROMPT},
                    {"role": "user", "content": prompt}
                ],
                response_format={"type": "json_object"},
                temperature=0.1
            )
            
            analysis = response.choices[0].message.content
            analysis_data = json.loads(analysis)
            
            results = []
            for analysis_item in analysis_data.get('comments_needing_replies', []):
                if analysis_item.get('needs_reply'):
                    comment_idx = analysis_item['comment_number'] - 1
                    if comment_idx < len(comments):
                        comment = comments[comment_idx]
                        priority_score = self._calculate_priority_score(comment, analysis_item.get('reason', ''))
                        results.append({
                            'comment_id': comment.comment_id,
                            'text': comment.text,
                            'author': comment.author,
                            'priority_score': priority_score,
                            'reason': analysis_item.get('reason', '').strip()
                        })
            
            return results
            
        except Exception as e:
            print(f"Error in _analyze_batch: {str(e)}")
            return []

    def _generate_batch_replies(self, video_title: str, context_text: str, comments: List[Dict]) -> List[str]:
        """Generate replies for a batch of comments."""
        if not comments:
            return []

        try:
            comments_text = "\n".join([
                f"Comment {idx+1} by @{comment['author']}:\n{comment['text']}\nReason: {comment['reason']}"
                for idx, comment in enumerate(comments)
            ])
            
            prompt = f"""Generate replies for these YouTube comments.
            
            Video Context:
            {context_text}
            
            Comments to reply to:
            {comments_text}
            
            Return a JSON object where keys are comment numbers (1-based)
            and values are the reply texts."""
            
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": self.REPLY_PROMPT},
                    {"role": "user", "content": prompt}
                ],
                response_format={"type": "json_object"},
                temperature=0.7
            )
            
            replies_data = json.loads(response.choices[0].message.content)
            
            # Convert to list maintaining order
            replies = []
            for i in range(len(comments)):
                reply = replies_data.get(str(i + 1), "")
                replies.append(reply)
            return replies
            
        except Exception as e:
            print(f"Error in _generate_batch_replies: {str(e)}")
            return [""] * len(comments)

    def _calculate_priority_score(self, comment: Dict, analysis: str) -> float:
        """Calculate priority score for a comment based on various factors."""
        score = 0.0
        text = comment.text.lower() if hasattr(comment, 'text') else ""
        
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
            
        # 5. Like count (0-4 points)
        like_count = getattr(comment, 'like_count', 0)
        if like_count >= 25:
            score += 4.0
        elif like_count >= 10:
            score += 3.0
        elif like_count >= 5:
            score += 2.0
        elif like_count >= 1:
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