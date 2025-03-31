from flask import Blueprint, render_template, request, jsonify, current_app, session, redirect, url_for
from flask_login import login_required, current_user
from .models import Video, Comment, VideoSnapshot, CommentReply, ReplyStatus, db
from .utils.reply_service import ReplyService
from .utils.youtube_comment_service import YouTubeCommentService
from datetime import datetime
from sqlalchemy import func
import uuid

bp = Blueprint('reply_management', __name__, url_prefix='/reply-management')
reply_service = ReplyService()
youtube_comment_service = YouTubeCommentService()

@bp.route('/')
@login_required
def index():
    """Reply management dashboard"""
    return render_template('reply_management/index.html')

@bp.route('/analyze/<video_id>', methods=['POST'])
@login_required
def analyze_comments(video_id):
    try:
        data = request.get_json()
        batch_offset = data.get('offset', 0)
        
        video = Video.query.get_or_404(video_id)
        if video.user_id != current_user.id:
            return jsonify({'error': 'Unauthorized'}), 403
            
        snapshot = VideoSnapshot.query.filter_by(
            video_id=video_id,
            user_id=current_user.id
        ).order_by(VideoSnapshot.created_at.desc()).first()
        
        if not snapshot:
            return jsonify({'error': 'No snapshot found'}), 404

        # Get total count of unanalyzed comments (for batch calculations)
        total_unanalyzed = Comment.query.filter_by(
            snapshot_id=snapshot.id,
            analyzed_for_replies=False
        ).count()
        
        # Calculate batch information
        batch_size = 25  # Standard batch size
        current_batch = (batch_offset // batch_size) + 1
        total_batches = (total_unanalyzed + batch_size - 1) // batch_size if total_unanalyzed > 0 else 0

        # Get next batch of unanalyzed comments
        comments = Comment.query.filter_by(
            snapshot_id=snapshot.id,
            analyzed_for_replies=False
        ).order_by(Comment.created_at.asc()).limit(25).all()
        
        if not comments:
            return jsonify({
                'results': [],
                'has_more': False,
                'next_offset': batch_offset,
                'total_unanalyzed': 0,
                'current_batch': 0,
                'total_batches': 0,
                'processed_in_batch': 0
            })

        # Pass user's reply context if available
        user_context = current_user.reply_context
        
        # Process this batch with user context
        analyzed_comments = reply_service.analyze_and_generate_replies(
            video.title, 
            {'key_points': video.key_points, 'transcript': video.transcript},
            comments,
            user_context=user_context
        )
        
        # Create CommentReply records for comments needing replies
        results = []
        for comment_data in analyzed_comments:
            comment = next((c for c in comments if c.comment_id == comment_data['comment_id']), None)
            if comment:
                # Create reply if needed
                reply = CommentReply(
                    id=str(uuid.uuid4()),
                    snapshot_comment_id=comment.snapshot_comment_id,
                    video_id=video_id,
                    reason=comment_data['reason'],
                    final_reply=comment_data['suggested_reply'],
                    priority_score=comment_data['priority_score'],
                    status=ReplyStatus.PENDING
                )
                db.session.add(reply)
                
                results.append({
                    'comment_id': comment.comment_id,
                    'snapshot_comment_id': comment.snapshot_comment_id,
                    'text': comment.text,
                    'author': comment.author,
                    'reason': comment_data['reason'],
                    'priority_score': comment_data['priority_score'],
                    'suggested_reply': comment_data['suggested_reply'],
                    'status': ReplyStatus.PENDING,
                    'has_reply': True,
                    'like_count': comment.like_count
                })
                
        # Mark all comments in batch as analyzed
        for comment in comments:
            comment.analyzed_for_replies = True
        
        db.session.commit()
        
        # Check if there are more unanalyzed comments
        remaining_count = Comment.query.filter_by(
            snapshot_id=snapshot.id,
            analyzed_for_replies=False
        ).count()
        
        # Recalculate batch information after processing
        # This ensures accurate information if comment counts changed
        remaining_batches = (remaining_count + batch_size - 1) // batch_size if remaining_count > 0 else 0
        
        return jsonify({
            'results': sorted(results, key=lambda x: x['priority_score'], reverse=True),
            'has_more': remaining_count > 0,
            'next_offset': batch_offset + len(comments),
            'total_unanalyzed': remaining_count,
            'current_batch': current_batch,
            'total_batches': current_batch + remaining_batches,
            'processed_in_batch': len(results)
        })
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': f'Internal server error: {str(e)}'}), 500

@bp.route('/suggest-reply/<comment_id>', methods=['GET'])
@login_required
def suggest_reply(comment_id):
    """Generate a suggested reply for a specific comment"""
    try:
        # Try to find comment by either ID
        comment = Comment.query.filter(
            (Comment.comment_id == comment_id) | 
            (Comment.snapshot_comment_id == comment_id)
        ).first_or_404()
        
        video = Video.query.get_or_404(comment.video_id)
        
        # Ensure user has access
        if video.user_id != current_user.id:
            return jsonify({'error': 'Unauthorized'}), 403
            
        # Generate reply suggestion using the service
        comment_data = {
            'comment_id': comment.comment_id,
            'text': comment.text,
            'author': comment.author,
            'sentiment_score': comment.sentiment_score
        }
        suggested_reply = reply_service.generate_reply(video.title, comment_data)
        
        return jsonify({
            'suggested_reply': suggested_reply,
            'author': comment.author,
            'comment_text': comment.text,
            'reason': comment_data.get('reason'),
            'sentiment_score': comment.sentiment_score,
            'like_count': comment.like_count
        })
        
    except Exception as e:
        return jsonify({'error': 'Internal server error'}), 500

@bp.route('/api/videos')
@login_required
def get_videos():
    """Get list of user's videos that have comments"""
    # Get videos that have snapshots with comments
    videos = Video.query.join(VideoSnapshot).join(Comment)\
        .filter(Video.user_id == current_user.id)\
        .distinct()\
        .order_by(Video.created_at.desc())\
        .all()
    
    return jsonify([{
        'video_id': video.video_id,
        'title': video.title,
        'created_at': video.created_at.isoformat(),
        'comment_count': Comment.query.join(VideoSnapshot)\
            .filter(VideoSnapshot.video_id == video.video_id)\
            .count()
    } for video in videos])

@bp.route('/save-reply/<comment_id>', methods=['POST'])
@login_required
def save_reply(comment_id):
    try:
        data = request.get_json()
        if not data or 'reply' not in data:
            return jsonify({'error': 'Reply text is required'}), 400
            
        # Find the comment
        comment = Comment.query.filter(
            (Comment.comment_id == comment_id) | 
            (Comment.snapshot_comment_id == comment_id)
        ).first_or_404()
        
        # Check if a reply already exists
        reply = CommentReply.query.filter_by(snapshot_comment_id=comment.snapshot_comment_id).first()
        
        if reply:
            # Update existing reply
            reply.final_reply = data['reply']
            reply.status = data['status']
            reply.updated_at = datetime.utcnow()
        else:
            # Create new reply
            reply = CommentReply(
                id=str(uuid.uuid4()),
                snapshot_comment_id=comment.snapshot_comment_id,
                video_id=comment.video_id,
                final_reply=data['reply'],
                priority_score=data.get('priority_score', 0.0),
                status=data['status']
            )
            db.session.add(reply)
            
        db.session.commit()
        
        return jsonify({
            'message': 'Reply saved successfully',
            'status': reply.status,
            'updated_at': reply.updated_at.isoformat()
        })
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': 'Internal server error'}), 500

@bp.route('/get-reply-status/<comment_id>', methods=['GET'])
@login_required
def get_reply_status(comment_id):
    """Get the reply status for a comment"""
    try:
        # Special handling for 'all' to return statuses for all comments
        if comment_id == 'all':
            # Get all comments for the user's videos
            comments = Comment.query.join(VideoSnapshot)\
                .join(Video)\
                .filter(Video.user_id == current_user.id)\
                .all()
            
            # Get all replies for these comments
            comment_ids = [c.snapshot_comment_id for c in comments]
            replies = CommentReply.query.filter(CommentReply.snapshot_comment_id.in_(comment_ids)).all()
            
            # Create a map of comment IDs to replies
            reply_map = {r.snapshot_comment_id: r for r in replies}
            
            # Build the response
            results = []
            for comment in comments:
                reply = reply_map.get(comment.snapshot_comment_id)
                results.append({
                    'comment_id': comment.comment_id,
                    'has_reply': reply is not None,
                    'status': reply.status if reply else None,
                    'updated_at': reply.updated_at.isoformat() if reply else None
                })
            
            return jsonify(results)
        
        # Regular single comment status lookup
        comment = Comment.query.filter(
            (Comment.comment_id == comment_id) | 
            (Comment.snapshot_comment_id == comment_id)
        ).first_or_404()
        
        reply = CommentReply.query.filter_by(snapshot_comment_id=comment.snapshot_comment_id).first()
        
        if reply:
            return jsonify({
                'has_reply': True,
                'status': reply.status,
                'final_reply': reply.final_reply,
                'updated_at': reply.updated_at.isoformat()
            })
        
        return jsonify({'has_reply': False})
        
    except Exception as e:
        return jsonify({'error': 'Internal server error'}), 500

@bp.route('/get-replies/<video_id>', methods=['GET'])
@login_required
def get_replies(video_id):
    try:
        video = Video.query.get_or_404(video_id)
        if video.user_id != current_user.id:
            return jsonify({'error': 'Unauthorized'}), 403
            
        snapshot = VideoSnapshot.query.filter_by(
            video_id=video_id,
            user_id=current_user.id
        ).order_by(VideoSnapshot.created_at.desc()).first()
        
        if not snapshot:
            return jsonify({'error': 'No snapshot found'}), 404
            
        # Get all comments and existing replies
        all_comments = Comment.query.filter_by(snapshot_id=snapshot.id).all()
        existing_replies = CommentReply.query.filter(
            CommentReply.snapshot_comment_id.in_([c.snapshot_comment_id for c in all_comments])
        ).all()
        
        replies_map = {r.snapshot_comment_id: r for r in existing_replies}
        
        results = []
        for comment in all_comments:
            reply = replies_map.get(comment.snapshot_comment_id)
            if reply:
                results.append({
                    'comment_id': comment.comment_id,
                    'snapshot_comment_id': comment.snapshot_comment_id,
                    'text': comment.text,
                    'author': comment.author,
                    'reason': reply.reason,
                    'priority_score': reply.priority_score,
                    'suggested_reply': reply.final_reply,
                    'status': reply.status,
                    'has_reply': True,
                    'like_count': comment.like_count
                })
        
        return jsonify({
            'results': sorted(results, key=lambda x: x['priority_score'], reverse=True),
            'processed_count': len(existing_replies),
            'total_count': len(all_comments),
            'has_more': len(all_comments) > len(existing_replies)
        })
        
    except Exception as e:
        return jsonify({'error': 'Internal server error'}), 500

@bp.route('/post-to-youtube/<comment_id>', methods=['POST'])
@login_required
def post_to_youtube(comment_id):
    try:
        # Get the reply text from request
        data = request.get_json()
        reply_text = data.get('reply')
        
        if not reply_text:
            return jsonify({'error': 'Reply text is required'}), 400
            
        # Get the actual comment
        comment = Comment.query.filter(
            (Comment.comment_id == comment_id) | 
            (Comment.snapshot_comment_id == comment_id)
        ).first_or_404()
        
        # Check if we have YouTube credentials
        if 'youtube_credentials' not in session:
            # Store return location and comment info
            session['return_to'] = url_for('main.index', video_id=comment.video_id)
            session['pending_reply'] = {
                'comment_id': comment_id,
                'reply_text': reply_text
            }
            
            # Redirect to auth
            return jsonify({
                'success': False,
                'needs_auth': True,
                'auth_url': url_for('auth.youtube_auth')
            })
        
        # Get credentials and ensure refresh token is present
        credentials = session['youtube_credentials']
        
        # If refresh token is missing in the session, get it from the user record
        if not credentials.get('refresh_token') and current_user.youtube_refresh_token:
            credentials['refresh_token'] = current_user.youtube_refresh_token
            session['youtube_credentials'] = credentials
        
        # Post the reply using our service
        result = youtube_comment_service.post_reply(
            credentials,
            comment.comment_id,  # The original YouTube comment ID
            reply_text
        )
        
        if result.get('needs_reauth'):
            # Token expired or invalid, need to re-authenticate
            session.pop('youtube_credentials', None)
            session['return_to'] = url_for('main.index', video_id=comment.video_id)
            session['pending_reply'] = {
                'comment_id': comment_id,
                'reply_text': reply_text
            }
            
            return jsonify({
                'success': False,
                'needs_auth': True,
                'auth_url': url_for('auth.youtube_auth')
            })
        
        if not result['success']:
            return jsonify({
                'success': False,
                'error': result.get('error', 'Failed to post reply to YouTube')
            }), 500
        
        # Update or create the reply in the database
        reply = CommentReply.query.filter_by(snapshot_comment_id=comment.snapshot_comment_id).first()
        
        if reply:
            reply.status = ReplyStatus.POSTED
            reply.final_reply = reply_text
            reply.updated_at = datetime.utcnow()
            reply.youtube_reply_id = result.get('comment_id')
        else:
            reply = CommentReply(
                id=str(uuid.uuid4()),
                snapshot_comment_id=comment.snapshot_comment_id,
                video_id=comment.video_id,
                final_reply=reply_text,
                status=ReplyStatus.POSTED,
                youtube_reply_id=result.get('comment_id')
            )
            db.session.add(reply)
        
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Reply posted to YouTube successfully',
            'youtube_reply_id': result.get('comment_id'),
            'status': ReplyStatus.POSTED
        })
        
    except Exception as e:
        db.session.rollback()
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500