from openai import OpenAI
import os
import logging
from youtube_transcript_api import YouTubeTranscriptApi, TranscriptsDisabled, NoTranscriptFound

# Set up the logger
logger = logging.getLogger(__name__)

class TranscriptService:
    def __init__(self):
        self.client = OpenAI(api_key=os.getenv('OPENAI_API_KEY'))
        self.system_prompt = """You are a skilled content analyst. Extract the key points from this transcript as a comprehensive list of bullet points. Each point should be a clear, standalone fact from the video."""

    def get_transcript(self, video_id: str) -> str:
        """Get and clean transcript from YouTube"""
        try:
            transcript_list = YouTubeTranscriptApi.get_transcript(video_id)
            full_transcript = ' '.join(item['text'] for item in transcript_list)
            
            return full_transcript.strip()
            
        except Exception as e:
            raise Exception(f"Failed to get transcript: {str(e)}")

    def analyze_transcript(self, transcript: str) -> dict:
        """Get key points from transcript"""
        try:
            response = self.client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": self.system_prompt},
                    {"role": "user", "content": f"Extract all key points from this transcript as bullet points:\n\n{transcript}"}
                ],
                temperature=0.7
            )
            
            # Extract bullet points from response
            points = [
                point.strip().replace('- ', '') 
                for point in response.choices[0].message.content.split('\n') 
                if point.strip().startswith('-')
            ]
            
            return {
                'status': 'success',
                'key_points': points
            }
            
        except Exception as e:
            return {
                'status': 'error',
                'message': str(e)
            }

    def get_reply_context(self, video_id: str) -> dict:
        """Get transcript and key points"""
        try:
            logger.info(f"Getting transcript for video: {video_id}")
            # Log environment info
            logger.info(f"API Keys available: {bool(os.getenv('OPENAI_API_KEY'))}, {bool(os.getenv('YOUTUBE_API_KEY'))}")
            transcript = self.get_transcript(video_id)
            analysis = self.analyze_transcript(transcript)
            
            if analysis['status'] == 'error':
                raise Exception(analysis['message'])
                
            return {
                'status': 'success',
                'transcript': transcript,
                'key_points': analysis['key_points']
            }
            
        except Exception as e:
                logger.error(f"Error getting transcript: {str(e)}", exc_info=True)
                return {'status': 'error', 'message': str(e)}