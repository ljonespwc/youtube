from openai import OpenAI
import os
from youtube_transcript_api import YouTubeTranscriptApi, TranscriptsDisabled, NoTranscriptFound
from youtube_transcript_api.proxies import WebshareProxyConfig

class TranscriptService:
    def __init__(self):
        self.client = OpenAI(api_key=os.getenv('OPENAI_API_KEY'))
        self.system_prompt = """You are a skilled content analyst. Extract the key points from this transcript as a comprehensive list of bullet points. Each point should be a clear, standalone fact from the video."""
        
        # Set up the YouTube Transcript API with proxy if needed
        use_proxy = os.getenv('USE_PROXY') == 'true'
        print(f"USE_PROXY environment variable: {os.getenv('USE_PROXY')}")
        
        if use_proxy:
            proxy_username = os.getenv('PROXY_USERNAME')
            proxy_password = os.getenv('PROXY_PASSWORD')
            
            print(f"Proxy Username available: {bool(proxy_username)}")
            print(f"Proxy Password available: {bool(proxy_password)}")
            
            if proxy_username and proxy_password:
                print(f"Setting up WebshareProxyConfig with username: {proxy_username}")
                
                # Create a proxy config instance
                proxy_config = WebshareProxyConfig(
                    proxy_username=proxy_username,
                    proxy_password=proxy_password
                )
                
                # Initialize YouTubeTranscriptApi with proxy config
                print("Initializing YouTubeTranscriptApi with Webshare proxy")
                self.transcript_api = YouTubeTranscriptApi(proxy_config=proxy_config)
            else:
                print("WARNING: Proxy enabled but credentials missing, using default API")
                self.transcript_api = None
        else:
            print("Using YouTubeTranscriptApi without proxy")
            self.transcript_api = None

    def get_transcript(self, video_id: str) -> str:
        """Get and clean transcript from YouTube"""
        try:
            print(f"Getting transcript for video: {video_id}")
            print(f"Using proxy: {self.transcript_api is not None}")
            
            # Use our configured API instance or fall back to static method
            if self.transcript_api:
                print("Fetching transcript with proxy...")
                transcript_list = self.transcript_api.get_transcript(video_id)
            else:
                print("Fetching transcript without proxy...")
                transcript_list = YouTubeTranscriptApi.get_transcript(video_id)
                
            full_transcript = ' '.join(item['text'] for item in transcript_list)
            
            print(f"Successfully retrieved transcript for video: {video_id} (length: {len(full_transcript)} chars)")
            return full_transcript.strip()
            
        except Exception as e:
            print(f"Failed to get transcript for video {video_id}: {str(e)}")
            raise Exception(f"Failed to get transcript: {str(e)}")

    def analyze_transcript(self, transcript: str) -> dict:
        """Get key points from transcript"""
        try:
            print(f"Analyzing transcript of length: {len(transcript)} chars")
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
            
            print(f"Successfully extracted {len(points)} key points from transcript")
            return {
                'status': 'success',
                'key_points': points
            }
            
        except Exception as e:
            print(f"Error analyzing transcript: {str(e)}")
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
                print(f"Error in analysis: {analysis['message']}")
                raise Exception(analysis['message'])
                
            return {
                'status': 'success',
                'transcript': transcript,
                'key_points': analysis['key_points']
            }
            
        except Exception as e:
            print(f"Error getting reply context for video {video_id}: {str(e)}")
            return {
                'status': 'error',
                'message': str(e)
            }