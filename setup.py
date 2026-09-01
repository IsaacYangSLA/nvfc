import os
import shutil
from datetime import datetime

from setuptools import find_packages, setup

import versioneer
# read the contents of your README file
this_directory = os.path.abspath(os.path.dirname(__file__))
with open(os.path.join(this_directory, "README.md"), encoding="utf-8") as f:
    long_description = f.read()

package_name = "nvfc"

setup(
    name=package_name,
    version=versioneer.get_version(),
    cmdclass=versioneer.get_cmdclass(),
    description="The New Version of Federated Computing",
    url="https://github.com/IsaacYangSLA/nvfc",
    package_dir={"nvfc": "nvfc"},
    packages=find_packages(
        where=".",
        include=[
            "*",
        ],
        exclude=[
            "test",
        ],
    ),
    package_data={"nvfc.tracker": ["templates/admin/*.html", "static/*.css"]},
    zip_safe=True,
    classifiers=[
        "Programming Language :: Python :: 3",
        "License :: Other/Proprietary License",
        "Operating System :: OS Independent",
    ],
    long_description=long_description,
    long_description_content_type="text/markdown",
    python_requires=">=3.10",
    install_requires=[
        "boto3>=1.28",
        "cryptography>=42",
        "flask>=3.0",
        "flask-sqlalchemy>=3.1",
        "minio>=7.2",
        "psutil>=5.9",
        "requests>=2.31",
        "sqlalchemy>=2.0",
    ],
    extras_require={
        "server": ["gunicorn>=22"],
        "dev": ["pytest>=8"],
    },
)
