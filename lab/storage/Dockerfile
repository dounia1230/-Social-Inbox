FROM golang:1.25.14-alpine AS builder
RUN apk add --no-cache git ca-certificates && \
    CGO_ENABLED=0 GOBIN=/out go install github.com/minio/minio@RELEASE.2025-10-15T17-29-55Z

FROM alpine:3.22
RUN apk add --no-cache ca-certificates
COPY --from=builder /out/minio /usr/local/bin/minio
ENTRYPOINT ["minio"]
