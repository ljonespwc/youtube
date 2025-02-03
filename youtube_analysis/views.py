from flask import Blueprint, render_template, request, jsonify, Response, current_app, send_file, flash, redirect, url_for
from flask_login import login_required, current_user
from .models import db, Video, Comment, VideoSnapshot, CommentCluster, ClusterGroup
from .utils.youtube_service import get_all_comment_threads
from .utils.summary_service import SummaryService
from .utils.sentiment_service import SentimentService
from .utils.embedding_service import EmbeddingService
from .utils.clustering import compute_clusters, cosine_similarity, calculate_optimal_clusters
import numpy as np
from pyyoutube import Api
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from io import BytesIO
import json
import os
import time
import uuid

bp = Blueprint('main', __name__, template_folder='templates')

# Validate API keys at startup
if not os.getenv('OPENAI_API_KEY') or not os.getenv('YOUTUBE_API_KEY'):
    raise ValueError("Missing required API keys")

embedding_service = EmbeddingService()
sentiment_service = SentimentService(embedding_service)
summary_service = SummaryService()
api = Api(api_key=os.getenv('YOUTUBE_API_KEY'))

def get_user_guidance():
    snapshot_count = VideoSnapshot.query.filter_by(user_id=current_user.id).count()
    if snapshot_count == 0:
        return 'first_time'
    elif snapshot_count == 1:
        return 'new_user'
    return None

@bp.route('/')
@login_required
def index():
    guidance = get_user_guidance()
    if guidance == 'first_time':
        flash('👋 Enter a YouTube video URL or ID to create for first snapshot.', 'guidance-info')
    elif guidance == 'new_user':
        flash('✅ Now create a second snapshot! It could be the same video, another video of yours, or someone else''s video entirely.', 'guidance-info')
    return render_template('index.html')

