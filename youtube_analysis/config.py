import os

class Config:
    # Fix Heroku PostgreSQL URL
    database_url = os.environ.get('DATABASE_URL')
    if database_url and database_url.startswith('postgres://'):
        database_url = database_url.replace('postgres://', 'postgresql://', 1)
    
    SECRET_KEY = os.environ.get('FLASK_SECRET_KEY')
    SQLALCHEMY_DATABASE_URI = database_url
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    YOUTUBE_API_KEY = os.environ.get('YOUTUBE_API_KEY')
    OPENAI_API_KEY = os.environ.get('OPENAI_API_KEY') 
    HF_API_KEY = os.environ.get('HF_API_KEY')
    GOOGLE_CLIENT_ID = os.environ.get('GOOGLE_CLIENT_ID')
    GOOGLE_CLIENT_SECRET = os.environ.get('GOOGLE_CLIENT_SECRET')
    MAX_COMMENTS_TO_PROCESS = 2000  # Processing cap
    MAX_COMMENTS_ALLOWED = 10000    # Hard limit for accepting videos