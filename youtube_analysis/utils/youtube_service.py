from pyyoutube import Api
from typing import List, Optional
import os
from time import sleep

def get_all_comment_threads(api: Api, video_id: str, per_page: int = 100, max_retries: int = 3) -> List:
    """
    Fetch all comment threads for a YouTube video with pagination and retry logic.
    
    Args:
        api: Initialized YouTube API client
        video_id: YouTube video ID to fetch comments for
        per_page: Number of comments to fetch per request (default: 100)
        max_retries: Maximum number of retry attempts for failed requests (default: 3)
    
    Returns:
        List of comment thread responses
        
    Raises:
        ValueError: If video_id is invalid or empty
    """
    if not video_id:
        raise ValueError("Video ID cannot be empty")
        
    threads = []
    token: Optional[str] = None
    total_comments = 0
    retry_count = 0
    
    while True:
        try:
            response = api.get_comment_threads(
                video_id=video_id,
                count=per_page,
                page_token=token,
                text_format='plainText',
                order='time',
                parts=['snippet']
            )
            
            # Reset retry count on successful request
            retry_count = 0
            
            if not response or not response.items:
                break
            
            threads.append(response)
            total_comments += len(response.items)
            print(f"Fetched {len(response.items)} top-level comments. Total: {total_comments}")
            
            token = getattr(response, 'nextPageToken', None)
            if not token:
                break
                
            # Add small delay to avoid rate limits
            sleep(0.1)
            
        except Exception as e:
            retry_count += 1
            if retry_count >= max_retries:
                print(f"Failed to fetch comments after {max_retries} attempts: {e}")
                break
                
            print(f"Error fetching comments (attempt {retry_count}/{max_retries}): {e}")
            sleep(1 * retry_count)  # Exponential backoff
            continue
    
    if not threads:
        print(f"Warning: No comments found for video {video_id}")
        
    return threads