@bp.route('/process_video', methods=['POST'])
@login_required
def process_video():
    video_id = request.form.get('video_id')
    if not video_id:
        return jsonify({'error': 'Video ID is required'}), 400
    
    try:
        # Get video and latest snapshot
        video = Video.query.filter_by(video_id=video_id, user_id=current_user.id).first()
        snapshot = VideoSnapshot.query.filter_by(
            video_id=video_id,
            user_id=current_user.id
        ).order_by(VideoSnapshot.created_at.desc()).first()

        # If we have both video and snapshot, and snapshot is unprocessed, continue with processing
        if video and snapshot and snapshot.processed_comments == 0:
            return jsonify({
                'status': 'initiated',
                'video_id': video_id,
                'snapshot_id': snapshot.id,
                'total_comments': snapshot.total_comments,
                'will_be_capped': snapshot.total_comments > current_app.config['MAX_COMMENTS_TO_PROCESS']
            })

        # If we have both video and snapshot, and snapshot is processed, return success
        if video and snapshot and snapshot.processed_comments > 0:
            return jsonify({
                'status': 'already_processed',  # Changed from 'success'
                'snapshot_id': snapshot.id      # Added snapshot_id
            })

        # If this is a new video, proceed with initial processing
        try:
            video_details = api.get_video_by_id(
                video_id=video_id,
                parts=["snippet", "statistics"]
            )
            if not video_details.items:
                return jsonify({'error': 'Video not found on YouTube'}), 404

            # Get comment count from video statistics
            comment_count = int(video_details.items[0].statistics.commentCount)

            # Check if comments exceed hard limit
            if comment_count > current_app.config['MAX_COMMENTS_ALLOWED']:
                return jsonify({
                    'error': f'This video has {comment_count:,} comments. We cannot process videos with more than {current_app.config["MAX_COMMENTS_ALLOWED"]:,} comments.'
                }), 400

            # Create video record
            video = Video(
                video_id=video_id,
                title=video_details.items[0].snippet.title,
                user_id=current_user.id
            )
            db.session.add(video)
            
            # Create snapshot record
            snapshot = VideoSnapshot(
                id=str(uuid.uuid4()),
                video_id=video_id,
                user_id=current_user.id,
                total_comments=min(comment_count, current_app.config['MAX_COMMENTS_TO_PROCESS']),
                processed_comments=0
            )
            db.session.add(snapshot)
            db.session.commit()

            # Return success to start batch processing
            return jsonify({
                'status': 'initiated',
                'video_id': video_id,
                'snapshot_id': snapshot.id,
                'total_comments': comment_count,
                'will_be_capped': comment_count > current_app.config['MAX_COMMENTS_TO_PROCESS']
            })

        except Exception as e:
            return jsonify({'error': f'Failed to fetch video details: {str(e)}'}), 400

    except Exception as e:
        print(f"Process video error: {e}")
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@bp.route('/process_batch/<video_id>', methods=['POST'])
@login_required
def process_batch(video_id):
    try:
        # Get video and snapshot
        video = Video.query.filter_by(video_id=video_id, user_id=current_user.id).first()
        if not video:
            return jsonify({'error': 'Video not found'}), 404

        # Get the latest snapshot for this video
        snapshot = VideoSnapshot.query.filter_by(
            video_id=video_id,
            user_id=current_user.id
        ).order_by(VideoSnapshot.created_at.desc()).first()
        
        if not snapshot:
            return jsonify({'error': 'No snapshot found'}), 404

        # Get current progress
        processed_count = snapshot.processed_comments or 0

        # Get comments if not already fetched
        try:
            threads = get_all_comment_threads(
                api, 
                video_id, 
                print_progress=(processed_count == 0),
                max_comments=current_app.config['MAX_COMMENTS_TO_PROCESS']
            )
            if not threads:
                return jsonify({
                    'status': 'completed',
                    'processed': 0,
                    'total': 0
                })
                
            # Calculate total comments and apply cap
            total_comments = sum(len(thread.items) for thread in threads)
            capped_total = min(total_comments, current_app.config['MAX_COMMENTS_TO_PROCESS'])
            
            # If we've hit the cap, return completed status
            if processed_count >= capped_total:
                return jsonify({
                    'status': 'completed',
                    'processed': processed_count,
                    'total': capped_total,
                    'message': f'All {processed_count:,} comments have been processed.'
                })
        except Exception as e:
            return jsonify({'error': f'Failed to fetch comments: {str(e)}'}), 400

        # Collect next batch of unprocessed comments
        comments_to_process = []
        existing_comment_ids = set(c.comment_id for c in snapshot.comments)  # Changed
        batch_comment_ids = set()  # Track IDs within this batch
        
        comments_checked = 0
        remaining_to_process = min(
            capped_total - processed_count,  # Comments left until cap
            50  # Regular batch size
        )
        
        for thread in threads:
            for item in thread.items:
                comments_checked += 1
                # Skip if we've already processed enough comments
                if comments_checked > capped_total:
                    break
                # Skip comments we've already checked in previous batches
                if comments_checked <= processed_count:
                    continue
                    
                comment_id = item.snippet.topLevelComment.id
                # Only process if not in existing comments and not already in this batch
                if (comment_id not in existing_comment_ids and 
                    comment_id not in batch_comment_ids and 
                    item.snippet.topLevelComment.snippet.textDisplay.strip()):
                    
                    batch_comment_ids.add(comment_id)  # Track this ID
                    comments_to_process.append({
                        'id': comment_id,
                        'author': item.snippet.topLevelComment.snippet.authorDisplayName,
                        'text': item.snippet.topLevelComment.snippet.textDisplay
                    })
                    if len(comments_to_process) >= remaining_to_process:
                        break
                
            if len(comments_to_process) >= remaining_to_process or comments_checked >= capped_total:
                break

        if not comments_to_process:
            return jsonify({
                'status': 'completed',
                'processed': processed_count,
                'total': capped_total,
                'message': f'Processing complete with {processed_count:,} comments',
                'snapshot_id': snapshot.id  # Add this line
            })

        # Process batch
        print(f"Processing batch of {len(comments_to_process)} comments ({processed_count + 1}-{processed_count + len(comments_to_process)} of {capped_total})")
        
        texts = [c['text'] for c in comments_to_process]
        embeddings = embedding_service.process_in_batches(texts)
        
        if embeddings is None:
            return jsonify({'error': 'Failed to generate embeddings'}), 500

        # Process comments
        processed_in_batch = 0
        for comment_data, embedding in zip(comments_to_process, embeddings):
            if embedding is not None:
                sentiment_score, is_toxic = sentiment_service.analyze_comment(
                    comment_data['text'],
                    embedding=embedding
                )
                
                comment = Comment(
                    comment_id=comment_data['id'],
                    snapshot_comment_id=f"{snapshot.id}_{comment_data['id']}",  # Make unique per snapshot
                    video_id=video_id,
                    author=comment_data['author'],
                    text=comment_data['text'],
                    embedding=embedding,
                    sentiment_score=sentiment_score,
                    is_toxic=is_toxic
                )
                db.session.add(comment)
                
                # Associate comment with snapshot
                comment.snapshot_id = snapshot.id  # Changed - direct assignment
                db.session.add(comment)
                processed_in_batch += 1
        
        # Update snapshot processed count
        snapshot.processed_comments = processed_count + processed_in_batch
        db.session.commit()
        
        print(f"Successfully processed {processed_in_batch} comments in this batch")
        
        total_processed = processed_count + processed_in_batch
        
        # Check if this was the final batch
        if total_processed >= capped_total:
            message = (
                f'Processing stopped at {capped_total:,} comments (maximum limit)' 
                if total_comments > capped_total
                else f'All {total_processed:,} comments have been processed.'
            )
            return jsonify({
                'status': 'completed',
                'processed': total_processed,
                'total': capped_total,
                'message': message,
                'snapshot_id': snapshot.id  # Include snapshot ID in response
            })
        
        return jsonify({
            'status': 'in_progress',
            'processed': total_processed,
            'total': capped_total,
            'snapshot_id': snapshot.id  # Include snapshot ID in response
        })

    except Exception as e:
        print(f"Batch processing error: {e}")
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

