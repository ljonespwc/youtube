from flask import Blueprint, render_template, request, jsonify, Response, current_app, send_file, flash, redirect, url_for
from flask_login import login_required, current_user
from .models import db, Video, Comment, VideoSnapshot, CommentReply, ReplyStatus
from .utils.youtube_service import get_all_comment_threads
from .utils.transcript_service import TranscriptService
from .utils.sentiment_service import SentimentService
from .utils.embedding_service import EmbeddingService
from .utils.clustering import cosine_similarity
from pyyoutube import Api
import os
import uuid
from datetime import datetime, timezone

bp = Blueprint('main', __name__, template_folder='templates')

# Validate API keys at startup
if not os.getenv('OPENAI_API_KEY') or not os.getenv('YOUTUBE_API_KEY'):
    raise ValueError("Missing required API keys")

embedding_service = EmbeddingService()
transcript_service = TranscriptService()
sentiment_service = SentimentService(embedding_service)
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
        flash('👋 Enter a YouTube video URL or ID to begin.', 'guidance-info')
    elif guidance == 'new_user':
        flash('✅ Click "LOAD COMMENTS" to check for any new comments.', 'guidance-info')
    return render_template('index.html')

@bp.route('/privacy')
def privacy():
    return render_template('legal/privacy.html', now=datetime.utcnow())

@bp.route('/terms')
def terms():
    return render_template('legal/terms.html', now=datetime.utcnow())

