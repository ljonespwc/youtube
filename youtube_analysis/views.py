from flask import Blueprint, render_template, request, jsonify
from .models import db, Video, Comment
from .utils.youtube_service import get_all_comment_threads
from .utils.embedding_service import EmbeddingService
from .utils.clustering import compute_clusters, cosine_similarity
import plotly.figure_factory as ff
import numpy as np
from pyyoutube import Api
import os

bp = Blueprint('main', __name__, template_folder='templates')
embedding_service = EmbeddingService()
api = Api(api_key=os.getenv('YOUTUBE_API_KEY'))

@bp.route('/')
def index():
    return render_template('index.html')

@bp.route('/process_video', methods=['POST'])
def process_video():
    video_id = request.form.get('video_id')
    
    # Check if video exists in database
    video = Video.query.get(video_id)
    if not video:
        # Get video details and comments
        video_details = api.get_video_by_id(video_id=video_id)
        threads = get_all_comment_threads(video_id)
        
        # Extract comments and metadata
        comments_data = [
            {
                'id': item.snippet.topLevelComment.id,
                'author': item.snippet.topLevelComment.snippet.authorDisplayName,
                'text': item.snippet.topLevelComment.snippet.textDisplay
            }
            for t in threads for item in t.items
        ]
        
        # Create embeddings
        embeddings = embedding_service.create_embeddings(
            [c['text'] for c in comments_data]
        )
        
        # Save to database
        video = Video(
            video_id=video_id,
            title=video_details.items[0].snippet.title
        )
        db.session.add(video)
        
        for comment_data, embedding in zip(comments_data, embeddings):
            comment = Comment(
                comment_id=comment_data['id'],
                video_id=video_id,
                author=comment_data['author'],
                text=comment_data['text'],
                embedding=embedding
            )
            db.session.add(comment)
            
        db.session.commit()
    
    return jsonify({'status': 'success', 'video_id': video_id})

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
    n_clusters = int(request.form.get('n_clusters', 5))
    
    # Get comments and embeddings
    comments = Comment.query.filter_by(video_id=video_id).all()
    all_comments = [c.text for c in comments]
    embeddings = [c.embedding for c in comments]
    
    # Create dendrogram
    fig = ff.create_dendrogram(np.array(embeddings))
    fig.update_layout(margin=dict(l=0, r=20, t=20, b=20))
    
    # Compute clusters
    clusters = compute_clusters(embeddings, all_comments, n_clusters=n_clusters)[0]
    sorted_clusters = sorted(clusters.items(), key=lambda x: len(x[1]) * -1)
    
    return jsonify({
        'dendrogram': fig.to_json(),
        'clusters': sorted_clusters
    })