from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from flask_login import login_user, logout_user, login_required
from . import oauth
from .models import User, db, VideoSnapshot
import os
import uuid
from datetime import datetime
import traceback  # Added for detailed error logging

bp = Blueprint('auth', __name__, url_prefix='/auth') 

# Configure Google OAuth
google = oauth.register(
    name='google',
    client_id=os.getenv('GOOGLE_CLIENT_ID'),
    client_secret=os.getenv('GOOGLE_CLIENT_SECRET'),
    access_token_url='https://accounts.google.com/o/oauth2/token',
    access_token_params=None,
    authorize_url='https://accounts.google.com/o/oauth2/auth',
    authorize_params={'access_type': 'offline', 'prompt': 'consent'},  # Added for refresh token
    api_base_url='https://www.googleapis.com/oauth2/v1/',
    userinfo_endpoint='https://www.googleapis.com/oauth2/v1/userinfo',
    client_kwargs={'scope': 'openid email profile'},
    jwks_uri='https://www.googleapis.com/oauth2/v3/certs'
)

@bp.route('/login')
def login():
    return render_template('auth/login.html')


@bp.route('/login/google')
def google_login():
    print("Starting Google login flow")
    redirect_uri = url_for('auth.authorize', _external=True)
    print(f"Redirect URI: {redirect_uri}")
    return google.authorize_redirect(
        redirect_uri, 
        scope=[
            'openid', 
            'email', 
            'profile',
            'https://www.googleapis.com/auth/youtube.force-ssl'
        ],
        access_type='offline',
        prompt='consent'
    )

@bp.route('/authorize')
def authorize():
    print("=== AUTH DEBUG: Starting authorize route ===")
    
    # Keep a separate reference to DB session for error handling
    db_session = db.session
    
    try:
        print("Attempting to get Google access token")
        token = google.authorize_access_token()
        print(f"Token received: {token.keys()}")
        
        print("Fetching user info from Google")
        resp = google.get('userinfo')
        user_info = resp.json()
        print(f"User info received: {user_info.get('email')} ({user_info.get('name')})")
        
        # Check if user exists
        print(f"Looking up user in database: {user_info['email']}")
        user = User.query.filter_by(email=user_info['email']).first()
        
        if not user:
            print(f"User not found in database. Creating new user: {user_info['email']}")
            
            # Add this workaround for profile_pic truncation
            profile_pic = user_info.get('picture')
            if profile_pic and len(profile_pic) > 190:
                print(f"Profile pic URL too long ({len(profile_pic)} chars), truncating to 190 chars")
                profile_pic = profile_pic[:190] + '...'
            
            user = User(
                id=str(uuid.uuid4()),
                name=user_info.get('name'),
                email=user_info['email'],
                profile_pic=profile_pic  # Use the potentially truncated URL
            )
            db_session.add(user)
            print(f"New user added to session: {user.id}")
        else:
            print(f"Existing user found: {user.id}")
            
        # Update user data
        user.last_login = datetime.utcnow()
        
        # Store refresh token if present
        if 'refresh_token' in token:
            print("Refresh token found, storing in user record")
            user.youtube_refresh_token = token['refresh_token']
        else:
            print("No refresh token in response")
        
        # Commit changes to DB
        print("Committing changes to database")
        db_session.commit()
        print("Database commit successful")
        
        # Log in the user with Flask-Login
        print(f"Logging in user with Flask-Login: {user.id}")
        login_result = login_user(user, remember=True)
        print(f"login_user result: {login_result}")
        
        if not login_result:
            print("WARNING: login_user returned False")
        
        # Verify user is actually logged in
        from flask_login import current_user
        print(f"current_user.is_authenticated: {current_user.is_authenticated}")
        
        # Store YouTube credentials from the same token
        print("Storing YouTube credentials in session")
        session['youtube_credentials'] = {
            'token': token['access_token'],
            'refresh_token': token.get('refresh_token'),
            'token_uri': 'https://oauth2.googleapis.com/token',
            'client_id': os.getenv('GOOGLE_CLIENT_ID'),
            'client_secret': os.getenv('GOOGLE_CLIENT_SECRET'),
            'expiry': token.get('expires_at')
        }
        print("YouTube credentials stored in session")

        # Redirect based on snapshot existence
        print("Checking if user has any snapshots")
        from .models import VideoSnapshot
        has_snapshots = VideoSnapshot.query.filter_by(user_id=user.id).first() is not None
        
        if has_snapshots:
            destination = url_for('main.snapshots')
            print(f"User has snapshots, redirecting to: {destination}")
        else:
            destination = url_for('main.index')
            print(f"User has no snapshots, redirecting to: {destination}")
            
        print("=== AUTH DEBUG: Authorize route completed successfully ===")
        return redirect(destination)
        
    except Exception as e:
        # Rollback any DB changes if an error occurred
        db_session.rollback()
        
        # Enhanced error logging
        print(f"=== AUTH ERROR: {str(e)} ===")
        print(traceback.format_exc())
        
        # Check common OAuth issues
        if 'token' in locals():
            print(f"Token info: {token.keys()}")
        else:
            print("No token was received from Google")
            
        print("Session data:", {k: '***' if k == 'youtube_credentials' else v for k, v in session.items()})
        print("=== AUTH DEBUG: Authorize route failed ===")
        
        flash('Failed to log in with Google. Please try again.', 'error')
        return redirect(url_for('auth.login'))

@bp.route('/logout')
def logout():
    logout_user()
    return redirect(url_for('auth.login'))