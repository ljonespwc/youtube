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
    # Relationship to videos
    videos = db.relationship('Video', backref='user', lazy=True)

class Video(db.Model):
    __tablename__ = 'videos'
    video_id = db.Column(db.String(20), primary_key=True)
    title = db.Column(db.String(200))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    comments = db.relationship('Comment', backref='video', lazy=True)
    # Add user relationship
    user_id = db.Column(db.String(255), db.ForeignKey('users.id'), nullable=False)

class Comment(db.Model):
    __tablename__ = 'comments'
    comment_id = db.Column(db.String(50), primary_key=True)
    video_id = db.Column(db.String(20), db.ForeignKey('videos.video_id'))
    author = db.Column(db.String(100))
    text = db.Column(db.Text)
    embedding = db.Column(ARRAY(db.Float))
    sentiment_score = db.Column(db.Float)  # -1 to 1 scale
    is_toxic = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    @property
    def sentiment_category(self):
        if self.sentiment_score is None:
            return 'neutral'
        if self.sentiment_score >= 0.1:  # Adjust these thresholds
            return 'positive'
        if self.sentiment_score <= -0.1:  # Adjust these thresholds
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
    
    # Relationships
    video = db.relationship('Video', backref='snapshots', lazy=True)
    user = db.relationship('User', backref='snapshots', lazy=True)
    clusters = db.relationship('CommentCluster', backref='snapshot', lazy=True)
    snapshot_comments = db.relationship('Comment', secondary='snapshot_comments', lazy='dynamic')

class CommentCluster(db.Model):
    __tablename__ = 'comment_clusters'
    id = db.Column(db.String(255), primary_key=True)
    snapshot_id = db.Column(db.String(255), db.ForeignKey('video_snapshots.id'))
    summary = db.Column(db.String(200))
    description = db.Column(db.Text)
    size = db.Column(db.Integer)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    comment_ids = db.Column(ARRAY(db.String))

# Association table for snapshot-comment relationship
snapshot_comments = db.Table('snapshot_comments',
    db.Column('snapshot_id', db.String(255), db.ForeignKey('video_snapshots.id'), primary_key=True),
    db.Column('comment_id', db.String(50), db.ForeignKey('comments.comment_id'), primary_key=True)
)