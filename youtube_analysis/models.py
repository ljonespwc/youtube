from . import db
from datetime import datetime
from sqlalchemy.types import TypeDecorator, Float
from sqlalchemy.dialects.postgresql import ARRAY

class Video(db.Model):
    __tablename__ = 'videos'
    video_id = db.Column(db.String(20), primary_key=True)
    title = db.Column(db.String(200))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    comments = db.relationship('Comment', backref='video', lazy=True)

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