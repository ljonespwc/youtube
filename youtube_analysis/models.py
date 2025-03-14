from . import db
from flask_login import UserMixin
from datetime import datetime
from sqlalchemy.types import TypeDecorator, Float
from sqlalchemy.dialects.postgresql import ARRAY

class User(UserMixin, db.Model):
    __tablename__ = 'users'
    id = db.Column(db.String(255), primary_key=True)
    email = db.Column(db.String(100), nullable=False, unique=True)
    name = db.Column(db.String(100), nullable=True)
    profile_pic = db.Column(db.String(200), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    last_login = db.Column(db.DateTime, default=datetime.utcnow)
    max_snapshots = db.Column(db.Integer, default=5)
    role = db.Column(db.String(10), nullable=True, default='user')
    snapshots_created = db.Column(db.Integer, default=0)
    videos = db.relationship('Video', backref='user', lazy=True)
    
    @property
    def is_admin(self):
        """Check if user has admin role"""
        return self.role == 'admin'
    
    @property
    def snapshots_remaining(self):
        """Calculate remaining snapshots dynamically, unlimited for admins"""
        if self.is_admin:
            return float('inf')
        return max(0, self.max_snapshots - self.snapshots_created)

class Video(db.Model):
    __tablename__ = 'videos'
    video_id = db.Column(db.String(20), primary_key=True)
    title = db.Column(db.String(200))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    comments = db.relationship('Comment', backref='video', lazy=True)
    user_id = db.Column(db.String(255), db.ForeignKey('users.id'), nullable=False)

class Comment(db.Model):
    __tablename__ = 'comments'
    comment_id = db.Column(db.String(50))
    snapshot_comment_id = db.Column(db.String(255), primary_key=True)
    video_id = db.Column(db.String(20), db.ForeignKey('videos.video_id'))
    snapshot_id = db.Column(db.String(255), db.ForeignKey('video_snapshots.id'))
    author = db.Column(db.String(100))
    text = db.Column(db.Text)
    embedding = db.Column(ARRAY(db.Float))
    sentiment_score = db.Column(db.Float)
    is_toxic = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    @property
    def sentiment_category(self):
        if self.sentiment_score is None:
            return 'neutral'
        if self.sentiment_score >= 0.1:
            return 'positive'
        if self.sentiment_score <= -0.1:
            return 'negative'
        return 'neutral'

class VideoSnapshot(db.Model):
    __tablename__ = 'video_snapshots'
    id = db.Column(db.String(255), primary_key=True)
    video_id = db.Column(db.String(20), db.ForeignKey('videos.video_id'))
    user_id = db.Column(db.String(255), db.ForeignKey('users.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    total_comments = db.Column(db.Integer)
    processed_comments = db.Column(db.Integer)
    is_archived = db.Column(db.Boolean, default=False)
    
    # Relationships
    video = db.relationship('Video', backref='snapshots', lazy=True)
    user = db.relationship('User', backref='snapshots', lazy=True)
    # clusters = db.relationship('CommentCluster', backref='snapshot', lazy=True)
    comments = db.relationship('Comment', backref='snapshot', lazy=True) 

# class CommentCluster(db.Model):
#     __tablename__ = 'comment_clusters'
#     id = db.Column(db.String(255), primary_key=True)
#     snapshot_id = db.Column(db.String(255), db.ForeignKey('video_snapshots.id'))
#     summary = db.Column(db.String(200))
#     description = db.Column(db.Text)
#     size = db.Column(db.Integer)
#     created_at = db.Column(db.DateTime, default=datetime.utcnow)
#     comment_ids = db.Column(ARRAY(db.String))
    
# class ClusterGroup(db.Model):
#     __tablename__ = 'cluster_groups'
#     id = db.Column(db.String(255), primary_key=True)
#     snapshot_id = db.Column(db.String(255), db.ForeignKey('video_snapshots.id'))
#     parent_theme = db.Column(db.String(200))
#     theme_description = db.Column(db.Text)
#     cluster_ids = db.Column(ARRAY(db.String))  # Store IDs of related clusters
#     created_at = db.Column(db.DateTime, default=datetime.utcnow)
#     snapshot = db.relationship('VideoSnapshot', backref='cluster_groups', lazy=True)

class ReplyStatus:
    PENDING = 'pending'
    ACCEPTED = 'accepted'
    EDITED = 'edited'
    REJECTED = 'rejected'

class CommentReply(db.Model):
    __tablename__ = 'comment_replies'
    id = db.Column(db.String(255), primary_key=True)
    snapshot_comment_id = db.Column(db.String(255), db.ForeignKey('comments.snapshot_comment_id'))
    video_id = db.Column(db.String(20), db.ForeignKey('videos.video_id'))
    suggested_reply = db.Column(db.Text)
    final_reply = db.Column(db.Text)
    priority_score = db.Column(db.Float)
    status = db.Column(db.String(20), default=ReplyStatus.PENDING)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    comment = db.relationship('Comment', backref='reply_suggestion', lazy=True)
    video = db.relationship('Video', backref='reply_suggestions', lazy=True)