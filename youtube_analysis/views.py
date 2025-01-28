from flask import Blueprint, render_template, request, jsonify, Response, current_app
from flask_login import login_required, current_user
from .models import db, Video, Comment
from .utils.youtube_service import get_all_comment_threads
from .utils.summary_service import SummaryService
from .utils.sentiment_service import SentimentService
from .utils.embedding_service import EmbeddingService
from .utils.clustering import compute_clusters, cosine_similarity, calculate_optimal_clusters
import numpy as np
from pyyoutube import Api
import json
import os
import time

bp = Blueprint('main', __name__, template_folder='templates')

# Validate API keys at startup
if not os.getenv('OPENAI_API_KEY') or not os.getenv('YOUTUBE_API_KEY'):
    raise ValueError("Missing required API keys")

embedding_service = EmbeddingService()
sentiment_service = SentimentService(embedding_service)
summary_service = SummaryService()
api = Api(api_key=os.getenv('YOUTUBE_API_KEY'))

@bp.route('/')
@login_required
def index():
    return render_template('index.html')

@bp.route('/process_video', methods=['POST'])
@login_required
def process_video():
    video_id = request.form.get('video_id')
    if not video_id:
        return jsonify({'error': 'Video ID is required'}), 400
    
    try:
        # Check if video already processed
        video = Video.query.filter_by(video_id=video_id, user_id=current_user.id).first()
        if video:
            return jsonify({
                'status': 'success',
                'video_id': video_id,
                'message': 'Video already processed'
            })

        # Get video details from YouTube
        try:
            video_details = api.get_video_by_id(
                video_id=video_id,
                parts=["snippet", "statistics"]  # Separate parts in list
            )
            if not video_details.items:
                return jsonify({'error': 'Video not found on YouTube'}), 404

            # Get comment count from video statistics
            comment_count = int(video_details.items[0].statistics.commentCount)

            # Check if comments exceed beta limit
            if comment_count > 1000:
                return jsonify({
                    'error': f'This video has {comment_count:,} comments. During the beta phase, we can only process videos with 1,000 comments or fewer.'
                }), 400
        except Exception as e:
            return jsonify({'error': f'Failed to fetch video details: {str(e)}'}), 400

        # Get comments from YouTube
        try:
            threads = get_all_comment_threads(api, video_id)
            if not threads:
                return jsonify({'error': 'No comments found for this video'}), 404
        except Exception as e:
            return jsonify({'error': f'Failed to fetch comments: {str(e)}'}), 400

        # Create video record
        video = Video(
            video_id=video_id,
            title=video_details.items[0].snippet.title,
            user_id=current_user.id  # Add this line
        )
        db.session.add(video)
        db.session.commit()

        # Process comments
        processed_comments = 0
        failed_embeddings = 0
        comments_to_process = []

        # Collect unique comments
        existing_comment_ids = set(c.comment_id for c in Comment.query.filter_by(video_id=video_id).all())
        for thread in threads:
            for item in thread.items:
                comment_data = {
                    'id': item.snippet.topLevelComment.id,
                    'author': item.snippet.topLevelComment.snippet.authorDisplayName,
                    'text': item.snippet.topLevelComment.snippet.textDisplay
                }
                if comment_data['id'] not in existing_comment_ids:
                    comments_to_process.append(comment_data)

        if not comments_to_process:
            return jsonify({
                'status': 'success',
                'video_id': video_id,
                'message': 'No new comments to process'
            })

        # Process comments in batches
        texts = [c['text'] for c in comments_to_process]
        embeddings = embedding_service.process_in_batches(texts)
        
        if embeddings is None:
            return jsonify({'error': 'Failed to generate embeddings'}), 500

        # Process in smaller batches for database operations
        db_batch_size = 50
        for i in range(0, len(comments_to_process), db_batch_size):
            batch = comments_to_process[i:i + db_batch_size]
            batch_embeddings = embeddings[i:i + db_batch_size]
            
            try:
                for comment_data, embedding in zip(batch, batch_embeddings):
                    # Double check if comment exists right before insertion
                    if Comment.query.get(comment_data['id']) is None and embedding is not None:
                        sentiment_score, is_toxic = sentiment_service.analyze_comment(
                            comment_data['text'],
                            embedding=embedding
                        )
                        
                        comment = Comment(
                            comment_id=comment_data['id'],
                            video_id=video_id,
                            author=comment_data['author'],
                            text=comment_data['text'],
                            embedding=embedding,
                            sentiment_score=sentiment_score,
                            is_toxic=is_toxic
                        )
                        db.session.add(comment)
                        processed_comments += 1
                    else:
                        failed_embeddings += 1
                
                db.session.commit()
                print(f"Processed {processed_comments} comments with sentiment")
                
            except Exception as e:
                print(f"Error in batch {i//db_batch_size + 1}: {e}")
                db.session.rollback()
                continue

        # Calculate sentiment summary
        comments = Comment.query.filter_by(video_id=video_id).all()
        total_comments = len(comments)
        sentiment_counts = {
            'positive': len([c for c in comments if c.sentiment_category == 'positive']),
            'negative': len([c for c in comments if c.sentiment_category == 'negative']),
            'neutral': len([c for c in comments if c.sentiment_category == 'neutral'])
        }

        return jsonify({
            'status': 'success',
            'video_id': video_id,
            'processed_comments': processed_comments,
            'failed_embeddings': failed_embeddings,
            'total_comments': len(comments_to_process),
            'sentiment_summary': {
                'total': total_comments,
                'positive': sentiment_counts['positive'],
                'negative': sentiment_counts['negative'],
                'neutral': sentiment_counts['neutral']
            }
        })

    except Exception as e:
        print(f"Process video error: {e}")
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@bp.route('/search_comments', methods=['POST'])
@login_required
def search_comments():
    video_id = request.form.get('video_id')
    search_term = request.form.get('search_term')
    limit = int(request.form.get('limit', 10))
    min_similarity = float(request.form.get('min_similarity', 0.4))
    
    try:
        # Input validation
        if not video_id or not search_term:
            return jsonify({'error': 'Missing required parameters'}), 400
            
        if limit < 1 or limit > 50:
            return jsonify({'error': 'Invalid limit parameter'}), 400

        # Get comments and embeddings
        video = Video.query.filter_by(video_id=video_id, user_id=current_user.id).first()
        if not video:
            return jsonify({'error': 'Video not found or unauthorized'}), 404
        comments = Comment.query.filter_by(video_id=video_id).all()
        if not comments:
            return jsonify({'error': 'No comments found'}), 404

        # Include sentiment scores
        comment_data = [(c.text, c.embedding, c.sentiment_score) for c in comments]
        texts, embeddings, sentiments = zip(*comment_data)
        
        # Create search embedding
        search_embedding = embedding_service.create_embedding(search_term)
        if not search_embedding:
            return jsonify({'error': 'Failed to create search embedding'}), 500
        
        # Find similar comments (now including sentiment)
        results = [
            (text, cosine_similarity(embedding, search_embedding), sentiment)
            for text, embedding, sentiment in zip(texts, embeddings, sentiments)
            if embedding is not None
        ]
        
        # More explicit filtering
        filtered_results = []
        for result in results:
            similarity = result[1]
            if similarity >= min_similarity:  # Strict comparison
                filtered_results.append(result)
        
        if not filtered_results:
            return jsonify({
                'results': [],
                'total_matches': 0,
                'shown_results': 0,
                'message': f'No results with similarity >= {min_similarity * 100}%'
            })
            
        top_results = sorted(filtered_results, key=lambda x: x[1], reverse=True)[:limit]
        
        return jsonify({
            'results': top_results,
            'total_matches': len(filtered_results),
            'shown_results': len(top_results)
        })
        
    except Exception as e:
        print(f"Search error: {e}")
        return jsonify({'error': 'Search failed'}), 500

