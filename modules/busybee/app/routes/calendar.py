from flask import Blueprint, render_template

from app.services.events import CATEGORIES

bp = Blueprint("calendar", __name__)


@bp.get("/")
def index() -> str:
    return render_template("calendar.html", categories=CATEGORIES)
