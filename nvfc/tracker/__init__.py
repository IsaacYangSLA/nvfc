from datetime import datetime

from flask import Flask
from flask.json.provider import DefaultJSONProvider
from flask_sqlalchemy import SQLAlchemy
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

    app.register_blueprint(system)
    app.register_blueprint(submission)
    app.register_blueprint(admin)
    app.register_blueprint(s3)
    app.register_blueprint(routine)
    return app
