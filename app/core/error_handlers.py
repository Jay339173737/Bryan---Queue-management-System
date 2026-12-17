from flask import render_template, flash, redirect, url_for, request, jsonify
from database.models import db

def register_error_handlers(app):
    @app.errorhandler(404)
    def page_not_found(_):
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
            return jsonify(error="Not found"), 404
        return render_template("404.html"), 404

    @app.errorhandler(403)
    def access_forbidden(_):
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
            return jsonify(error="Forbidden"), 403
        flash("Access denied. Insufficient permissions.", "danger")
        return redirect(url_for("landing_page"))

    @app.errorhandler(500)
    def internal_error(_):
        db.session.rollback()
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
            return jsonify(error="An unexpected error occurred."), 500
        return (
            "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            "<title>500 Internal Server Error</title></head>"
            "<body style='font-family:sans-serif;text-align:center;padding:48px;'>"
            "<h1>Something went wrong</h1>"
            "<p>An unexpected error occurred. Please try again.</p>"
            "<p><a href='/'>Return to Home</a></p></body></html>",
            500,
        )