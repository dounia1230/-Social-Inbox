"""Create the local MinIO bucket used by the optional DVC remote."""

from contextlib import closing

from botocore.exceptions import ClientError
from botocore.session import get_session


def main() -> None:
    bucket = "social-inbox-dvc"
    endpoint = "http://127.0.0.1:9000"
    with closing(get_session().create_client("s3", endpoint_url=endpoint, region_name="us-east-1")) as client:
        try:
            client.head_bucket(Bucket=bucket)
        except ClientError as error:
            if error.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
                raise
            client.create_bucket(Bucket=bucket)
    print(f"DVC bucket ready: {bucket}")


if __name__ == "__main__":
    main()
