from openai import OpenAI
import os
from youtube_transcript_api import YouTubeTranscriptApi, TranscriptsDisabled, NoTranscriptFound
import random

class TranscriptService:
    def __init__(self):
        self.client = OpenAI(api_key=os.getenv('OPENAI_API_KEY'))
        self.system_prompt = """You are a skilled content analyst. Extract the key points from this transcript as a comprehensive list of bullet points. Each point should be a clear, standalone fact from the video."""
        
        # Set up proxy settings
        self.use_proxy = os.getenv('USE_PROXY') == 'true'
        print(f"USE_PROXY environment variable: {os.getenv('USE_PROXY')}")
        
        if self.use_proxy:
            # Get the proxy base username and add numbers
            proxy_base = os.getenv('PROXY_USERNAME', 'jlydmftx')
            self.proxy_usernames = []
            for i in range(1, 11):  # Use proxies 1-10
                self.proxy_usernames.append(f"{proxy_base}-{i}")
            
            self.proxy_password = os.getenv('PROXY_PASSWORD')
            print(f"Proxy base username: {proxy_base}")
            print(f"Proxy usernames generated: {self.proxy_usernames[0]}, ... (10 total)")
            print(f"Proxy Password available: {bool(self.proxy_password)}")
        else:
            self.proxy_usernames = []
            self.proxy_password = None

    def get_transcript(self, video_id: str) -> str:
        """Get and clean transcript from YouTube"""
        last_error = None
        
        # Try with each proxy in sequence
        for attempt, proxy_username in enumerate(self.proxy_usernames if self.use_proxy else [None]):
            try:
                print(f"Getting transcript for video: {video_id} (Attempt {attempt+1})")
                
                # Set up proxies
                proxies = None
                if self.use_proxy and proxy_username and self.proxy_password:
                    print(f"Using proxy username: {proxy_username}")
                    
                    # Format: {scheme://username:password@proxy:port}
                    proxy_url = f"http://{proxy_username}:{self.proxy_password}@p.webshare.io:80/"
                    proxies = {
                        'http': proxy_url,
                        'https': proxy_url
                    }
                    print(f"Proxy URL created: {proxy_url.replace(self.proxy_password, '****')}")
                
                # Use the proxies directly
                print(f"Fetching transcript with proxies: {proxies is not None}")
                transcript_list = YouTubeTranscriptApi.get_transcript(video_id, proxies=proxies)
                
                full_transcript = ' '.join(item['text'] for item in transcript_list)
                
                print(f"Successfully retrieved transcript with {proxy_username if proxy_username else 'no proxy'}")
                print(f"Transcript length: {len(full_transcript)} chars")
                return full_transcript.strip()
                
            except Exception as e:
                last_error = e
                print(f"Attempt {attempt+1} failed with proxy {proxy_username}: {str(e)}")
                # Continue to next proxy
        
        # If we get here, all attempts failed
        if self.use_proxy:
            error_msg = f"Failed to get transcript after trying all {len(self.proxy_usernames)} proxies. Last error: {str(last_error)}"
        else:
            error_msg = f"Failed to get transcript without proxy: {str(last_error)}"
            
        print(error_msg)
        raise Exception(f"Failed to get transcript: {str(last_error)}")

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