@bp.route('/get_clusters', methods=['POST'])
@login_required
def get_clusters():
    video_id = request.form.get('video_id')
    if not video_id:
        return jsonify({'error': 'Video ID is required'}), 400
    
    try:
        video = Video.query.filter_by(video_id=video_id, user_id=current_user.id).first()
        if not video:
            return jsonify({'error': 'Video not found or unauthorized'}), 404
        
        comments = Comment.query.filter_by(video_id=video_id).all()
        if not comments:
            return jsonify({'error': 'No comments found'}), 404
            
        all_comments = [c.text for c in comments]
        embeddings = [c.embedding for c in comments if c.embedding is not None]
        
        if not embeddings:
            return jsonify({'error': 'No valid embeddings found'}), 400

        n_clusters = calculate_optimal_clusters(len(comments))
        embeddings_array = np.array(embeddings)
        groups, _ = compute_clusters(embeddings_array, all_comments, n_clusters)
        
        # Prepare cluster data
        cluster_data = {
            cluster: {
                'comments': comments,
                'size': len(comments)
            }
            for cluster, comments in groups.items()
        }
        
        summaries = summary_service.summarize_clusters(cluster_data)
        
        clusters_list = [
            {
                'cluster': int(cluster),
                'size': len(comments),
                'comments': [
                    {
                        'text': comment,
                        'sentiment': Comment.query.filter_by(video_id=video_id, text=comment).first().sentiment_score
                    } 
                    for comment in comments
                ],
                'summary': summaries.get(cluster, "Miscellaneous Comments")
            }
            for cluster, comments in groups.items()
        ]
        
        clusters_list.sort(key=lambda x: x['size'], reverse=True)
        
        return jsonify({
            'clusters': clusters_list,
            'cluster_count': n_clusters,
            'total_comments': len(comments)
        })
        
    except Exception as e:
        print(f"Clustering error: {e}")
        return jsonify({'error': str(e)}), 500
    
