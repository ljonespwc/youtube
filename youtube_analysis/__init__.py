from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from flask_login import LoginManager
from authlib.integrations.flask_client import OAuth
from flask_bootstrap import Bootstrap5
from .config import Config

db = SQLAlchemy()
migrate = Migrate()
oauth = OAuth()
login_manager = LoginManager()
bootstrap = Bootstrap5()

def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    # Initialize extensions
    db.init_app(app)
    migrate.init_app(app, db)
    oauth.init_app(app)
    bootstrap.init_app(app)
    
    # Initialize Login Manager
    login_manager.init_app(app)
    login_manager.login_view = 'auth.login'
    login_manager.login_message_category = 'info'

    @login_manager.user_loader
    def load_user(user_id):
        return User.query.get(user_id)

    # Register blueprints
    from .views import bp as main_bp
    app.register_blueprint(main_bp)

    from .auth import bp as auth_bp
    app.register_blueprint(auth_bp)
    
    from .reply_management import bp as reply_management_bp
    app.register_blueprint(reply_management_bp)
    
    # Import models to ensure they're known to Flask-Migrate
    from . import models
    from .models import User

    return app