from . import db
from datetime import datetime
from sqlalchemy.types import TypeDecorator, Float
from sqlalchemy.dialects.postgresql import ARRAY

# Custom Vector type for PostgreSQL
class Vector(TypeDecorator):
    impl = ARRAY(Float)
    cache_ok = True

    def __init__(self, dimensions):
        super(Vector, self).__init__()
        self.dimensions = dimensions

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
    embedding = db.Column(Vector(1536))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)