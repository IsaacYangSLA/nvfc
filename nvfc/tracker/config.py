import os


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY") or "dev_key"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    S3_BUCKET_NAME = os.environ.get("S3_BUCKET_NAME") or os.environ.get("BLOB_BUCKET_NAME")
    S3_ENDPOINT_URL = os.environ.get("S3_ENDPOINT_URL") or os.environ.get("AWS_S3_ENDPOINT_URL")
    S3_ADDRESSING_STYLE = os.environ.get("S3_ADDRESSING_STYLE")
    S3_KEY_PREFIX = os.environ.get("S3_KEY_PREFIX", "")
    S3_PRESIGNED_URL_EXPIRES_IN = int(os.environ.get("S3_PRESIGNED_URL_EXPIRES_IN", "3600"))

    @staticmethod
    def init_app(app):
        pass


class DevelopmentConfig(Config):
    DEBUG = True
    SQLALCHEMY_DATABASE_URI = os.environ.get("DEV_DATABASE_URL") or "sqlite:///" + os.path.join(
        os.getcwd(), "status.sqlite"
    )


class TestingConfig(Config):
    DEBUG = True
    TESTING = True
    SQLALCHEMY_DATABASE_URI = os.environ.get("TEST_DATABASE_URL") or "sqlite:///:memory:"


class ProductionConfig(Config):
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL") or "sqlite:///" + os.path.join(
        os.getcwd(), "status.sqlite"
    )


config = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
    "default": DevelopmentConfig,
}
