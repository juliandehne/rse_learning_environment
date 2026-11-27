import pytest
from flask.testing import FlaskClient


@pytest.mark.smoke
def test_calendar_page_loads(client: FlaskClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert b"<h1>Calendar</h1>" in response.data


@pytest.mark.smoke
def test_settings_page_loads(client: FlaskClient) -> None:
    response = client.get("/settings")
    assert response.status_code == 200
    assert b"<h1>Settings</h1>" in response.data


@pytest.mark.smoke
def test_calendar_page_includes_calendar_dialog_and_panel(client: FlaskClient) -> None:
    html = client.get("/").get_data(as_text=True)
    assert "fullcalendar@6.1.15" in html
    assert 'id="event-dialog"' in html
    assert 'id="free-slots"' in html
    for label in ["Lecture", "Coursework", "Work shift", "Career", "Personal"]:
        assert label in html


@pytest.mark.smoke
def test_api_summary_responds(client: FlaskClient) -> None:
    assert client.get("/api/summary?date=2026-12-01").status_code == 200


@pytest.mark.smoke
def test_calendar_page_has_the_assistant_box(client: FlaskClient) -> None:
    html = client.get("/").get_data(as_text=True)
    assert '<label for="assistant-message">' in html
    assert 'id="assistant-dialog"' in html


@pytest.mark.smoke
@pytest.mark.parametrize("path", ["/", "/settings"])
def test_header_shows_the_logo(client: FlaskClient, path: str) -> None:
    html = client.get(path).get_data(as_text=True)
    assert "/static/img/logo.png" in html
    assert "🐝" not in html
    assert client.get("/static/img/logo.png").status_code == 200