# @bp.route('/get_clusters', methods=['POST'])
# @login_required
# def get_clusters():
#     video_id = request.form.get('video_id')
#     snapshot_id = request.form.get('snapshot_id')  # Get snapshot ID from request
#     print(f"get_clusters called with video_id: {video_id}, snapshot_id: {snapshot_id}")
    
#     if not video_id or not snapshot_id:
#         return jsonify({'error': 'Video ID and Snapshot ID are required'}), 400
    
#     try:
#         # Get the latest snapshot for this video
#         snapshot = VideoSnapshot.query.filter_by(
#             id=snapshot_id,
#             video_id=video_id,
#             user_id=current_user.id
#         ).first()
#         print(f"Found snapshot with {len(snapshot.comments)} comments")  # Debug
        
#         if not snapshot:
#             return jsonify({'error': 'No snapshot found'}), 404

#         # Check for existing clusters
#         existing_clusters = CommentCluster.query.filter_by(snapshot_id=snapshot.id).order_by(CommentCluster.size.desc()).all()
#         print(f"Found {len(existing_clusters)} existing clusters")  # Debug
        
#         if existing_clusters:
#             print("Using existing clusters")  # Debug
#             clusters_list = [
#                 {
#                     'cluster': idx,
#                     'size': cluster.size,
#                     'comments': [
#                         {
#                             'text': comment.text,
#                             'sentiment': comment.sentiment_score
#                         } 
#                         for comment in snapshot.comments
#                         if comment.comment_id in cluster.comment_ids
#                     ],
#                     'summary': cluster.summary,
#                     'description': cluster.description
#                 }
#                 for idx, cluster in enumerate(existing_clusters)
#             ]
            
#             # Get existing groups
#             existing_groups = ClusterGroup.query.filter_by(snapshot_id=snapshot.id).all()
#             groups_data = [{
#                 'parent_theme': group.parent_theme,
#                 'theme_description': group.theme_description,
#                 'cluster_indices': [
#                     idx for idx, cluster in enumerate(existing_clusters)
#                     if cluster.id in group.cluster_ids
#                 ]
#             } for group in existing_groups]
            
#             #LANCE
#             print("Retrieved stored relationships:")
#             for group in groups_data:
#                 print(f"Parent theme: {group['parent_theme']}")
#                 print(f"Clusters: {[existing_clusters[idx].summary for idx in group['cluster_indices']]}")
            
#             return jsonify({
#                 'clusters': clusters_list,
#                 'cluster_count': len(existing_clusters),
#                 'total_comments': snapshot.processed_comments,
#                 'snapshot_id': snapshot.id,
#                 'snapshot_created': snapshot.created_at.strftime('%B %d, %Y at %I:%M %p'),
#                 'groups': groups_data  # Add groups to response
#             })

#         # Clear existing clusters for this snapshot
#         CommentCluster.query.filter_by(snapshot_id=snapshot.id).delete()
#         db.session.commit()

#         # Get comments from the snapshot
#         print("Starting new cluster generation")  # Debug
#         comments = snapshot.comments
#         print(f"Processing {len(comments)} comments")  # Debug
#         if not comments:
#             return jsonify({'error': 'No comments found'}), 404
            
#         all_comments = [c.text for c in comments]
#         embeddings = [c.embedding for c in comments if c.embedding is not None]
#         print(f"Got {len(embeddings)} valid embeddings")  # Debug
        
#         if not embeddings:
#             return jsonify({'error': 'No valid embeddings found'}), 400

#         n_clusters = calculate_optimal_clusters(len(comments))
#         print(f"Calculated {n_clusters} optimal clusters")  # Debug
#         embeddings_array = np.array(embeddings)
#         print("Starting clustering computation")  # Debug
#         groups, _ = compute_clusters(embeddings_array, all_comments, n_clusters)
#         print(f"Created {len(groups)} groups")  # Debug
        
#         print("Preparing cluster data")  # Debug
#         cluster_data = {
#             cluster: {
#                 'comments': comments,
#                 'size': len(comments)
#             }
#             for cluster, comments in groups.items()
#         }
        
#         print("Starting summary generation")  # Debug
#         summaries = summary_service.summarize_clusters(cluster_data)
#         print("Completed summary generation")  # Debu
        
