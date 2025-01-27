from pyyoutube import Api
import os

def get_all_comment_threads(api, video_id, per_page=100):
    threads = []
    token = None
    total_comments = 0
    
    while True:
        try:
            response = api.get_comment_threads(
                video_id=video_id,
                count=per_page,
                page_token=token,
                text_format='plainText',
                order='time',
                parts=['snippet']  # Remove 'replies'
            )
            
            if not response or not response.items:
                break
            
            threads.append(response)
            total_comments += len(response.items)
            print(f"Fetched {len(response.items)} top-level comments. Total: {total_comments}")
            
            token = getattr(response, 'nextPageToken', None)
            if not token:
                break
            
        except Exception as e:
            print(f"Error fetching comments: {e}")
            break
    
    return threads