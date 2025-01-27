from pyyoutube import Api
import os

def get_all_comment_threads(video_id, per_page=100):
    api = Api(api_key=os.getenv('YOUTUBE_API_KEY'))
    threads = []
    token = None
    
    while True:
        response = api.get_comment_threads(
            video_id=video_id,
            count=per_page,
            page_token=token
        )
        threads.append(response)
        token = response.nextPageToken
        if not token:
            break
    return threads