#         # Store clusters in database
#         stored_clusters = []
#         for cluster_num, comments in groups.items():
#             # Get comment IDs for this cluster
#             cluster_comment_ids = [
#                 c.comment_id for c in snapshot.comments
#                 if c.text in comments
#             ]
            
#             cluster = CommentCluster(
#                 id=str(uuid.uuid4()),
#                 snapshot_id=snapshot.id,
#                 summary=summaries.get(cluster_num, {}).get('summary', "Miscellaneous Comments"),
#                 description=summaries.get(cluster_num, {}).get('description', ""),
#                 size=len(comments),
#                 comment_ids=cluster_comment_ids
#             )
#             db.session.add(cluster)
#             stored_clusters.append(cluster)
        
#         db.session.commit()
        
#         # Build response using stored clusters
#         clusters_list = [
#             {
#                 'cluster': idx,
#                 'size': cluster.size,
#                 'comments': [
#                     {
#                         'text': comment,
#                         'sentiment': Comment.query.filter_by(video_id=video_id, text=comment).first().sentiment_score
#                     } 
#                     for comment in groups[idx]
#                 ],
#                 'summary': cluster.summary,
#                 'description': cluster.description,
#                 'id': cluster.id  # Add this to track the original ID
#             }
#             for idx, cluster in enumerate(stored_clusters)
#         ]
        
#         # Sort clusters by size
#         clusters_list.sort(key=lambda x: x['size'], reverse=True)
        
#         # After creating clusters_list, analyze and store relationships
#         relationships = summary_service.identify_cluster_relationships(clusters_list)
        
#         # LANCE
#         if relationships and relationships.get('groups'):
#             print("Creating new relationships:")
#             for group in relationships['groups']:
#                 print(f"Parent theme: {group['parent_theme']}")
#                 print(f"Clusters: {[clusters_list[idx]['summary'] for idx in group['cluster_indices']]}")
                
                
#                 # Use the IDs from the sorted clusters_list
#                 cluster_ids = [
#                     clusters_list[idx]['id']  # Use the stored ID from sorted list
#                     for idx in group['cluster_indices']
#                 ]
                
#                 cluster_group = ClusterGroup(
#                     id=str(uuid.uuid4()),
#                     snapshot_id=snapshot.id,
#                     parent_theme=group['parent_theme'],
#                     theme_description=group['theme_description'],
#                     cluster_ids=cluster_ids
#                 )
#                 db.session.add(cluster_group)
                
#                 # Add debug print for stored IDs
#                 print(f"Storing cluster IDs: {cluster_ids}")
#                 print(f"For summaries: {[clusters_list[idx]['summary'] for idx in group['cluster_indices']]}")
#             db.session.commit()
        
#         return jsonify({
#             'clusters': clusters_list,
#             'cluster_count': n_clusters,
#             'total_comments': snapshot.processed_comments,
#             'snapshot_id': snapshot.id,
#             'snapshot_created': snapshot.created_at.strftime('%B %d, %Y at %I:%M %p'),
#             'groups': relationships.get('groups', [])
#         })
        
#     except Exception as e:
#         print(f"Clustering error: {e}")
#         db.session.rollback()
#         return jsonify({'error': str(e)}), 500

