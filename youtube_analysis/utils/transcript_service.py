from openai import OpenAI
import os
from youtube_transcript_api import YouTubeTranscriptApi, TranscriptsDisabled, NoTranscriptFound
import random
import re

class TranscriptService:
    def __init__(self):
        self.client = OpenAI(api_key=os.getenv('OPENAI_API_KEY'))
        self.system_prompt = """You are a skilled content analyst. Extract the key points from this transcript as a comprehensive list of bullet points. Each point should be a clear, standalone fact from the video."""
        
        # Set up proxy settings
        self.use_proxy = os.getenv('USE_PROXY') == 'true'
        
        if self.use_proxy:
            # Get the proxy base username and add numbers
            proxy_base = os.getenv('PROXY_USERNAME', 'jlydmftx')
            self.proxy_usernames = []
            for i in range(1, 11):  # Use proxies 1-10
                self.proxy_usernames.append(f"{proxy_base}-{i}")
            
            self.proxy_password = os.getenv('PROXY_PASSWORD')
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
            
            # For very long transcripts, take a sample to avoid timeouts
            if len(transcript) > 40000:
                first_part = transcript[:8000]
                middle_start = len(transcript) // 2 - 4000
                middle_part = transcript[middle_start:middle_start + 8000]
                last_part = transcript[-8000:]
                analysis_text = f"{first_part}\n...[middle content omitted]...\n{middle_part}\n...[additional content omitted]...\n{last_part}"
            else:
                analysis_text = transcript
                
            response = self.client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": self.system_prompt},
                    {"role": "user", "content": f"Extract key points from this transcript (max 20 points):\n\n{analysis_text}"}
                ],
                temperature=0.3,
                max_tokens=500  # Limit response size
            )
            
            # Extract bullet points from response
            points = []
            content_lines = response.choices[0].message.content.split('\n')
            for line in content_lines:
                line = line.strip()
                # Check for various bullet point formats
                if (line.startswith('-') or line.startswith('•') or 
                    line.startswith('*') or (line.startswith(str(len(points)+1)) and '.' in line[:3])):
                    # Clean up the bullet point marker
                    clean_point = re.sub(r'^[-•*\d.]+\s*', '', line).strip()
                    if clean_point:
                        points.append(clean_point)
            
            # If no bullet points found, create generic ones from the response content
            if not points:
                content = response.choices[0].message.content
                sentences = content.split('.')
                # Create points from first few sentences if available
                points = [s.strip() + '.' for s in sentences[:5] if len(s.strip()) > 10]
                
                # If still no points, add generic fallback
                if not points:
                    points = ["Video contains detailed content", "Multiple topics discussed in the video"]
            
            print(f"Successfully extracted {len(points)} key points")
            return {
                'status': 'success',
                'key_points': points
            }
            
        except Exception as e:
            print(f"Error analyzing transcript: {str(e)}")
            # Return error status with fallback points
            return {
                'status': 'error',  # More accurate than 'success'
                'error': str(e),
                'key_points': [
                    "Video transcript analyzed",
                    "Key points extraction simplified",
                    "Review video content for details"
                ]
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