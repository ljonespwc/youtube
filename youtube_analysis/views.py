from flask import Blueprint, render_template, request, jsonify
from .models import db, Video, Comment
from .utils.youtube_service import get_all_comment_threads
from .utils.summary_service import SummaryService
from .utils.embedding_service import EmbeddingService
from .utils.clustering import compute_clusters, cosine_similarity, calculate_optimal_clusters
import plotly.figure_factory as ff
import numpy as np
from collections import defaultdict
import os
from datetime import time
from flask import current_app
import time
from pyyoutube import Api
from flask import Response
import json

bp = Blueprint('main', __name__, template_folder='templates')
embedding_service = EmbeddingService()
summary_service = SummaryService()
api = Api(api_key=os.getenv('YOUTUBE_API_KEY'))

@bp.route('/')
def index():
    return render_template('index.html')

@bp.route('/process_video', methods=['POST'])
def process_video():
    video_id = request.form.get('video_id')
    
    try:
        video = Video.query.get(video_id)
        if not video:
            video_details = api.get_video_by_id(video_id=video_id)
            threads = get_all_comment_threads(api, video_id)
            
            video = Video(
                video_id=video_id,
                title=video_details.items[0].snippet.title
            )
            db.session.add(video)
            db.session.commit()

            processed_comments = 0
            failed_embeddings = 0
            
            # Collect all comments first
            comments_to_process = []
            for t in threads:
                for item in t.items:
                    comment_data = {
                        'id': item.snippet.topLevelComment.id,
                        'author': item.snippet.topLevelComment.snippet.authorDisplayName,
                        'text': item.snippet.topLevelComment.snippet.textDisplay
                    }
                    if not Comment.query.get(comment_data['id']):
                        comments_to_process.append(comment_data)

            # Process comments in batches
            if comments_to_process:
                texts = [c['text'] for c in comments_to_process]
                embeddings = embedding_service.process_in_batches(texts)
                
                for comment_data, embedding in zip(comments_to_process, embeddings):
                    if embedding is not None:
                        comment = Comment(
                            comment_id=comment_data['id'],
                            video_id=video_id,
                            author=comment_data['author'],
                            text=comment_data['text'],
                            embedding=embedding
                        )
                        db.session.add(comment)
                        processed_comments += 1
                    else:
                        failed_embeddings += 1
                    
                    # Commit every 50 comments
                    if processed_comments % 50 == 0:
                        db.session.commit()

            # Final commit
            db.session.commit()

            return jsonify({
                'status': 'success',
                'video_id': video_id,
                'processed_comments': processed_comments,
                'failed_embeddings': failed_embeddings,
                'total_comments': len(comments_to_process)
            })

        return jsonify({
            'status': 'success',
            'video_id': video_id,
            'message': 'Video already processed'
        })

    except Exception as e:
        print(f"Process video error: {e}")
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@bp.route('/search_comments', methods=['POST'])
def search_comments():
    video_id = request.form.get('video_id')
    search_term = request.form.get('search_term')
    
    # Get comments and embeddings
    comments = Comment.query.filter_by(video_id=video_id).all()
    all_comments = [c.text for c in comments]
    embeddings = [c.embedding for c in comments]
    
    # Create search embedding
    search_embedding = embedding_service.create_embedding(search_term)
    
    # Find similar comments
    results = [
        (comment, cosine_similarity(embedding, search_embedding))
        for comment, embedding in zip(all_comments, embeddings)
    ]
    top_results = sorted(results, key=lambda x: x[1]*-1)[:5]
    
    return jsonify({'results': top_results})

@bp.route('/get_clusters', methods=['POST'])
def get_clusters():
    video_id = request.form.get('video_id')
    
    try:
        # Get comments and embeddings
        comments = Comment.query.filter_by(video_id=video_id).all()
        all_comments = [c.text for c in comments]
        embeddings = [c.embedding for c in comments if c.embedding is not None]
        
        if not embeddings:
            return jsonify({'error': 'No embeddings found'}), 400

        # Calculate optimal number of clusters
        n_clusters = calculate_optimal_clusters(len(comments))
        
        # Convert embeddings to numpy array
        embeddings_array = np.array(embeddings)
        
        # Compute clusters
        groups, labels = compute_clusters(embeddings_array, all_comments, n_clusters)
        
        # Generate summaries for each cluster
        cluster_data = {}
        for cluster_num, comments in groups.items():
            cluster_data[cluster_num] = {
                'comments': comments,
                'size': len(comments)
            }
        
        summaries = summary_service.summarize_clusters(cluster_data)
        
        # Convert to format suitable for JSON
        clusters_list = [
            {
                'cluster': int(cluster),
                'size': len(comments),
                'comments': comments,
                'summary': summaries.get(cluster, "Miscellaneous Comments")  # Add summary
            }
            for cluster, comments in groups.items()
        ]
        
        # Sort clusters by size in descending order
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
def process_progress(video_id):
    try:
        comments = Comment.query.filter_by(video_id=video_id).count()
        video = Video.query.get(video_id)
        
        if not video:
            return jsonify({
                'progress': 0,
                'processed': 0,
                'total': 0
            })
        
        # Get or estimate total comments
        total = Comment.query.filter_by(video_id=video_id).count()
        if total == 0:
            return jsonify({
                'progress': 0,
                'processed': 0,
                'total': 0
            })
            
        progress = min(100, int((comments / total) * 100))
        
        return jsonify({
            'progress': progress,
            'processed': comments,
            'total': total
        })
        
    except Exception as e:
        print(f"Progress check error: {e}")
        return jsonify({
            'progress': 0,
            'processed': 0,
            'total': 0
        })