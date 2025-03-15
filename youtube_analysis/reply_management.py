from flask import Blueprint, render_template, request, jsonify, current_app
from flask_login import login_required, current_user
from .models import Video, Comment, VideoSnapshot, CommentReply, ReplyStatus, db
from .utils.reply_service import ReplyService
from datetime import datetime
from sqlalchemy import func, desc
import logging
import uuid

bp = Blueprint('reply_management', __name__, url_prefix='/reply-management')
logger = logging.getLogger(__name__)
reply_service = ReplyService()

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
        batch_offset = data.get('offset', 0)  # Get offset for pagination
        
        video = Video.query.get_or_404(video_id)
        if video.user_id != current_user.id:
            return jsonify({'error': 'Unauthorized'}), 403
            
        snapshot = VideoSnapshot.query.filter_by(
            video_id=video_id,
            user_id=current_user.id
        ).order_by(VideoSnapshot.created_at.desc()).first()
        
        if not snapshot:
            return jsonify({'error': 'No snapshot found'}), 404

        # Get unprocessed comments for this batch
        processed_replies = CommentReply.query.filter_by(video_id=video_id).all()
        processed_comment_ids = [r.snapshot_comment_id for r in processed_replies]
        
        # Get next batch of unprocessed comments
        comments = Comment.query.filter_by(snapshot_id=snapshot.id)\
            .filter(~Comment.snapshot_comment_id.in_(processed_comment_ids))\
            .offset(batch_offset)\
            .limit(25)\
            .all()
        
        if not comments:
            return jsonify({
                'results': [],
                'has_more': False,
                'next_offset': batch_offset
            })

        # Get video context
        video_context = {
            'key_points': video.key_points,
            'transcript': video.transcript
        }
        
        # Process this batch
        analyzed_comments = reply_service.analyze_and_generate_replies(
            video.title, 
            video_context,
            comments
        )
        
        # Create CommentReply records
        results = []
        for comment_data in analyzed_comments:
            comment = next((c for c in comments if c.comment_id == comment_data['comment_id']), None)
            if not comment:
                continue
                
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
                'has_reply': True
            })
        
        db.session.commit()
        
        # Check if there are more comments to process
        remaining_count = Comment.query.filter_by(snapshot_id=snapshot.id)\
            .filter(~Comment.snapshot_comment_id.in_(processed_comment_ids))\
            .offset(batch_offset + 25)\
            .count()
        
        return jsonify({
            'results': sorted(results, key=lambda x: x['priority_score'], reverse=True),
            'has_more': remaining_count > 0,
            'next_offset': batch_offset + 25
        })
        
    except Exception as e:
        logger.error(f"Error analyzing comments: {str(e)}")
        db.session.rollback()
        return jsonify({'error': 'Internal server error'}), 500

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
            'sentiment_score': comment.sentiment_score
        })
        
    except Exception as e:
        logger.error(f"Error generating reply suggestion: {str(e)}")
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
        logger.error(f"Error saving reply: {str(e)}")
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
        logger.error(f"Error getting reply status: {str(e)}")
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
                    'has_reply': True
                })
        
        return jsonify({
            'results': sorted(results, key=lambda x: x['priority_score'], reverse=True),
            'processed_count': len(existing_replies),
            'total_count': len(all_comments),
            'has_more': len(all_comments) > len(existing_replies)
        })
        
    except Exception as e:
        logger.error(f"Error getting replies: {str(e)}")
        return jsonify({'error': 'Internal server error'}), 500