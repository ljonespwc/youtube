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
        self.max_transcript_length = 10000  # New: Max characters for transcript
        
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
        
        self.REPLY_PROMPT = """You are the YouTuber and content creator of this video.
        Use the provided video context to generate authentic, personalized replies.
        
        For each comment, create a reply that:
        - Matches your own tone and voice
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

    def analyze_and_generate_replies(self, video_title: str, video_context: dict, comments: List[Dict], user_context: str = None, batch_size: int = 25) -> List[Dict]:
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
        
        # PRE-FILTER: Apply initial filtering based on priority criteria
        filtered_comments = []
        for comment in comments:
            # Calculate a preliminary score using the unified function
            pre_score = self.calculate_comment_score(comment, is_prescreening=True)
            
            # If score exceeds threshold, include for further analysis
            if pre_score >= 2.0:  # Adjust threshold as needed
                filtered_comments.append(comment)
        
        # Process filtered comments in batches
        for i in range(0, len(filtered_comments), batch_size):
            batch = filtered_comments[i:i + batch_size]
            
            # Get LLM analysis
            analyzed_batch_data = self._analyze_batch(video_title, batch)
            
            if not analyzed_batch_data:
                continue
                
            # Generate replies for analyzed comments
            replies = self._generate_batch_replies(video_title, context_text, analyzed_batch_data, user_context=user_context)
            
            # Combine analysis and replies
            for comment_data, reply in zip(analyzed_batch_data, replies):
                # Recalculate final priority score with LLM analysis
                original_comment = next((c for c in batch if c.comment_id == comment_data['comment_id']), None)
                if original_comment:
                    priority_score = self.calculate_comment_score(
                        original_comment, 
                        comment_data.get('reason', ''), 
                        is_prescreening=False
                    )
                    comment_data['priority_score'] = priority_score
                    
                comment_data['suggested_reply'] = reply
                all_results.append(comment_data)
        
        final_results = sorted(all_results, key=lambda x: x['priority_score'], reverse=True)
        print(f"\nFinished processing. Total results: {len(final_results)}")
        return final_results
    
    def calculate_comment_score(self, comment, analysis=None, is_prescreening=False):
        """
        Unified scoring function for both pre-screening and final priority ranking.
        Calibrated to produce scores from ~3 to ~9 for typical comments.
        
        Args:
            comment: The comment data
            analysis: Optional LLM analysis result (None during pre-screening)
            is_prescreening: Whether this is being used for pre-screening
        
        Returns:
            float: Score between 0-10
        """
        score = 0.0
        text = comment.text.lower() if hasattr(comment, 'text') else ""
        
        # Base score - all comments that make it to scoring start at 2.5
        # This ensures our minimum is around 3.0
        base_score = 2.5
        score += base_score
        
        # 1. Question Detection (higher weights)
        if '?' in text:
            score += 2.5  # Increased from 2.0
        
        question_words = ['what', 'how', 'why', 'when', 'where', 'who', 'can you', 'could you']
        if any(word in text for word in question_words):
            score += 0.8  # Increased from 0.5
        
        # 2. Comment Length and Complexity (higher weights)
        words = text.split()
        # Length score
        if len(words) > 50:
            score += 1.8  # Increased from 1.5
        elif len(words) > 25:
            score += 1.2  # Increased from 1.0
        elif len(words) > 10:
            score += 0.6  # Increased from 0.5
        
        # Complexity score
        if len(words) > 5:
            unique_words = len(set(words))
            complexity_ratio = unique_words / len(words)
            if complexity_ratio > 0.8:
                score += 0.7  # Increased from 0.5
        
        # 3. Like count (higher weights)
        like_count = getattr(comment, 'like_count', 0)
        if like_count >= 25:
            score += 2.5  # Increased from 2.0
        elif like_count >= 10:
            score += 1.8  # Increased from 1.5
        elif like_count >= 5:
            score += 1.2  # Increased from 1.0
        elif like_count >= 1:
            score += 0.6  # Increased from 0.5
        
        # 4. Sentiment score (higher weights)
        if hasattr(comment, 'sentiment_score') and comment.sentiment_score is not None:
            if comment.sentiment_score < -0.3:  # Significantly negative
                score += 1.8  # Increased from 1.5
            elif comment.sentiment_score < 0:   # Slightly negative
                score += 1.2  # Increased from 1.0
            elif comment.sentiment_score > 0.5:  # Very positive
                score += 0.7  # Increased from 0.5
        
        # 5. Check for engagement terms in the text (higher weights)
        engagement_terms = ['feedback', 'suggestion', 'love this', 'great video', 'thanks', 
                        'helpful', 'awesome', 'amazing', 'opinion', 'thoughts']
        engagement_score = 0.0
        for term in engagement_terms:
            if term in text:
                engagement_score += 0.4  # Increased from 0.3
        score += min(2.0, engagement_score)  # Cap increased to 2.0 from 1.5
        
        # 6. LLM Analysis (only available in final scoring phase)
        if analysis and not is_prescreening:
            # LLM explicitly determined this comment needs a reply
            # Give this high weight
            if isinstance(analysis, dict) and analysis.get('needs_reply', False):
                score += 3.5  # Increased from 3.0
            elif isinstance(analysis, str):
                # String analysis from reason field
                lower_analysis = analysis.lower()
                
                # Check for urgency/importance signals
                if "urgent" in lower_analysis or "time-sensitive" in lower_analysis:
                    score += 1.2  # Increased from 1.0
                    
                # Check for key engagement signals
                analysis_engagement_terms = ['important', 'specific question', 'detailed', 'personal']
                for term in analysis_engagement_terms:
                    if term in lower_analysis:
                        score += 0.3  # Increased from 0.2
        
        # Normalize final score to 0-10 range
        normalized_score = min(score, 10.0)
        return round(normalized_score, 1)  # Round to 1 decimal place

    # def _pre_score_comment(self, comment) -> float:
    #     """Calculate a preliminary score to determine if a comment warrants analysis"""
    #     score = 0.0
    #     text = comment.text.lower() if hasattr(comment, 'text') else ""
        
    #     # 1. Question Detection (high importance)
    #     if '?' in text:
    #         score += 2.0  # Slightly reduced from 2.5
        
    #     question_words = ['what', 'how', 'why', 'when', 'where', 'who', 'can you', 'could you', 'please', 'help']
    #     for word in question_words:
    #         if word in text:
    #             score += 0.5  # Incremental boost for each question word
    #             break  # But only count once
        
    #     # 2. Comment Length and Complexity
    #     words = text.split()
    #     # Length score - more granular scale
    #     if len(words) > 50:
    #         score += 1.5
    #     elif len(words) > 25:
    #         score += 1.0
    #     elif len(words) > 10:
    #         score += 0.5
        
    #     # Basic complexity check - look for unique words
    #     if len(words) > 5:  # Only check if comment has decent length
    #         unique_words = len(set(words))
    #         complexity_ratio = unique_words / len(words)
    #         if complexity_ratio > 0.8:
    #             score += 0.5
        
    #     # 3. Like count (social proof) - more granular
    #     like_count = getattr(comment, 'like_count', 0)
    #     if like_count >= 25:
    #         score += 2.0
    #     elif like_count >= 10:
    #         score += 1.5
    #     elif like_count >= 5:
    #         score += 1.0
    #     elif like_count >= 1:
    #         score += 0.5
        
    #     # 4. Sentiment score (respond to both negative and very positive)
    #     if hasattr(comment, 'sentiment_score') and comment.sentiment_score is not None:
    #         if comment.sentiment_score < -0.3:  # Significantly negative
    #             score += 1.5
    #         elif comment.sentiment_score < 0:  # Slightly negative
    #             score += 1.0
    #         elif comment.sentiment_score > 0.5:  # Very positive
    #             score += 0.5
        
    #     # 5. Check for engagement signals in text
    #     engagement_terms = ['feedback', 'suggestion', 'love this', 'great video', 'thanks', 
    #                         'helpful', 'awesome', 'amazing', 'opinion', 'thoughts']
    #     engagement_score = 0.0
    #     for term in engagement_terms:
    #         if term in text:
    #             engagement_score += 0.3
    #     score += min(1.5, engagement_score)  # Cap at 1.5
        
    #     return score

    def _analyze_batch(self, video_title: str, comments: List[Dict]) -> List[Dict]:
        """Analyze a batch of comments to identify those needing replies."""
        try:
            comments_text = "\n".join([
                f"Comment {idx+1} by {getattr(comment, 'author', 'Unknown')}:\n{getattr(comment, 'text', '')}"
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
                        # Don't calculate priority here - just collect the needed data
                        results.append({
                            'comment_id': comment.comment_id,
                            'text': comment.text,
                            'author': comment.author,
                            'reason': analysis_item.get('reason', '').strip()
                        })
            
            return results
            
        except Exception as e:
            print(f"Error in _analyze_batch: {str(e)}")
            return []

    def _generate_batch_replies(self, video_title: str, context_text: str, comments: List[Dict], user_context: str = None) -> List[str]:
        """Generate replies for a batch of comments."""
        if not comments:
            return []

        try:
            comments_text = "\n".join([
                f"Comment {idx+1} by {comment['author']}:\n{comment['text']}\nReason: {comment['reason']}"
                for idx, comment in enumerate(comments)
            ])
            
            # Include user-defined context if available
            user_style_guide = ""
            if user_context and user_context.strip():
                user_style_guide = f"""
                YOUR REPLY STYLE GUIDE:
                {user_context.strip()}
                """
            
            prompt = f"""Generate replies for these YouTube comments.
            
            Video Context:
            {context_text}
            {user_style_guide}
            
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
            
        except Exception as e:
            print(f"Error in _generate_batch_replies: {str(e)}")
            return [""] * len(comments)

    # def _calculate_priority_score(self, comment: Dict, analysis: str) -> float:
    #     """Calculate priority score for a comment based on various factors."""
    #     score = 0.0
    #     text = comment.text.lower() if hasattr(comment, 'text') else ""
        
    #     # 1. Sentiment Analysis (0-3 points)
    #     if hasattr(comment, 'sentiment_score') and comment.sentiment_score is not None:
    #         # Negative comments get higher priority
    #         if comment.sentiment_score < -0.3:  # Significantly negative
    #             score += 3.0
    #         elif comment.sentiment_score < 0:   # Slightly negative
    #             score += 2.0
    #         elif comment.sentiment_score > 0.5:  # Very positive
    #             score += 1.0
        
    #     # 2. Question Detection (0-2.5 points)
    #     # Direct questions
    #     if '?' in text:
    #         score += 2.0
    #     # Implicit questions
    #     question_words = ['what', 'how', 'why', 'when', 'where', 'who', 'can you', 'could you']
    #     if any(word in text for word in question_words):
    #         score += 0.5
        
    #     # 3. Comment Length and Complexity (0-2 points)
    #     words = text.split()
    #     # Length score
    #     if len(words) > 50:
    #         score += 2.0
    #     elif len(words) > 25:
    #         score += 1.5
    #     elif len(words) > 10:
    #         score += 1.0
        
    #     # Complexity score (unique words ratio)
    #     unique_words = len(set(words))
    #     if len(words) > 0:  # Avoid division by zero
    #         complexity_ratio = unique_words / len(words)
    #         if complexity_ratio > 0.8:
    #             score += 1.0
        
    #     # 4. User Engagement Signals (0-2.5 points)
    #     lower_analysis = analysis.lower()
    #     if "urgent" in lower_analysis or "time-sensitive" in lower_analysis:
    #         score += 1.5
    #     if "high engagement" in lower_analysis:
    #         score += 1.0
            
    #     # 5. Like count (0-4 points)
    #     like_count = getattr(comment, 'like_count', 0)
    #     if like_count >= 25:
    #         score += 4.0
    #     elif like_count >= 10:
    #         score += 3.0
    #     elif like_count >= 5:
    #         score += 2.0
    #     elif like_count >= 1:
    #         score += 1.0
        
    #     # Additional engagement signals from analysis
    #     engagement_terms = ['feedback', 'suggestion', 'important', 'please', 'help']
    #     engagement_score = 0.0
    #     for term in engagement_terms:
    #         if term in lower_analysis:
    #             engagement_score += 0.2  # Up to 1.0 additional points
    #     score += min(1.0, engagement_score)  # Cap at 1.0
        
    #     # Normalize final score to 0-10 range
    #     normalized_score = min(score, 10.0)
    #     return round(normalized_score, 2)