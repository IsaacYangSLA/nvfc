# nvfc
The **N**ew **V**ersion of the **F**ree-style machine-**L**earning **O**pen **P**latform **S**ystem

# Key concepts

- All results from participants are recorded with mandatory metadata, such as parents, subject (the entity that creates the submission), subject's role.
- Blobs of results (the large binary information) are stored in S3 or other dedicate blob storage space.  Their addresses (bucket and object in S3 use case) are stored in the mandatory metadata.
- Parents and children are many-to-many relationship.  That is, one result can have multiple parents (aggregation operation).  One parents can have multiple results (client's local training).
- Results can include additional metadata (custom_field) as flat dictionary.  Search can perform against those custom_field.

Aggregation style operation as shown in this graph.
![alt text](https://github.com/IsaacYangSLA/nvfc/blob/main/docs/resources/key_concepts.png?raw=true)

# Package requirements
In current implementation, nvfc requires a blob storage space and only S3 is supported.  The tracker can issue boto3 pre-signed POST/PUT/GET access for blob upload and download.  Configure `S3_BUCKET_NAME` or `BLOB_BUCKET_NAME`; for S3-compatible stores such as MinIO, also set `S3_ENDPOINT_URL`.  `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`, `AWS_REGION`, and `S3_PRESIGNED_URL_EXPIRES_IN` are honored when present.

The backend database can be any SQL database supported by SQLAlchemy.  However, you will need to setup your own database management system.

# Installation
We plan to have nvfc wheel package available on [PyPi](https://pypi.org/project/nvfc/).  You can choose to install via source codes.

  ```
  pip install -e .
  ```
  in nvfc folder (same level as setup.py)

# Go tracker server
The tracker API also has a dependency-free Go implementation:

  ```
  go run ./cmd/nvfc-server
  ```

It listens on `:8000` by default.  Override with `NVFC_ADDR`, for example `NVFC_ADDR=:8080 go run ./cmd/nvfc-server`.

For pre-signed S3 access, configure `S3_BUCKET_NAME` or `BLOB_BUCKET_NAME`, `AWS_ACCESS_KEY_ID`, and `AWS_SECRET_ACCESS_KEY`.  For S3-compatible stores such as MinIO, set `S3_ENDPOINT_URL`, for example `http://localhost:9000`.

To run a complete local demo with MinIO, the Go tracker, two clients, pre-signed uploads, tracker verification, and automatic shutdown:

  ```
  scripts/e2e_demo.sh
  ```