@bp.route('/initialize_clustering', methods=['POST'])
@login_required
def initialize_clustering():
    video_id = request.form.get('video_id')
    snapshot_id = request.form.get('snapshot_id')
    print(f"Initializing clustering for video_id: {video_id}, snapshot_id: {snapshot_id}")
    
    if not video_id or not snapshot_id:
        return jsonify({'error': 'Video ID and Snapshot ID are required'}), 400
    
    try:
        # Get the snapshot
        snapshot = VideoSnapshot.query.filter_by(
            id=snapshot_id,
            video_id=video_id,
            user_id=current_user.id
        ).first()
        
        if not snapshot:
            return jsonify({'error': 'No snapshot found'}), 404

        # Check for existing clusters
        existing_clusters = CommentCluster.query.filter_by(snapshot_id=snapshot.id).order_by(CommentCluster.size.desc()).all()
        
        if existing_clusters:
            print("Using existing clusters")
            clusters_list = [
                {
                    'cluster': idx,
                    'size': cluster.size,
                    'comments': [
                        {
                            'text': comment.text,
                            'sentiment': comment.sentiment_score
                        } 
                        for comment in snapshot.comments
                        if comment.comment_id in cluster.comment_ids
                    ],
                    'summary': cluster.summary,
                    'description': cluster.description
                }
                for idx, cluster in enumerate(existing_clusters)
            ]
            
            # Get existing groups
            existing_groups = ClusterGroup.query.filter_by(snapshot_id=snapshot.id).all()
            groups_data = [{
                'parent_theme': group.parent_theme,
                'theme_description': group.theme_description,
                'cluster_indices': [
                    idx for idx, cluster in enumerate(existing_clusters)
                    if cluster.id in group.cluster_ids
                ]
            } for group in existing_groups]
            
            return jsonify({
                'status': 'completed',
                'clusters': clusters_list,
                'groups': groups_data,
                'total_comments': snapshot.processed_comments,
                'snapshot_created': snapshot.created_at.strftime('%B %d, %Y at %I:%M %p'),
                'snapshot_id': snapshot.id
            })

        # Clear any existing clusters
        CommentCluster.query.filter_by(snapshot_id=snapshot.id).delete()
        db.session.commit()

        # Do initial clustering
        comments = snapshot.comments
        all_comments = [c.text for c in comments]
        embeddings = [c.embedding for c in comments if c.embedding is not None]
        
        if not embeddings:
            return jsonify({'error': 'No valid embeddings found'}), 400

        n_clusters = calculate_optimal_clusters(len(comments))  # Calculate optimal number
        embeddings_array = np.array(embeddings)
        groups, _ = compute_clusters(embeddings_array, all_comments, n_clusters)

        # Store basic cluster info without summaries
        stored_clusters = []
        for cluster_num, comments in groups.items():
            cluster_comment_ids = [
                c.comment_id for c in snapshot.comments
                if c.text in comments
            ]
            
            cluster = CommentCluster(
                id=str(uuid.uuid4()),
                snapshot_id=snapshot.id,
                summary="Pending Summary",
                description="Pending Description",
                size=len(comments),
                comment_ids=cluster_comment_ids
            )
            db.session.add(cluster)
            stored_clusters.append(cluster)
        
        db.session.commit()

        return jsonify({
            'status': 'initialized',
            'has_existing_clusters': False,
            'cluster_count': len(stored_clusters),
            'cluster_ids': [c.id for c in stored_clusters],
            'n_clusters': n_clusters  # Add this
        })

    except Exception as e:
        print(f"Clustering initialization error: {e}")
        db.session.rollback()
        return jsonify({'error': str(e)}), 500
    
@bp.route('/process_cluster_summaries', methods=['POST'])
@login_required
def process_cluster_summaries():
    snapshot_id = request.form.get('snapshot_id')
    cluster_ids = request.form.getlist('cluster_ids[]')  # Get batch of cluster IDs to process
    
    if not snapshot_id or not cluster_ids:
        return jsonify({'error': 'Missing required parameters'}), 400
        
    try:
        # Get clusters to process
        clusters_to_process = CommentCluster.query.filter(
            CommentCluster.id.in_(cluster_ids),
            CommentCluster.snapshot_id == snapshot_id
        ).all()
        
        # Prepare data for summary generation
        cluster_data = {}
        for idx, cluster in enumerate(clusters_to_process):
            comments = [
                c.text for c in Comment.query.filter_by(snapshot_id=snapshot_id)
                if c.comment_id in cluster.comment_ids
            ]
            cluster_data[idx] = {
                'comments': comments,
                'size': len(comments)
            }
        
        # Generate summaries
        summaries = summary_service.summarize_clusters(cluster_data)
        
        # Update clusters with summaries
        for idx, cluster in enumerate(clusters_to_process):
            cluster.summary = summaries.get(idx, {}).get('summary', "Miscellaneous Comments")
            cluster.description = summaries.get(idx, {}).get('description', "")
            
        db.session.commit()
        
        return jsonify({
            'status': 'success',
            'processed_count': len(clusters_to_process)
        })
        
    except Exception as e:
        print(f"Summary processing error: {e}")
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@bp.route('/finalize_clustering', methods=['POST'])
@login_required
def finalize_clustering():
    snapshot_id = request.form.get('snapshot_id')
    
    if not snapshot_id:
        return jsonify({'error': 'Snapshot ID is required'}), 400
        
    try:
        # Get the snapshot for total_comments
        snapshot = VideoSnapshot.query.get(snapshot_id)
        if not snapshot:
            return jsonify({'error': 'Snapshot not found'}), 404

        # Get all processed clusters
        clusters = CommentCluster.query.filter_by(
            snapshot_id=snapshot_id
        ).order_by(CommentCluster.size.desc()).all()
        
        # Prepare data for relationship analysis
        clusters_list = [
            {
                'cluster': idx,
                'size': cluster.size,
                'summary': cluster.summary,
                'description': cluster.description,
                'id': cluster.id,
                'comments': [
                    {
                        'text': comment.text,
                        'sentiment': comment.sentiment_score
                    }
                    for comment in Comment.query.filter_by(snapshot_id=snapshot_id)
                    if comment.comment_id in cluster.comment_ids
                ]
            }
            for idx, cluster in enumerate(clusters)
        ]
        
        # Generate relationships
        relationships = summary_service.identify_cluster_relationships(clusters_list)
        
        # Initialize empty groups list
        groups_data = []
        
        if relationships and relationships.get('groups'):
            # Store relationships
            for group in relationships['groups']:
                cluster_ids = [
                    clusters_list[idx]['id']
                    for idx in group['cluster_indices']
                ]
                
                cluster_group = ClusterGroup(
                    id=str(uuid.uuid4()),
                    snapshot_id=snapshot_id,
                    parent_theme=group['parent_theme'],
                    theme_description=group['theme_description'],
                    cluster_ids=cluster_ids
                )
                db.session.add(cluster_group)
            
            db.session.commit()
            groups_data = relationships.get('groups', [])
        
        # Return complete data
        return jsonify({
            'status': 'completed',
            'clusters': clusters_list,
            'groups': groups_data,  # Use our initialized empty list if no relationships
            'total_comments': snapshot.processed_comments,
            'snapshot_created': snapshot.created_at.strftime('%B %d, %Y at %I:%M %p'),
            'snapshot_id': snapshot_id,
            'cluster_count': len(clusters_list)  # Add this
        })
        
    except Exception as e:
        print(f"Clustering finalization error: {e}")
        db.session.rollback()
        return jsonify({'error': str(e)}), 500