@bp.route('/process_video', methods=['POST'])
@login_required
def process_video():
    video_id = request.form.get('video_id')
    snapshot_id = request.form.get('snapshot_id')
    print(f"Process video request for video_id: {video_id}, snapshot_id: {snapshot_id}")
    
    if not video_id:
        return jsonify({'error': 'Video ID is required'}), 400
    
    try:
        # Get video and latest snapshot
        video = Video.query.filter_by(video_id=video_id, user_id=current_user.id).first()
        snapshot = VideoSnapshot.query.filter_by(
            video_id=video_id,
            user_id=current_user.id
        ).order_by(VideoSnapshot.created_at.desc()).first()

        # If we have a processed snapshot, check for new comments
        if video and snapshot and snapshot.processed_comments > 0:
            # Get latest comment timestamp and make it timezone-aware
            latest_comment = Comment.query.filter_by(
                snapshot_id=snapshot.id
            ).order_by(Comment.created_at.desc()).first()

            latest_timestamp = None
            if latest_comment and latest_comment.created_at:
                latest_timestamp = latest_comment.created_at.replace(tzinfo=timezone.utc)

            # Get new comments from YouTube
            new_comments = get_all_comment_threads(
                api, 
                video_id,
                published_after=latest_timestamp,
                max_comments=current_app.config['MAX_COMMENTS_TO_PROCESS']
            )

            if not new_comments:
                return jsonify({
                    'status': 'already_processed',
                    'snapshot_id': snapshot.id,
                    'message': 'No new comments found'
                })

            # Add new comments to database and process sentiment
            total_new_comments = 0
            processed_count = 0
            total_to_process = sum(len(thread.items) for thread in new_comments)

            for thread in new_comments:
                for item in thread.items:
                    # Create comment text and get embedding
                    comment_text = item.snippet.topLevelComment.snippet.textDisplay
                    embedding = embedding_service.create_embedding(comment_text)
                    
                    if embedding:
                        # Get sentiment score
                        sentiment_score, is_toxic = sentiment_service.analyze_comment(
                            comment_text,
                            embedding=embedding
                        )
                        
                        comment = Comment(
                            comment_id=item.snippet.topLevelComment.id,
                            snapshot_comment_id=f"{snapshot.id}_{item.snippet.topLevelComment.id}",
                            video_id=video_id,
                            snapshot_id=snapshot.id,
                            author=item.snippet.topLevelComment.snippet.authorDisplayName,
                            text=comment_text,
                            embedding=embedding,
                            sentiment_score=sentiment_score,
                            is_toxic=is_toxic,
                            analyzed_for_replies=False
                        )
                        db.session.add(comment)
                        total_new_comments += 1
                    
                    processed_count += 1
                    if processed_count % 10 == 0:  # Update progress every 10 comments
                        db.session.commit()  # Commit batch
                        
            # Final update
            snapshot.total_comments += total_new_comments
            snapshot.processed_comments += total_new_comments
            db.session.commit()

            return jsonify({
                'status': 'comments_added',
                'video_id': video_id,
                'snapshot_id': snapshot.id,
                'total_new_comments': total_new_comments,
                'total_processed': processed_count,
                'total_to_process': total_to_process,
                'message': f'Added and processed {total_new_comments} new comments. Click "Generate More Replies" to analyze them.'
            })

        # If we have both video and snapshot, and snapshot is unprocessed, continue with processing
        if video and snapshot and snapshot.processed_comments == 0:
            # Get current comment count
            video_details = api.get_video_by_id(
                video_id=video_id,
                parts=["statistics"]
            )
            comment_count = int(video_details.items[0].statistics.commentCount)
            
            # Update snapshot's total_comments if needed
            if snapshot.total_comments == 0:
                snapshot.total_comments = min(comment_count, current_app.config['MAX_COMMENTS_TO_PROCESS'])
                db.session.commit()

            return jsonify({
                'status': 'initiated',
                'video_id': video_id,
                'snapshot_id': snapshot.id,
                'total_comments': snapshot.total_comments,
                'will_be_capped': comment_count > current_app.config['MAX_COMMENTS_TO_PROCESS']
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
            max_allowed = current_app.config.get('MAX_COMMENTS_ALLOWED')
            max_process = current_app.config.get('MAX_COMMENTS_TO_PROCESS')

            # Check if comments exceed absolute limit BEFORE creating records
            if comment_count > max_allowed:
                return jsonify({
                    'error': f'This video has {comment_count:,} total comments (including replies). We cannot process videos with more than {max_allowed:,} comments.'
                }), 400
                
            # Check if the video already exists in the database
            existing_video = Video.query.get(video_id)
            
            if existing_video:
                # If video exists but belongs to another user, we need to handle this
                if existing_video.user_id != current_user.id:
                    # Option 1: Associate video with current user (allowing multiple users to analyze same videos)
                    existing_video.user_id = current_user.id
                    db.session.commit()
                
                # Option 2: Create a new snapshot for the existing video
                snapshot = VideoSnapshot(
                    id=str(uuid.uuid4()),
                    video_id=video_id,
                    user_id=current_user.id,
                    total_comments=min(comment_count, max_process),
                    processed_comments=0
                )
                db.session.add(snapshot)
                db.session.commit()
                
                return jsonify({
                    'status': 'initiated',
                    'video_id': video_id,
                    'snapshot_id': snapshot.id,
                    'total_comments': comment_count,
                    'will_be_capped': comment_count > max_process,
                    'max_comments': max_process,
                    'has_transcript': existing_video.transcript is not None
                })

            # Get transcript and analyze before creating video record
            transcript_service = TranscriptService()
            transcript_data = transcript_service.get_reply_context(video_id)

            # Create video with transcript data if available
            video = Video(
                video_id=video_id,
                title=video_details.items[0].snippet.title,
                user_id=current_user.id,
                transcript=transcript_data.get('transcript') if transcript_data['status'] == 'success' else None,
                key_points=transcript_data.get('key_points') if transcript_data['status'] == 'success' else None
            )
            db.session.add(video)
            
            snapshot = VideoSnapshot(
                id=str(uuid.uuid4()),
                video_id=video_id,
                user_id=current_user.id,
                total_comments=min(comment_count, max_process),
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
                'will_be_capped': comment_count > max_process,
                'max_comments': max_process,
                'has_transcript': transcript_data['status'] == 'success'  # Add this to inform frontend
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
                        'text': item.snippet.topLevelComment.snippet.textDisplay,
                        'like_count': item.snippet.topLevelComment.snippet.likeCount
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
                
                # Get the like count from comment data
                like_count = comment_data.get('like_count', 0)
                
                comment = Comment(
                    comment_id=comment_data['id'],
                    snapshot_comment_id=f"{snapshot.id}_{comment_data['id']}",  # Make unique per snapshot
                    video_id=video_id,
                    author=comment_data['author'],
                    text=comment_data['text'],
                    embedding=embedding,
                    sentiment_score=sentiment_score,
                    is_toxic=is_toxic,
                    like_count=like_count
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
        snapshot_id = request.args.get('snapshot_id')
        
        video = Video.query.filter_by(video_id=video_id, user_id=current_user.id).first()
        if not video:
            return jsonify({'error': 'Video not found or unauthorized'}), 404
            
        # Get comments for specific snapshot
        comments = Comment.query.filter_by(snapshot_id=snapshot_id).all()
        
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
    
@bp.route('/create_new_snapshot', methods=['POST'])
@login_required
def create_new_snapshot():
    video_id = request.form.get('video_id')
    if not video_id:
        return jsonify({'error': 'Video ID is required'}), 400
    
    try:
        if not current_user.is_admin:
            if current_user.snapshots_created >= current_user.max_snapshots:
                return jsonify({
                    'error': 'Snapshot limit reached. Please contact support for more snapshots.'
                }), 403
            current_user.snapshots_created += 1
            db.session.commit()

        # Get video details to set initial total_comments
        video_details = api.get_video_by_id(
            video_id=video_id,
            parts=["statistics"]
        )
        comment_count = int(video_details.items[0].statistics.commentCount)
        
        # Create new snapshot
        snapshot = VideoSnapshot(
            id=str(uuid.uuid4()),
            video_id=video_id,
            user_id=current_user.id,
            total_comments=min(comment_count, current_app.config['MAX_COMMENTS_TO_PROCESS']),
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
    try:
        # Get all videos for the user with their snapshots
        videos = Video.query.filter_by(user_id=current_user.id)\
            .order_by(Video.created_at.desc())\
            .all()
        
        video_data = []
        for video in videos:
            # Get unarchived snapshots
            snapshots = VideoSnapshot.query.filter_by(
                video_id=video.video_id,
                user_id=current_user.id
            ).order_by(VideoSnapshot.created_at.desc()).all()
            
            # Only process videos with active snapshots
            if snapshots:
                # Get stats for each snapshot
                snapshot_data = []
                total_posted_replies = 0  # Track total posted replies across all snapshots
                
                for snapshot in snapshots:
                    # Get comment stats
                    comments = Comment.query.filter_by(snapshot_id=snapshot.id).all()
                    
                    # Calculate sentiment breakdown
                    total_comments = len(comments)
                    positive = sum(1 for c in comments if c.sentiment_category == 'positive')
                    negative = sum(1 for c in comments if c.sentiment_category == 'negative')
                    neutral = sum(1 for c in comments if c.sentiment_category == 'neutral')
                    
                    # Count posted replies
                    posted_replies = CommentReply.query.join(Comment, CommentReply.snapshot_comment_id == Comment.snapshot_comment_id)\
                        .filter(Comment.snapshot_id == snapshot.id)\
                        .filter(CommentReply.status == ReplyStatus.POSTED)\
                        .count()
                    
                    total_posted_replies += posted_replies
                    
                    snapshot_data.append({
                        'id': snapshot.id,
                        'created_at': snapshot.created_at,
                        'total_comments': total_comments,
                        'posted_replies': posted_replies,  # Add this
                        'sentiment': {
                            'positive': positive,
                            'negative': negative,
                            'neutral': neutral
                        }
                    })
                
                video_data.append({
                    'id': video.video_id,
                    'title': video.title,
                    'snapshot_count': len(snapshots),
                    'last_analysis': snapshots[0].created_at,
                    'total_posted_replies': total_posted_replies,  # Add this
                    'snapshots': snapshot_data
                })
        
        return render_template('snapshots.html', videos=video_data)
        
    except Exception as e:
        print(f"Error loading snapshots: {e}")
        flash('Error loading snapshot history', 'danger')
        return redirect(url_for('main.index'))
    
@bp.route('/delete_snapshot/<snapshot_id>', methods=['POST'])
@login_required
def delete_snapshot(snapshot_id):
    try:
        snapshot = VideoSnapshot.query.filter_by(
            id=snapshot_id,
            user_id=current_user.id
        ).first()
        
        if not snapshot:
            return jsonify({'error': 'Snapshot not found'}), 404
        
        # Get all comments for this snapshot
        comments = Comment.query.filter_by(snapshot_id=snapshot.id).all()
        
        # Get list of snapshot_comment_ids to delete related replies
        comment_ids = [comment.snapshot_comment_id for comment in comments]
        
        # Delete related comment replies first
        if comment_ids:
            CommentReply.query.filter(
                CommentReply.snapshot_comment_id.in_(comment_ids)
            ).delete(synchronize_session=False)
        
        # Then delete the comments
        Comment.query.filter_by(snapshot_id=snapshot.id).delete()
        
        # Finally delete the snapshot
        db.session.delete(snapshot)
        db.session.commit()
        
        # Check if this was the last snapshot for the video
        remaining_snapshots = VideoSnapshot.query.filter_by(
            video_id=snapshot.video_id,
            user_id=current_user.id
        ).count()
        
        return jsonify({
            'success': True,
            'video_id': snapshot.video_id,
            'has_snapshots': remaining_snapshots > 0
        })
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500
    
@bp.route('/get_transcript', methods=['POST'])
@login_required
def get_transcript():
    video_id = request.form.get('video_id')
    if not video_id:
        return jsonify({'error': 'Video ID is required'}), 400
        
    try:
        result = transcript_service.get_reply_context(video_id)
        
        if result['status'] == 'error':
            return jsonify({'error': result['message']}), 400
            
        return jsonify({
            'status': 'success',
            'transcript': result['transcript'],
            'key_points': result['key_points']
        })
        
    except Exception as e:
        print(f"Error processing transcript: {e}")
        return jsonify({'error': str(e)}), 500
    
@bp.route('/update-reply-context', methods=['POST'])
@login_required
def update_reply_context():
    try:
        data = request.get_json()
        context = data.get('context', '').strip()
        
        # Count words (simple approach)
        word_count = len(context.split())
        if word_count > 250:
            return jsonify({
                'error': f'Context exceeds maximum length (250 words). Current: {word_count}'
            }), 400
            
        # Save to user record
        current_user.reply_context = context
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Reply context updated successfully'
        })
        
    except Exception as e:
        db.session.rollback()
        return jsonify({
            'error': f'Failed to update reply context: {str(e)}'
        }), 500