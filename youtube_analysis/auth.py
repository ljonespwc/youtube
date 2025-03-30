from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from flask_login import login_user, logout_user, login_required
from . import oauth
from .models import User, db, VideoSnapshot
import os
import uuid
from datetime import datetime

bp = Blueprint('auth', __name__, url_prefix='/auth') 

# Configure Google OAuth
google = oauth.register(
    name='google',
    client_id=os.getenv('GOOGLE_CLIENT_ID'),
    client_secret=os.getenv('GOOGLE_CLIENT_SECRET'),
    access_token_url='https://accounts.google.com/o/oauth2/token',
    access_token_params=None,
    authorize_url='https://accounts.google.com/o/oauth2/auth',
    authorize_params=None,
    api_base_url='https://www.googleapis.com/oauth2/v1/',
    userinfo_endpoint='https://www.googleapis.com/oauth2/v1/userinfo',
    client_kwargs={'scope': 'openid email profile'},
    jwks_uri='https://www.googleapis.com/oauth2/v3/certs'  # Add this line
)

@bp.route('/login')
def login():
    return render_template('auth/login.html')

# @bp.route('/login/google')
# def google_login():
#     redirect_uri = url_for('auth.authorize', _external=True)
#     return google.authorize_redirect(redirect_uri)

@bp.route('/login/google')
def google_login():
    redirect_uri = url_for('auth.authorize', _external=True)
    return google.authorize_redirect(
        redirect_uri, 
        scope=[
            'openid', 
            'email', 
            'profile',
            'https://www.googleapis.com/auth/youtube.force-ssl'
        ]
    )

# @bp.route('/authorize')
# def authorize():
#     try:
#         token = google.authorize_access_token()
#         resp = google.get('userinfo')
#         user_info = resp.json()
        
#         # Check if user exists
#         user = User.query.filter_by(email=user_info['email']).first()
#         if not user:
#             user = User(
#                 id=str(uuid.uuid4()),
#                 name=user_info.get('name'),
#                 email=user_info['email'],
#                 profile_pic=user_info.get('picture')
#             )
#             db.session.add(user)
            
#         user.last_login = datetime.utcnow()
#         db.session.commit()
        
#         login_user(user)

#         # Check if user has any snapshots
#         from .models import VideoSnapshot
#         has_snapshots = VideoSnapshot.query.filter_by(user_id=user.id).first() is not None
        
#         # Redirect based on snapshot existence
#         if has_snapshots:
#             return redirect(url_for('main.snapshots'))
#         else:
#             return redirect(url_for('main.index'))
        
#     except Exception as e:
#         flash('Failed to log in with Google', 'error')
#         return redirect(url_for('auth.login'))

@bp.route('/authorize')
def authorize():
    try:
        token = google.authorize_access_token()
        resp = google.get('userinfo')
        user_info = resp.json()
        
        # Check if user exists
        user = User.query.filter_by(email=user_info['email']).first()
        if not user:
            user = User(
                id=str(uuid.uuid4()),
                name=user_info.get('name'),
                email=user_info['email'],
                profile_pic=user_info.get('picture')
            )
            db.session.add(user)
            
        user.last_login = datetime.utcnow()
        db.session.commit()
        
        login_user(user)
        
        # Store YouTube credentials from the same token
        session['youtube_credentials'] = {
            'token': token['access_token'],
            'refresh_token': token.get('refresh_token'),
            'token_uri': 'https://oauth2.googleapis.com/token',
            'client_id': os.getenv('GOOGLE_CLIENT_ID'),
            'client_secret': os.getenv('GOOGLE_CLIENT_SECRET'),
            'expiry': token.get('expires_at')
        }

        # Redirect based on snapshot existence
        from .models import VideoSnapshot
        has_snapshots = VideoSnapshot.query.filter_by(user_id=user.id).first() is not None
        
        if has_snapshots:
            return redirect(url_for('main.snapshots'))
        else:
            return redirect(url_for('main.index'))
        
    except Exception as e:
        flash('Failed to log in with Google', 'error')
        return redirect(url_for('auth.login'))

@bp.route('/logout')
def logout():
    logout_user()
    return redirect(url_for('auth.login'))

# @bp.route('/youtube-auth')
# @login_required
# def youtube_auth():
#     # Request YouTube-specific scopes
#     redirect_uri = url_for('auth.youtube_callback', _external=True)
#     print(f"GENERATED REDIRECT URI: {redirect_uri}") 
#     return google.authorize_redirect(
#         redirect_uri, 
#         scope=['https://www.googleapis.com/auth/youtube.force-ssl', 'email', 'profile']
#     )

# @bp.route('/youtube-callback')
# @login_required
# def youtube_callback():
#     try:
#         token = google.authorize_access_token()
        
#         # Store YouTube-specific credentials in session
#         session['youtube_credentials'] = {
#             'token': token['access_token'],
#             'refresh_token': token.get('refresh_token'),
#             'token_uri': 'https://oauth2.googleapis.com/token',
#             'client_id': os.getenv('GOOGLE_CLIENT_ID'),
#             'client_secret': os.getenv('GOOGLE_CLIENT_SECRET'),
#             'expiry': token.get('expires_at')
#         }
        
#         # Store token expiration time
#         session['youtube_token_expiry'] = token.get('expires_at')
        
#         flash('YouTube account connected successfully', 'success')
        
#         # Check if we need to return to a specific page (for pending reply)
#         return_to = session.pop('return_to', url_for('main.index'))
#         return redirect(return_to)
        
#     except Exception as e:
#         flash(f'Failed to authorize YouTube account: {str(e)}', 'error')
#         return redirect(url_for('main.index'))