@bp.route('/analyze_cluster_relationships', methods=['POST'])
@login_required
def analyze_cluster_relationships():
    try:
        # Get clusters data from request
        clusters = request.json.get('clusters')
        
        if not clusters:
            return jsonify({'error': 'No clusters provided'}), 400
            
        # Filter out small clusters before analysis
        MIN_CLUSTER_SIZE = 6
        significant_clusters = [
            cluster for cluster in clusters 
            if cluster['size'] >= MIN_CLUSTER_SIZE
        ]
        
        if len(significant_clusters) < 2:
            # Not enough significant clusters to form relationships
            return jsonify({'groups': []})
            
        # Get relationships using SummaryService
        relationships = summary_service.identify_cluster_relationships(significant_clusters)
        
        if relationships is None:
            return jsonify({'groups': []})
            
        return jsonify(relationships)
        
    except Exception as e:
        print(f"Error analyzing cluster relationships: {e}")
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
    
@bp.route('/generate_pdf/<video_id>')
@login_required
def generate_pdf(video_id):
    try:
        # Get video and verify ownership
        video = Video.query.filter_by(video_id=video_id, user_id=current_user.id).first()
        if not video:
            return jsonify({'error': 'Video not found'}), 404

        # Create PDF buffer
        buffer = BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=letter, topMargin=30)
        styles = getSampleStyleSheet()
        elements = []

        # Header with website link
        header_style = ParagraphStyle(
            'Header',
            parent=styles['Normal'],
            fontSize=10,
            textColor=colors.gray,
            alignment=1  # Center alignment
        )
        elements.append(Paragraph("Generated by YouTube Comments Pro - youtubecommentspro.com", header_style))
        elements.append(Spacer(1, 20))

        # Title
        title_style = ParagraphStyle(
            'CustomTitle',
            parent=styles['Heading1'],
            fontSize=24,
            spaceAfter=30
        )
        elements.append(Paragraph("YouTube Comment Analysis Report", title_style))
        elements.append(Paragraph(f"Video: {video.title}", styles['Heading2']))
        elements.append(Spacer(1, 20))

        # Sentiment Analysis section
        comments = Comment.query.filter_by(video_id=video_id).all()
        total = len(comments)
        if total == 0:
            return jsonify({'error': 'No comments found'}), 404

        elements.append(Paragraph("Sentiment Analysis", styles['Heading2']))
        
        positive = len([c for c in comments if c.sentiment_category == 'positive'])
        negative = len([c for c in comments if c.sentiment_category == 'negative'])
        neutral = len([c for c in comments if c.sentiment_category == 'neutral'])
        toxic = len([c for c in comments if c.is_toxic])

        sentiment_data = [
            ['Category', 'Count', 'Percentage'],
            ['Positive', positive, f"{round((positive/total)*100)}%"],
            ['Neutral', neutral, f"{round((neutral/total)*100)}%"],
            ['Negative', negative, f"{round((negative/total)*100)}%"],
            ['Toxic', toxic, f"{round((toxic/total)*100)}%"],
        ]

        sentiment_table = Table(sentiment_data)
        sentiment_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.grey),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 14),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
            ('BACKGROUND', (0, 1), (-1, -1), colors.beige),
            ('TEXTCOLOR', (0, 1), (-1, -1), colors.black),
            ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
            ('FONTSIZE', (0, 1), (-1, -1), 12),
            ('GRID', (0, 0), (-1, -1), 1, colors.black)
        ]))
        elements.append(sentiment_table)
        elements.append(Spacer(1, 30))

        # Clusters
        elements.append(Paragraph("Comment Themes", styles['Heading2']))
        
        embeddings = [c.embedding for c in comments if c.embedding is not None]
        if embeddings:
            n_clusters = calculate_optimal_clusters(len(comments))
            groups, _ = compute_clusters(np.array(embeddings), [c.text for c in comments], n_clusters)
            
            # Create list of clusters with their sizes
            clusters_data = []
            for cluster_id, texts in groups.items():
                if len(texts) > 5:  # Only include clusters with more than 5 comments
                    cluster_comments = [c for c in Comment.query.filter_by(video_id=video_id).all() 
                                     if c.text in texts]
                    # Only include non-neutral comments
                    sentiment_comments = [c for c in cluster_comments 
                                       if c.sentiment_score >= 0.1 or c.sentiment_score <= -0.1]
                    
                    if sentiment_comments:  # Only include clusters with non-neutral comments
                        clusters_data.append({
                            'summary': summary_service.create_summary(texts, len(texts)),
                            'size': len(texts),
                            'comments': sorted(
                                sentiment_comments,
                                key=lambda x: (x.sentiment_score >= 0.1, x.sentiment_score)  # Negative first, then positive
                            )
                        })

            # Sort clusters by size
            clusters_data.sort(key=lambda x: x['size'], reverse=True)
            
            # Add clusters to PDF
            for cluster in clusters_data:
                elements.append(Paragraph(f"Theme: {cluster['summary']}", styles['Heading3']))
                elements.append(Paragraph(f"Size: {cluster['size']} comments", styles['Normal']))
                elements.append(Spacer(1, 10))
                
                # Add comments
                for comment in cluster['comments']:
                    sentiment_color = colors.green if comment.sentiment_score >= 0.1 else colors.red
                    comment_style = ParagraphStyle(
                        'Comment',
                        parent=styles['Normal'],
                        textColor=sentiment_color,
                        leftIndent=20,
                        spaceBefore=5,
                        spaceAfter=5
                    )
                    elements.append(Paragraph(comment.text, comment_style))
                elements.append(Spacer(1, 20))

        # Build PDF
        doc.build(elements)
        buffer.seek(0)
        
        return send_file(
            buffer,
            download_name=f'youtube_comments_{video_id}.pdf',
            mimetype='application/pdf'
        )

    except Exception as e:
        print(f"PDF generation error: {e}")
        return jsonify({'error': 'Failed to generate PDF'}), 500
    
