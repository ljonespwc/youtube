# youtube_analysis/utils/youtube_comment_service.py
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from google.oauth2.credentials import Credentials
import os
import logging

logger = logging.getLogger(__name__)

class YouTubeCommentService:
    def __init__(self):
        self.api_key = os.getenv('YOUTUBE_API_KEY')
        
    def get_youtube_service(self, credentials=None):
        """Build and return a YouTube API service with or without auth"""
        if credentials:
            return build('youtube', 'v3', credentials=credentials)
        else:
            return build('youtube', 'v3', developerKey=self.api_key)
    
    def post_reply(self, credentials_dict, parent_comment_id, reply_text):
        """Post a reply to a YouTube comment"""
        try:
            # Convert dictionary to credentials object
            credentials = Credentials(
                token=credentials_dict['token'],
                refresh_token=credentials_dict.get('refresh_token'),
                token_uri=credentials_dict['token_uri'],
                client_id=credentials_dict['client_id'],
                client_secret=credentials_dict['client_secret'],
                scopes=['https://www.googleapis.com/auth/youtube.force-ssl']
            )
            
            # Get authenticated YouTube service
            youtube = self.get_youtube_service(credentials)
            
            # Prepare comment resource
            comment_resource = {
                'snippet': {
                    'parentId': parent_comment_id,
                    'textOriginal': reply_text
                }
            }
            
            logger.info(f"Posting reply to comment ID: {parent_comment_id}")
            
            # Execute insert request
            response = youtube.comments().insert(
                part='snippet',
                body=comment_resource
            ).execute()
            
            logger.info(f"Successfully posted reply to comment {parent_comment_id}")
            return {
                'success': True,
                'comment_id': response.get('id'),
                'published_at': response.get('snippet', {}).get('publishedAt')
            }
            
        except HttpError as e:
            error_content = str(e)
            logger.error(f"YouTube API error ({e.resp.status}): {error_content}")
            
            if e.resp.status in [401, 403]:
                return {
                    'success': False,
                    'error': 'Authorization error. Please reconnect your YouTube account.',
                    'needs_reauth': True
                }
            return {
                'success': False,
                'error': f"YouTube API error: {error_content}"
            }
            
        except Exception as e:
            logger.error(f"Error posting reply to comment {parent_comment_id}: {str(e)}")
            return {
                'success': False,
                'error': f"Error posting reply: {str(e)}"
            }