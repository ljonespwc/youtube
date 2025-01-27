from flask import Blueprint, render_template, request, jsonify
from .models import db, Video, Comment
from .utils.youtube_service import get_all_comment_threads
from .utils.embedding_service import EmbeddingService
from .utils.clustering import compute_clusters, cosine_similarity
import plotly.figure_factory as ff
import numpy as np
from scipy.cluster.hierarchy import linkage, cut_tree, dendrogram
from collections import defaultdict
import os
from datetime import time
from pyyoutube import Api

bp = Blueprint('main', __name__, template_folder='templates')
embedding_service = EmbeddingService()
api = Api(api_key=os.getenv('YOUTUBE_API_KEY'))

@bp.route('/')
def index():
    return render_template('index.html')

def debug_response(threads):
    print("\nDEBUG: API Response Structure")
    total_comments = 0
    for t in threads:
        print(f"\nThread count: {len(t.items)}")
        for item in t.items:
            total_comments += 1
            print(f"Comment ID: {item.snippet.topLevelComment.id}")
            # Check if replies exist and have a comments attribute
            if hasattr(item, 'replies') and hasattr(item.replies, 'comments'):
                reply_count = len(item.replies.comments)
                total_comments += reply_count
                print(f"  Has {reply_count} replies")
            
    print(f"\nTotal comments (including replies): {total_comments}")

@bp.route('/process_video', methods=['POST'])
def process_video():
    video_id = request.form.get('video_id')
    
    try:
        # Check if video exists in database
        video = Video.query.get(video_id)
        if not video:
            video_details = api.get_video_by_id(video_id=video_id)
            threads = get_all_comment_threads(api, video_id, per_page=100)
            
            # Add debug output here
            debug_response(threads)
            
            video = Video(
                video_id=video_id,
                title=video_details.items[0].snippet.title
            )
            db.session.add(video)
            db.session.commit()

            processed_comments = 0
            failed_embeddings = 0
            
            # Add some debugging
            total_comments = sum(len(t.items) for t in threads)
            print(f"Found {total_comments} top-level comments")

            for t in threads:
                for item in t.items:
                    comment_data = {
                        'id': item.snippet.topLevelComment.id,
                        'author': item.snippet.topLevelComment.snippet.authorDisplayName,
                        'text': item.snippet.topLevelComment.snippet.textDisplay
                    }
                    
                    # Skip if comment exists
                    if Comment.query.get(comment_data['id']):
                        continue
                    
                    # Create embedding
                    embedding = embedding_service.create_embedding(comment_data['text'])
                    if embedding is None:
                        failed_embeddings += 1
                        continue

                    comment = Comment(
                        comment_id=comment_data['id'],
                        video_id=video_id,
                        author=comment_data['author'],
                        text=comment_data['text'],
                        embedding=embedding
                    )
                    
                    db.session.add(comment)
                    processed_comments += 1
                    
                    # Commit every 10 comments
                    if processed_comments % 10 == 0:
                        try:
                            db.session.commit()
                            print(f"Processed {processed_comments} comments")
                        except Exception as e:
                            print(f"Error committing batch: {e}")
                            db.session.rollback()

            # Final commit for remaining comments
            try:
                db.session.commit()
                print(f"Processed final batch: {processed_comments % 10} comments")
            except Exception as e:
                print(f"Error in final commit: {e}")
                db.session.rollback()

            return jsonify({
                'status': 'success',
                'video_id': video_id,
                'processed_comments': processed_comments,
                'failed_embeddings': failed_embeddings,
                'total_comments': total_comments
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
    
    search_embedding = embedding_service.create_embedding(search_term)
    if not search_embedding:
        return jsonify({'error': 'Could not create search embedding'}), 400
    
    # Using pgvector's native similarity search
    results = db.session.execute("""
        SELECT text, 1 - (embedding <=> :search_embedding) as similarity
        FROM comments
        WHERE video_id = :video_id
        ORDER BY embedding <=> :search_embedding
        LIMIT 5
    """, {
        'search_embedding': search_embedding,
        'video_id': video_id
    }).fetchall()
    
    return jsonify({'results': [(r.text, float(r.similarity)) for r in results]})

@bp.route('/get_clusters', methods=['POST'])
def get_clusters():
    video_id = request.form.get('video_id')
    n_clusters = int(request.form.get('n_clusters', 5))
    
    try:
        # Get comments and embeddings
        comments = Comment.query.filter_by(video_id=video_id).all()
        all_comments = [c.text for c in comments]
        embeddings = [c.embedding for c in comments if c.embedding is not None]
        
        if not embeddings:
            return jsonify({'error': 'No embeddings found'}), 400

        # Convert embeddings to numpy array
        embeddings_array = np.array(embeddings)
        
        # Create dendrogram
        fig = ff.create_dendrogram(embeddings_array)
        fig.update_layout(margin=dict(l=0, r=20, t=20, b=20))
        
        # Compute clusters
        complete_clustering = linkage(embeddings_array, method="complete", metric="cosine")
        cluster_labels = cut_tree(complete_clustering, n_clusters=n_clusters).reshape(-1,)
        
        # Create groups
        groups = defaultdict(list)
        for comment, label in zip(all_comments, cluster_labels):
            groups[int(label)].append(comment)
        
        # Convert to format suitable for JSON
        clusters_list = [
            {
                'cluster': int(cluster),
                'size': len(comments),
                'comments': comments
            }
            for cluster, comments in groups.items()
        ]
        
        return jsonify({
            'dendrogram': fig.to_json(),
            'clusters': clusters_list
        })
        
    except Exception as e:
        print(f"Clustering error: {e}")
        return jsonify({'error': str(e)}), 500