@bp.route('/create_new_snapshot', methods=['POST'])
@login_required
def create_new_snapshot():
    video_id = request.form.get('video_id')
    if not video_id:
        return jsonify({'error': 'Video ID is required'}), 400
    
    try:
        # Create new snapshot
        snapshot = VideoSnapshot(
            id=str(uuid.uuid4()),
            video_id=video_id,
            user_id=current_user.id,
            total_comments=0,
            processed_comments=0
        )
        db.session.add(snapshot)
        db.session.commit()

        return jsonify({
            'status': 'success',
            'snapshot_id': snapshot.id
        })

    except Exception as e:
        print(f"Error creating new snapshot: {e}")
        db.session.rollback()
        return jsonify({'error': str(e)}), 500
    
@bp.route('/snapshots')
@login_required
def snapshots():
    guidance = get_user_guidance()
    if guidance == 'first_time':
        flash('After creating your first snapshot, return here to view, compare, share, and archive your analyses. 👍', 'guidance-info')
    elif guidance == 'new_user':
        flash('✅ Once you have a second snapshot, use the checkboxes to select any two snapshots for quick side-by-side comparisons.', 'guidance-info')
    try:
        # Get all videos for the user with their snapshots
        videos = Video.query.filter_by(user_id=current_user.id)\
            .order_by(Video.created_at.desc())\
            .all()
        
        video_data = []
        for video in videos:
            # Get unarchived snapshots
            snapshots = VideoSnapshot.query.filter(
                VideoSnapshot.video_id == video.video_id,
                VideoSnapshot.user_id == current_user.id,
                VideoSnapshot.is_archived == False
            ).order_by(VideoSnapshot.created_at.desc()).all()
            
            # Only process videos with active snapshots
            if snapshots:
                # Get stats for each snapshot
                snapshot_data = []
                for snapshot in snapshots:
                    # Get comment stats
                    comments = Comment.query.filter_by(snapshot_id=snapshot.id).all()
                    
                    # Calculate sentiment breakdown
                    total_comments = len(comments)
                    positive = sum(1 for c in comments if c.sentiment_category == 'positive')
                    negative = sum(1 for c in comments if c.sentiment_category == 'negative')
                    neutral = sum(1 for c in comments if c.sentiment_category == 'neutral')
                    
                    # Get cluster count
                    clusters = CommentCluster.query.filter_by(snapshot_id=snapshot.id).count()
                    
                    snapshot_data.append({
                        'id': snapshot.id,
                        'created_at': snapshot.created_at,
                        'total_comments': total_comments,
                        'sentiment': {
                            'positive': positive,
                            'negative': negative,
                            'neutral': neutral
                        },
                        'cluster_count': clusters
                    })
                
                video_data.append({
                    'id': video.video_id,
                    'title': video.title,
                    'snapshot_count': len(snapshots),
                    'last_analysis': snapshots[0].created_at,  # Will always have a value due to if snapshots check
                    'snapshots': snapshot_data
                })
        
        return render_template('snapshots.html', videos=video_data)
        
    except Exception as e:
        print(f"Error loading snapshots: {e}")
        flash('Error loading snapshot history', 'danger')
        return redirect(url_for('main.index'))
    
