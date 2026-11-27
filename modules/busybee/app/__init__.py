import os

from dotenv import load_dotenv
from flask import Flask


def create_app(test_config: dict | None = None) -> Flask:
    """Build and configure the BusyBee Flask app."""
    load_dotenv()
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("FLASK_SECRET_KEY", "dev"),
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,  # .ics uploads
        DATABASE=os.environ.get(
            "DATABASE_PATH", os.path.join(app.instance_path, "busybee.sqlite3")
        ),
        GOOGLE_CLIENT_SECRETS_FILE=os.environ.get(
            "GOOGLE_CLIENT_SECRETS_FILE", "credentials.json"
        ),
        GOOGLE_TOKEN_FILE=os.environ.get(
            "GOOGLE_TOKEN_FILE", os.path.join(app.instance_path, "token.json")
        ),
    )
    if test_config:
        app.config.update(test_config)

    from app import db
    from app.routes.api import bp as api_bp
    from app.routes.assistant import bp as assistant_bp
    from app.routes.calendar import bp as calendar_bp
    from app.routes.settings import bp as settings_bp
    from app.services.assistant import ProposalStore

    db.init_app(app)
    app.extensions["assistant_proposals"] = ProposalStore()
    app.register_blueprint(calendar_bp)
    app.register_blueprint(settings_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(assistant_bp)
    return app
