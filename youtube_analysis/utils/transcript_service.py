from openai import OpenAI
import os
from youtube_transcript_api import YouTubeTranscriptApi, TranscriptsDisabled, NoTranscriptFound
from youtube_transcript_api.proxies import WebshareProxyConfig
import logging

# Set up the logger
logger = logging.getLogger(__name__)

class TranscriptService:
    def __init__(self):
        self.client = OpenAI(api_key=os.getenv('OPENAI_API_KEY'))
        self.system_prompt = """You are a skilled content analyst. Extract the key points from this transcript as a comprehensive list of bullet points. Each point should be a clear, standalone fact from the video."""
        
        # Set up the YouTube Transcript API with proxy if needed
        if os.getenv('USE_PROXY') == 'true':
            proxy_username = os.getenv('PROXY_USERNAME')
            proxy_password = os.getenv('PROXY_PASSWORD')
            
            if proxy_username and proxy_password:
                logger.info("Initializing YouTubeTranscriptApi with Webshare proxy")
                self.transcript_api = YouTubeTranscriptApi(
                    proxy_config=WebshareProxyConfig(
                        proxy_username=proxy_username,
                        proxy_password=proxy_password,
                    )
                )
            else:
                logger.warning("Proxy enabled but credentials missing, using default API")
                self.transcript_api = YouTubeTranscriptApi()
        else:
            logger.info("Using YouTubeTranscriptApi without proxy")
            self.transcript_api = YouTubeTranscriptApi()

    def get_transcript(self, video_id: str) -> str:
        """Get and clean transcript from YouTube"""
        try:
            logger.info(f"Getting transcript for video: {video_id}")
            
            # Use our configured API instance instead of the static method
            transcript_list = self.transcript_api.get_transcript(video_id)
            full_transcript = ' '.join(item['text'] for item in transcript_list)
            
            logger.info(f"Successfully retrieved transcript for video: {video_id}")
            return full_transcript.strip()
            
        except Exception as e:
            logger.error(f"Failed to get transcript for video {video_id}: {str(e)}")
            raise Exception(f"Failed to get transcript: {str(e)}")

    def analyze_transcript(self, transcript: str) -> dict:
        """Get key points from transcript"""
        try:
            logger.info("Analyzing transcript...")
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
            
            logger.info(f"Successfully extracted {len(points)} key points from transcript")
            return {
                'status': 'success',
                'key_points': points
            }
            
        except Exception as e:
            logger.error(f"Error analyzing transcript: {str(e)}")
            return {
                'status': 'error',
                'message': str(e)
            }

    def get_reply_context(self, video_id: str) -> dict:
        """Get transcript and key points"""
        try:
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
            logger.error(f"Error getting reply context for video {video_id}: {str(e)}")
            return {
                'status': 'error',
                'message': str(e)
            }