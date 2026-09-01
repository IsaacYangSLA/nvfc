# nvfc
The **N**ew **V**ersion of **F**ederated **C**omputing

# Key concepts

- All results from participants are recorded with mandatory metadata, such as parents, subject (the entity that creates the submission), subject's role.
- Blobs of results (the large binary information) are stored in S3 or other dedicate blob storage space.  Their addresses (bucket and object in S3 use case) are stored in the mandatory metadata.
- Parents and children are many-to-many relationship.  That is, one result can have multiple parents (aggregation operation).  One parents can have multiple results (client's local training).
- Results can include additional metadata (custom_field) as flat dictionary.  Search can perform against those custom_field.

Aggregation style operation as shown in this graph.
![alt text](https://github.com/IsaacYangSLA/nvfc/blob/main/docs/resources/key_concepts.png?raw=true)

# Package requirements
The tracker stores blobs through the S3 API and supports Amazon S3, MinIO, and Ceph Object Gateway (RGW). It issues
pre-signed POST/PUT/GET access for blob upload and download. Configure `S3_BUCKET_NAME` or `BLOB_BUCKET_NAME`; for an
S3-compatible store, also set `S3_ENDPOINT_URL`. `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`,
`AWS_REGION`, `S3_ADDRESSING_STYLE`, and `S3_PRESIGNED_URL_EXPIRES_IN` are honored when present.

When `S3_ENDPOINT_URL` is set, the Python tracker defaults to path-style addressing, which is the usual Ceph RGW
configuration. Set `S3_ADDRESSING_STYLE=virtual` only when the RGW deployment supports bucket hostnames. The Go tracker
also uses path-style addressing for explicit S3-compatible endpoints.

The backend database can be any SQL database supported by SQLAlchemy.  However, you will need to setup your own database management system.

# Installation
We plan to have nvfc wheel package available on [PyPi](https://pypi.org/project/nvfc/).  You can choose to install via source codes.

  ```
  pip install -e .
  ```
  in nvfc folder (same level as setup.py)

# Data console

The Flask tracker includes a browser-based CRUD console for every persisted model. The API and console share the same
SQLAlchemy database. Development and production default to `status.sqlite` in the working directory; set
`DEV_DATABASE_URL` or `DATABASE_URL` to choose another shared SQLite file or supported SQL database.

Start the development server from the repository root:

  ```
  .venv/bin/flask --app nvfc.tracker.app run --debug
  ```

Then open `http://127.0.0.1:5000/`. Tables are created on startup without dropping existing data. The console does not
provide authentication, so bind it only to a trusted interface or put it behind authenticated access control.

# Go tracker server
The tracker API also has a dependency-free Go implementation:

  ```
  go run ./cmd/nvfc-server
  ```

It listens on `:8000` by default.  Override with `NVFC_ADDR`, for example `NVFC_ADDR=:8080 go run ./cmd/nvfc-server`.

For pre-signed S3 access, configure `S3_BUCKET_NAME` or `BLOB_BUCKET_NAME`, `AWS_ACCESS_KEY_ID`, and
`AWS_SECRET_ACCESS_KEY`. For MinIO or Ceph RGW, set `S3_ENDPOINT_URL`, for example `http://localhost:9000` or
`https://rgw.example.com`.

To run a complete local demo with MinIO, the Go tracker, two clients, pre-signed uploads, tracker verification, and automatic shutdown:

  ```
  scripts/e2e_demo.sh
  ```

To run the same demo against an existing Ceph RGW bucket, supply the endpoint and RGW credentials:

  ```
  export S3_ENDPOINT_URL=https://rgw.example.com
  export S3_BUCKET_NAME=nvfc-e2e-demo
  export AWS_ACCESS_KEY_ID=...
  export AWS_SECRET_ACCESS_KEY=...
  scripts/e2e_demo.sh
  ```

The bucket must already exist by default. Set `S3_CREATE_BUCKET=1` only when the RGW identity is authorized to create it.