@bp.route('/process_progress/<video_id>')
@login_required
def process_progress(video_id):
    if not video_id:
        return jsonify({'progress': 0, 'processed': 0, 'total': 0})
    
    try:
        video = Video.query.filter_by(video_id=video_id, user_id=current_user.id).first()
        if not video:
            return jsonify({'progress': 0, 'processed': 0, 'total': 0})
        
        processed = Comment.query.filter_by(video_id=video_id).count()
        progress = min(100, int((processed / processed or 1) * 100))
        
        return jsonify({
            'progress': progress,
            'processed': processed,
            'total': processed
        })
        
    except Exception as e:
        print(f"Progress check error: {e}")
        return jsonify({'progress': 0, 'processed': 0, 'total': 0})
    
@bp.route('/get_sentiment_summary/<video_id>')
@login_required
def get_sentiment_summary(video_id):
    try:
        video = Video.query.filter_by(video_id=video_id, user_id=current_user.id).first()
        if not video:
            return jsonify({'error': 'Video not found or unauthorized'}), 404
        comments = Comment.query.filter_by(video_id=video_id).all()
        
        if not comments:
            return jsonify({'error': 'No comments found'}), 404
        
        toxic_comments = [c for c in comments if c.is_toxic]
        
        summary = {
            'positive': len([c for c in comments if c.sentiment_category == 'positive']),
            'neutral': len([c for c in comments if c.sentiment_category == 'neutral']),
            'negative': len([c for c in comments if c.sentiment_category == 'negative']),
            'total': len(comments),
            'toxic': len(toxic_comments),
            'toxic_percentage': round((len(toxic_comments) / len(comments)) * 100, 1) if comments else 0
        }
        
        return jsonify(summary)
    except Exception as e:
        print(f"Error getting sentiment summary: {e}")
        return jsonify({'error': 'Failed to get sentiment summary'}), 500