@bp.route('/compare_snapshots')
@login_required
def compare_snapshots():
    try:
        # Get snapshot IDs from query parameters
        snapshot1_id = request.args.get('id1')
        snapshot2_id = request.args.get('id2')
        
        if not snapshot1_id or not snapshot2_id:
            flash('Two snapshots are required for comparison', 'error')
            return redirect(url_for('main.snapshots'))
            
        # Get snapshots and verify ownership
        snapshot1 = VideoSnapshot.query.filter_by(
            id=snapshot1_id,
            user_id=current_user.id
        ).first()
        
        snapshot2 = VideoSnapshot.query.filter_by(
            id=snapshot2_id,
            user_id=current_user.id
        ).first()
        
        if not snapshot1 or not snapshot2:
            flash('Invalid snapshot selection', 'error')
            return redirect(url_for('main.snapshots'))
            
        # Get videos
        video1 = Video.query.get(snapshot1.video_id)
        video2 = Video.query.get(snapshot2.video_id)
        
        # Get comments and clusters for each snapshot
        snapshot1_clusters = CommentCluster.query.filter_by(snapshot_id=snapshot1.id)\
            .filter(CommentCluster.size > 5)\
            .order_by(CommentCluster.size.desc())\
            .all()
            
        snapshot2_clusters = CommentCluster.query.filter_by(snapshot_id=snapshot2.id)\
            .filter(CommentCluster.size > 5)\
            .order_by(CommentCluster.size.desc())\
            .all()
        
        snapshot1_data = {
            'snapshot': snapshot1,
            'video': video1,
            'comments': Comment.query.filter_by(snapshot_id=snapshot1.id).all(),
            'clusters': snapshot1_clusters
        }
        
        snapshot2_data = {
            'snapshot': snapshot2,
            'video': video2,
            'comments': Comment.query.filter_by(snapshot_id=snapshot2.id).all(),
            'clusters': snapshot2_clusters
        }
        
        return render_template('compare.html', 
                             snapshot1=snapshot1_data,
                             snapshot2=snapshot2_data)
                             
    except Exception as e:
        print(f"Comparison error: {e}")
        flash('Error loading comparison', 'error')
        return redirect(url_for('main.snapshots'))

@bp.route('/share/<share_id>')
def public_snapshot(share_id):
    try:
        # Get snapshot using the share ID
        snapshot = VideoSnapshot.query.filter_by(id=share_id).first()
        if not snapshot:
            flash('Snapshot not found', 'error')
            return redirect(url_for('main.index'))
            
        # Get related data
        video = Video.query.get(snapshot.video_id)
        comments = Comment.query.filter_by(snapshot_id=snapshot.id).all()
        clusters = CommentCluster.query.filter_by(snapshot_id=snapshot.id)\
            .filter(CommentCluster.size > 5)\
            .order_by(CommentCluster.size.desc())\
            .all()
            
        snapshot_data = {
            'snapshot': snapshot,
            'video': video,
            'comments': comments,
            'clusters': clusters
        }
        
        return render_template('public_snapshot.html', snapshot=snapshot_data)
        
    except Exception as e:
        print(f"Error loading shared snapshot: {e}")
        return "Snapshot not found", 404
    
@bp.route('/archive_snapshot/<snapshot_id>', methods=['POST'])
@login_required
def archive_snapshot(snapshot_id):
    try:
        snapshot = VideoSnapshot.query.filter_by(
            id=snapshot_id,
            user_id=current_user.id
        ).first()
        
        if not snapshot:
            return jsonify({'error': 'Snapshot not found'}), 404
            
        snapshot.is_archived = True
        db.session.commit()
        
        # Check if this was the last active snapshot for the video
        active_snapshots = VideoSnapshot.query.filter_by(
            video_id=snapshot.video_id,
            user_id=current_user.id,
            is_archived=False
        ).count()
        
        return jsonify({
            'success': True,
            'video_id': snapshot.video_id,
            'has_active_snapshots': active_snapshots > 0
        })
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500