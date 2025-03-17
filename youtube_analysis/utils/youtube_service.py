from pyyoutube import Api
from typing import List, Optional
from time import sleep
from dateutil import parser
from datetime import datetime

def get_all_comment_threads(
    api: Api, 
    video_id: str, 
    per_page: int = 100, 
    max_retries: int = 3, 
    print_progress: bool = False, 
    max_comments: int = None,
    published_after: datetime = None
) -> List:
    """
    Fetch comment threads for a YouTube video up to a specified limit.
    
    Args:
        api: Initialized YouTube API client
        video_id: YouTube video ID to fetch comments for
        per_page: Number of comments to fetch per request (default: 100)
        max_retries: Maximum number of retry attempts for failed requests (default: 3)
        print_progress: Whether to print progress messages
        max_comments: Maximum number of comments to fetch (optional)
        published_after: Only fetch comments published after this datetime (optional)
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
            
            retry_count = 0
            
            if not response or not response.items:
                break
            
            # Filter comments by timestamp if needed
            if published_after:
                filtered_items = [
                    item for item in response.items 
                    if parser.parse(item.snippet.topLevelComment.snippet.publishedAt) > published_after
                ]
                if not filtered_items:
                    break
                response.items = filtered_items
            
            threads.append(response)
            total_comments += len(response.items)
            
            if print_progress:
                print(f"Fetched {len(response.items)} top-level comments. Total: {total_comments}")
            
            # Stop if we've reached the maximum
            if max_comments and total_comments >= max_comments:
                break
                
            token = getattr(response, 'nextPageToken', None)
            if not token:
                break
                
            sleep(0.1)
            
        except Exception as e:
            retry_count += 1
            if retry_count >= max_retries:
                print(f"Failed to fetch comments after {max_retries} attempts: {e}")
                break
                
            print(f"Error fetching comments (attempt {retry_count}/{max_retries}): {e}")
            sleep(1 * retry_count)
            continue
    
    if not threads and print_progress:
        print(f"Warning: No comments found for video {video_id}")
        
    return threads