import os

from . import create_app

app = create_app(os.environ.get("NVFC_CONFIG", "development"))

if __name__ == "__main__":
    app.run()
