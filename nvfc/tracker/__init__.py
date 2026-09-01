from datetime import datetime

from flask import Flask, redirect, url_for
from flask.json.provider import DefaultJSONProvider
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import event
from sqlalchemy.orm import DeclarativeBase

from .config import config


class Base(DeclarativeBase):
    pass


db = SQLAlchemy(model_class=Base)


class CustomJSONProvider(DefaultJSONProvider):
    @staticmethod
    def default(obj):
        if isinstance(obj, datetime):
            return obj.isoformat()
        if isinstance(obj, db.Model):
            return obj.asdict()
        try:
            iterable = iter(obj)
        except TypeError:
            pass
        else:
            return list(iterable)
        return DefaultJSONProvider.default(obj)


def create_app(config_name="default"):
    app = Flask(__name__)
    app.config.from_object(config[config_name])
    config[config_name].init_app(app)
    app.json = CustomJSONProvider(app)
    db.init_app(app)

    from .apis import admin, routine, s3, submission, system
    from .web import web

    app.register_blueprint(system)
    app.register_blueprint(submission)
    app.register_blueprint(admin)
    app.register_blueprint(s3)
    app.register_blueprint(routine)
    app.register_blueprint(web)

    @app.route("/")
    def index():
        return redirect(url_for("web.dashboard"))

    with app.app_context():
        if db.engine.url.get_backend_name() == "sqlite":
            @event.listens_for(db.engine, "connect")
            def configure_sqlite(dbapi_connection, _connection_record):
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA busy_timeout=30000")
                cursor.close()

        db.create_all()
    return app
